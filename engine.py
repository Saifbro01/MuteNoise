"""MuteNoise audio engine — testable core (no GUI, no sounddevice import).

Pipeline: mic (any sample rate) -> resample to 48kHz -> RNNoise 480-sample
frames -> strength mix / bypass -> resample to output rate -> ring buffer
-> virtual mic (VB-CABLE Input).

Bluetooth mics often run at 16kHz (HFP) or 44.1kHz; instead of failing we
resample. Linear-interpolation resampling with a one-pole anti-alias filter
on downsample is not studio quality, but for voice into RNNoise it is fine
and costs almost no CPU on an old laptop.
"""
import json
import os
import sys
import threading
import time

import numpy as np

from rnnoise import RNNoise, FRAME, SR

APP_NAME = "MuteNoise"
SETTINGS_FILE = "mutenoise-settings.json"


# ---------------------------------------------------------------- resampler
class Resampler:
    """Streaming band-limited (windowed-sinc) resampler.

    The old linear-interpolation resampler left strong spectral
    images when upsampling a 16kHz Bluetooth mic to 48kHz (and
    aliasing on the way down) - a harsh, metallic edge on the voice
    that RNNoise then exaggerated. A 32-tap Hann-windowed sinc
    kernel suppresses those images by >40dB for ~1ms of latency
    and negligible CPU (one small matrix multiply per callback).
    """

    TAPS = 16  # kernel half-width in output-rate samples

    def __init__(self, in_sr, out_sr):
        self.in_sr = int(in_sr)
        self.out_sr = int(out_sr)
        self.ratio = self.in_sr / self.out_sr  # input samples per output
        self._scale = max(1.0, self.ratio)  # anti-alias stretch
        self._half = self.TAPS * self._scale  # half-width, input samples
        self._k_half = int(np.ceil(self._half))
        # Zero history before sample 0 so the first output lines up
        # with the first input sample (no start-up time shift).
        self._buf = np.zeros(self._k_half, dtype=np.float32)
        self._pos = float(self._k_half)  # next output pos inside _buf

    def process(self, x):
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if self.in_sr == self.out_sr:
            return x.copy()
        if len(x):
            self._buf = np.concatenate([self._buf, x])
        # Only emit outputs whose whole kernel is inside the buffer.
        last = len(self._buf) - 1 - self._half
        if self._pos > last:
            return np.zeros(0, dtype=np.float32)
        n_out = int(np.floor((last - self._pos) / self.ratio)) + 1
        pos = self._pos + np.arange(n_out) * self.ratio
        centre = np.floor(pos).astype(np.int64)
        k = centre[:, None] + np.arange(-self._k_half,
                                         self._k_half + 1)[None, :]
        d = pos[:, None] - k  # distance in input samples
        # Windowed sinc, cutoff at the lower Nyquist.
        w = np.sinc(d / self._scale) * (
            0.5 + 0.5 * np.cos(np.pi * d / self._half))
        w[np.abs(d) >= self._half] = 0.0
        w /= np.sum(w, axis=1, keepdims=True)  # exact DC gain
        out = np.sum(self._buf[k] * w, axis=1)
        self._pos = float(pos[-1] + self.ratio)
        # Drop input no future kernel can reach.
        drop = int(np.floor(self._pos - self._half)) - 1
        if drop > 0:
            self._buf = self._buf[drop:]
            self._pos -= drop
        return out.astype(np.float32)


# ---------------------------------------------------------------- ring buffer
class RingBuffer:
    """Thread-safe mono float32 ring buffer with drop-oldest overflow."""

    def __init__(self, capacity):
        self.capacity = int(capacity)
        self._buf = np.zeros(self.capacity, dtype=np.float32)
        self._read = 0
        self._write = 0
        self._size = 0
        self._lock = threading.Lock()
        self.underruns = 0
        self.dropped = 0

    def write(self, x):
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        with self._lock:
            if len(x) >= self.capacity:
                self.dropped += self._size + len(x) - self.capacity
                x = x[-self.capacity:]
                self._buf[:] = x
                self._read = 0
                self._write = 0
                self._size = self.capacity
                return
            overflow = self._size + len(x) - self.capacity
            if overflow > 0:
                self.dropped += overflow
                self._read = (self._read + overflow) % self.capacity
                self._size -= overflow
            end = self._write + len(x)
            if end <= self.capacity:
                self._buf[self._write:end] = x
            else:
                first = self.capacity - self._write
                self._buf[self._write:] = x[:first]
                self._buf[:len(x) - first] = x[first:]
            self._write = end % self.capacity
            self._size += len(x)

    def read(self, n):
        with self._lock:
            take = min(n, self._size)
            out = np.zeros(n, dtype=np.float32)
            if take:
                end = self._read + take
                if end <= self.capacity:
                    out[:take] = self._buf[self._read:end]
                else:
                    first = self.capacity - self._read
                    out[:first] = self._buf[self._read:]
                    out[first:take] = self._buf[:take - first]
                self._read = end % self.capacity
                self._size -= take
            if take < n:
                self.underruns += 1
            return out

    def drop(self, n):
        with self._lock:
            take = min(int(n), self._size)
            if take > 0:
                self._read = (self._read + take) % self.capacity
                self._size -= take
                self.dropped += take
            return take

    @property
    def size(self):
        with self._lock:
            return self._size

    def clear(self):
        with self._lock:
            self._read = self._write = self._size = 0



class JitterBuffer:
    """Output-side jitter buffer between the mic clock and the cable clock.

    Root cause of "voice mostly absent, occasionally bits" on Bluetooth:
    the old code drained a plain ring buffer from the first output
    callback, so every Bluetooth/WASAPI delivery hiccup (input arrives
    in bursts, output asks every ~20ms) became a silence gap, and clock
    drift between the headset and VB-CABLE emptied the buffer over time.

    Fix: prime ~150ms before outputting anything, stretch a short
    buffer instead of padding silence, re-prime after a real underrun,
    and trim excess so latency cannot grow without bound.
    """

    def __init__(self, sample_rate, target_ms=150, capacity_s=1.0):
        self.sr = int(sample_rate)
        self.target = max(256, int(self.sr * target_ms / 1000))
        self.ring = RingBuffer(max(int(self.sr * capacity_s), self.target * 2))
        self.primed = False
        self.underruns = 0
        self.stretches = 0
        self.reprimes = 0

    def write(self, x):
        self.ring.write(x)

    @property
    def size(self):
        return self.ring.size

    @property
    def dropped(self):
        return self.ring.dropped

    def read(self, n):
        n = int(n)
        if not self.primed:
            if self.ring.size < self.target:
                return np.zeros(n, dtype=np.float32)
            self.primed = True
        # Latency cap / drift: if the mic clock runs fast the buffer
        # grows forever; drop back toward target (oldest audio first).
        excess = self.ring.size - int(self.target * 2.5)
        if excess > 0:
            self.ring.drop(excess)
        if self.ring.size >= n:
            return self.ring.read(n)
        avail = self.ring.size
        if avail >= max(64, n // 2):
            # Short but usable: stretch what we have to fill the
            # block instead of chopping voice with silence. Plain
            # resampling here dropped the pitch by up to an octave
            # for a block at a time (robotic warble); overlap-add
            # grains keep the pitch and only lengthen the sound.
            x = self.ring.read(avail)
            self.stretches += 1
            return self._ola_stretch(x, n)
        # Real underrun (device stall/disconnect): play what is left,
        # then re-prime so the next audio is continuous, not chopped.
        self.underruns += 1
        self.reprimes += 1
        self.primed = False
        out = np.zeros(n, dtype=np.float32)
        if avail:
            out[:avail] = self.ring.read(avail)
        return out

    @staticmethod
    def _ola_stretch(x, n):
        """Lengthen x to n samples, pitch preserved (WSOLA-lite).

        Grains are overlap-added at a fixed synthesis hop; each
        grain's analysis position is nudged (search +-64 samples)
        to line up in phase with the audio already synthesized,
        so periodic voice does not cancel itself out."""
        avail = len(x)
        grain = min(256, avail)
        hop = max(32, grain // 2)
        window = np.hanning(grain).astype(np.float32)
        offset = grain  # pre-roll so edges are fully windowed
        out = np.zeros(n + 2 * grain, dtype=np.float32)
        norm = np.zeros(n + 2 * grain, dtype=np.float32)
        factor = n / float(avail)
        pos_out = -hop
        while pos_out < n:
            nominal = int(round(pos_out / factor))
            best = min(max(nominal, 0), avail - grain)
            overlap = grain - hop
            if pos_out > -hop and overlap > 0:
                target = out[offset + pos_out:
                             offset + pos_out + overlap]
                if np.max(np.abs(target)) > 1e-6:
                    lo = max(0, nominal - 64)
                    hi = min(avail - grain, nominal + 64)
                    cand = np.arange(lo, hi + 1, 4)
                    if len(cand):
                        segs = np.stack(
                            [x[c:c + overlap] for c in cand])
                        score = segs @ target
                        best = int(cand[int(np.argmax(score))])
            out[offset + pos_out:offset + pos_out + grain] += \
                x[best:best + grain] * window
            norm[offset + pos_out:offset + pos_out + grain] += window
            pos_out += hop
        norm[norm < 1e-4] = 1.0
        return (out[offset:offset + n]
                / norm[offset:offset + n]).astype(np.float32)

    def clear(self):
        self.ring.clear()
        self.primed = False


# ---------------------------------------------------------------- voice gain
class VoiceGain:
    """Automatic voice level normalization (AGC), frame by frame.

    Old behaviour was boost-only and very slow, so a quiet Bluetooth
    mic stayed quiet for seconds and a loud mic clipped. This version:
    - targets speech RMS ~0.09 (-21 dBFS), the level call apps like;
    - boosts quiet mics up to 6x AND turns loud mics down to 0.3x;
    - adapts slowly once settled (fast only in the first half
      second) with a deadband, so gain never pumps syllable to
      syllable - that pumping is a big part of "robotic" voice;
    - learns the room noise floor and only adapts on speech-like
      frames, so pauses/fan noise are never pumped up;
    - holds gain through pauses (no breathing/pumping);
    - ramps gain smoothly across each 10ms frame (no clicks/zipper).
    """

    TARGET_RMS = 0.09
    MIN_GAIN = 0.3
    MAX_GAIN = 6.0

    def __init__(self):
        self.gain = 1.0
        self.noise_floor = 0.002
        self.level = 0.0  # smoothed speech RMS estimate
        self._speech_frames = 0

    @staticmethod
    def _rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) \
            if len(x) else 0.0

    def process_frame(self, frame, vad=None):
        """One 480-sample frame in, gain-normalized frame out.

        vad: RNNoise voice probability for (roughly) this frame,
        when available. Without it, loud room noise in pauses
        looks like quiet speech and the gain pumps it up; with it,
        gain only ever adapts on real voice."""
        x = np.asarray(frame, dtype=np.float32).reshape(-1)
        rms = self._rms(x)
        # Speech-like? Clearly above the learned noise floor,
        # and RNNoise agrees it is voice (when we have its VAD).
        gate = max(0.004, self.noise_floor * 2.5)
        if rms > gate and (vad is None or vad > 0.35):
            self._speech_frames += 1
            # Fast acquisition only at the very start (first ~0.5s
            # of speech); after that, slow tracking so the gain
            # does not ride every syllable.
            settling = self._speech_frames <= 50
            if rms > self.level:
                coef = 0.25 if settling else 0.06
            else:
                coef = 0.05 if settling else 0.012
            self.level += (rms - self.level) * coef \
                if self.level else rms
            want = min(self.MAX_GAIN,
                       max(self.MIN_GAIN, self.TARGET_RMS / self.level))
            if abs(want - self.gain) < 0.10 * self.gain and not settling:
                new_gain = self.gain  # deadband: close enough, hold
            else:
                if settling:
                    step = 0.10 if want < self.gain else 0.05
                else:
                    # tau ~0.5s down (clip protection), ~1.2s up.
                    step = 0.02 if want < self.gain else 0.008
                new_gain = self.gain + (want - self.gain) * step
        else:
            # Pause / room noise: learn the floor, hold the gain.
            # Floor falls fast, rises very slowly so speech tails
            # do not teach it that voice is "noise".
            if rms < self.noise_floor:
                self.noise_floor += (rms - self.noise_floor) * 0.2
            else:
                self.noise_floor += (rms - self.noise_floor) * 0.005
            self.noise_floor = min(max(self.noise_floor, 0.0002), 0.05)
            new_gain = self.gain
        if new_gain == self.gain or len(x) == 0:
            self.gain = new_gain
            return (x * self.gain).astype(np.float32)
        ramp = np.linspace(self.gain, new_gain, len(x),
                           dtype=np.float32)
        self.gain = new_gain
        return (x * ramp).astype(np.float32)


def soft_limit(x, knee=0.85):
    """Identity below the knee, tanh soft-clip above it (max 1.0)."""
    x = np.asarray(x, dtype=np.float32)
    ax = np.abs(x)
    over = ax > knee
    if not np.any(over):
        return x.copy()
    y = x.copy()
    y[over] = np.sign(x[over]) * (
        knee + (1.0 - knee) * np.tanh((ax[over] - knee) / (1.0 - knee)))
    return y.astype(np.float32)


# ---------------------------------------------------------------- processor
class FrameProcessor:
    """Buffers arbitrary chunks into 480-sample RNNoise frames at 48kHz."""

    def __init__(self, denoiser=None, strength=1.0, bypass=False):
        self.denoiser = denoiser
        self.strength = float(strength)
        self.bypass = bool(bypass)
        self._pending = np.zeros(0, dtype=np.float32)
        self.voice_gain = VoiceGain()
        # RNNoise output is delayed exactly TWO frames (20ms: the
        # analysis window is [prev, curr] and synthesis uses the
        # previous analysis - delayed_X in denoise.c; verified by
        # cross-correlation). The dry signal mixed back for
        # naturalness MUST be delayed by the same amount, otherwise
        # wet+dry comb-filter each other into a metallic/robotic
        # voice. This was the main "robot" bug.
        self._dry_tail = np.zeros(2 * FRAME, dtype=np.float32)
        self.vad = 0.0
        self.in_level = 0.0
        self.out_level = 0.0

    @property
    def gain(self):
        return self.voice_gain.gain

    @staticmethod
    def _rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0

    def process(self, x48):
        """x48: mono float32 @48kHz, any length. Returns processed audio
        (may be shorter; remainder is kept for the next call)."""
        x = np.asarray(x48, dtype=np.float32).reshape(-1)
        if len(x):
            self.in_level = max(self._rms(x), self.in_level * 0.7)
        self._pending = np.concatenate([self._pending, x])
        # Never let a stall build up seconds of stale audio.
        if len(self._pending) > SR // 2:
            self._pending = self._pending[-(SR // 2):]
        n_frames = len(self._pending) // FRAME
        if n_frames == 0:
            return np.zeros(0, dtype=np.float32)
        ready = self._pending[:n_frames * FRAME]
        self._pending = self._pending[n_frames * FRAME:]
        if self.bypass:
            out = ready.copy()  # true bypass: untouched original voice
            self._dry_tail = ready[-2 * FRAME:].copy()
        else:
            # Voice gain first, per frame: RNNoise and call apps both
            # work best when speech arrives at a steady level,
            # whether the mic is a whisper-quiet headset or a loud
            # laptop mic next to the user's mouth.
            if self.denoiser is None or self.strength <= 0.001:
                # Strength 0 = original voice (level-normalized),
                # NEVER silence.
                boosted = np.concatenate([
                    self.voice_gain.process_frame(ready[i:i + FRAME])
                    for i in range(0, len(ready), FRAME)])
                out = boosted
                self._dry_tail = boosted[-2 * FRAME:].copy()
            else:
                # Frame by frame so RNNoise's VAD can stop the
                # voice gain adapting on room noise in pauses.
                # Pure wet from RNNoise; the mix happens here, once,
                # against dry delayed by RNNoise's two-frame delay.
                self.denoiser.strength = 1.0
                wet_w = 0.90 * min(1.0, self.strength)
                frames_out = []
                for i in range(0, len(ready), FRAME):
                    boosted = self.voice_gain.process_frame(
                        ready[i:i + FRAME], vad=self.vad)
                    wet = self.denoiser.process(boosted)
                    self.vad = getattr(self.denoiser, "last_vad",
                                       self.vad)
                    dry_aligned = self._dry_tail[:FRAME]
                    self._dry_tail = np.concatenate(
                        [self._dry_tail[FRAME:], boosted])
                    # Even at slider 100 keep 10% aligned dry voice
                    # so RNNoise can never gate the voice to
                    # silence or strip it to a robot on narrowband
                    # Bluetooth audio.
                    frames_out.append(
                        wet * wet_w + dry_aligned * (1.0 - wet_w))
                out = np.concatenate(frames_out)
        # Peak limiter with a knee: identity below 0.85, soft above.
        # (The old always-on tanh() distorted every sample - up to
        # 10% at normal voice peaks - adding harsh harmonics.)
        if not self.bypass:
            out = soft_limit(out)
        out = np.clip(out, -1.0, 1.0).astype(np.float32)
        if len(out):
            self.out_level = max(self._rms(out), self.out_level * 0.7)
        return out


def process_recording(samples, sample_rate, strength=1.0, denoiser=None):
    """Noise-test helper: process a whole recording offline.

    Returns (before, after) mono float32 @48kHz, same length, so the
    app can play the raw mic recording and the cleaned version back
    to back. Uses the exact live pipeline (voice gain + RNNoise +
    dry floor + limiter), just not in real time."""
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    if int(sample_rate) != SR:
        x = Resampler(int(sample_rate), SR).process(x)
    before = np.clip(x, -1.0, 1.0).astype(np.float32)
    proc = FrameProcessor(denoiser, strength=float(strength))
    # Pad so the last partial frame is processed too, then trim.
    pad = (-len(before)) % FRAME
    padded = np.concatenate([before, np.zeros(pad, dtype=np.float32)]) \
        if pad else before
    # Feed in small chunks: FrameProcessor caps its pending buffer
    # (live stall protection), a whole recording at once would be
    # truncated to the last half second.
    after = np.concatenate([
        proc.process(padded[i:i + FRAME * 10])
        for i in range(0, len(padded), FRAME * 10)])[:len(before)] \
        if len(padded) else padded
    if len(after) < len(before):  # defensive: never return short
        after = np.concatenate(
            [after, np.zeros(len(before) - len(after), dtype=np.float32)])
    return before, after.astype(np.float32)


# ---------------------------------------------------------------- settings
def settings_path():
    r"""Always %APPDATA%\MuteNoise\mutenoise-settings.json on Windows.

    Never next to the exe: users run it from Downloads/Desktop and a
    visible settings json there is clutter (user screenshot)."""
    base = os.environ.get("APPDATA")
    if base:
        return os.path.join(base, APP_NAME, SETTINGS_FILE)
    return os.path.join(os.path.expanduser("~"), ".config",
                        APP_NAME, SETTINGS_FILE)


def _appdata_settings_path():
    return settings_path()


def _legacy_settings_path():
    # Old versions saved next to the exe/app.py; read once to migrate.
    if getattr(sys, "frozen", False):
        here = os.path.dirname(os.path.abspath(sys.executable))
    else:
        here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, SETTINGS_FILE)


DEFAULT_SETTINGS = {
    "input_device_name": "",
    "output_device_name": "CABLE Input",
    "strength": 75,
    "bypass": False,
    "autostart": False,
    "windows_startup": False,
    "startup_auto_enabled": False,
    "minimize_to_tray": True,
    "mic_on_demand": True,
    "language": "en",
    "theme": "light",
    "virtual_mic_original": "",
    "previous_default_mic_ids": {},
    "skipped_update_version": "",
    "settings_version": 3,
}


def _clean_settings(saved):
    """Coerce saved values to safe types; a hand-edited/corrupt settings
    file must never crash startup."""
    data = dict(DEFAULT_SETTINGS)
    if not isinstance(saved, dict):
        return data
    for key in ("input_device_name", "output_device_name",
                "virtual_mic_original", "skipped_update_version"):
        if isinstance(saved.get(key), str):
            data[key] = saved[key]
    try:
        data["strength"] = max(0, min(100, int(float(saved["strength"]))))
    except Exception:
        pass
    # Migrations (each once; intentional values saved by a current
    # version are respected):
    # - v<2: strength 0 came from an accidental slider drag and
    #   auto-started forever with no suppression (user screenshot).
    # - v<3: the old default was 100, which sounds robotic; anyone
    #   still at >=95 from that era moves to the natural 75.
    try:
        version = int(saved.get("settings_version") or 1)
    except Exception:
        version = 1
    if version < 2 and data["strength"] == 0:
        data["strength"] = 75
    if version < 3 and data["strength"] >= 95:
        data["strength"] = 75
    data["settings_version"] = 3
    if saved.get("language") in ("bn", "en"):
        data["language"] = saved["language"]
    if saved.get("theme") in ("light", "dark"):
        data["theme"] = saved["theme"]
    saved_defaults = saved.get("previous_default_mic_ids")
    if isinstance(saved_defaults, dict):
        data["previous_default_mic_ids"] = {
            str(k): v for k, v in saved_defaults.items()
            if isinstance(v, str) and v}
    for key in ("bypass", "autostart", "windows_startup",
                "startup_auto_enabled", "minimize_to_tray",
                "mic_on_demand"):
        if isinstance(saved.get(key), bool):
            data[key] = saved[key]
    return data


def load_settings(path=None):
    candidates = [path] if path else [settings_path(),
                                       _legacy_settings_path()]
    for cand in candidates:
        try:
            with open(cand, "r", encoding="utf-8") as f:
                return _clean_settings(json.load(f))
        except Exception:
            continue
    return dict(DEFAULT_SETTINGS)


def save_settings(data, path=None):
    merged = _clean_settings(data if isinstance(data, dict) else {})
    candidates = [path] if path else [settings_path()]
    for cand in candidates:
        try:
            os.makedirs(os.path.dirname(cand) or ".", exist_ok=True)
            with open(cand, "w", encoding="utf-8") as f:
                json.dump(merged, f, indent=2, ensure_ascii=False)
            return True
        except Exception:
            continue
    return False


def match_device(devices, saved_name, prefer_substr=None):
    """devices: list of (index, name). Return position in list or None.
    Matches by exact name first, then substring — device indices change
    between reboots, names are stable."""
    if isinstance(saved_name, str) and saved_name:
        for pos, (_i, name) in enumerate(devices):
            if name == saved_name:
                return pos
        low = saved_name.lower()
        for pos, (_i, name) in enumerate(devices):
            if low in name.lower() or name.lower() in low:
                return pos
    if prefer_substr:
        for pos, (_i, name) in enumerate(devices):
            if prefer_substr.lower() in name.lower():
                return pos
    return None


# ---------------------------------------------------------------- live engine
class LiveEngine:
    """sounddevice streams + watchdog auto-reconnect.

    Input and output are separate streams so each can run at its own
    native sample rate; resamplers bridge to/from 48kHz.
    """

    def __init__(self, on_status=None):
        self.on_status = on_status or (lambda msg, ok=True: None)
        self.processor = None
        self.in_stream = None
        self.out_stream = None
        self.ring = None
        self.in_sr = SR
        self.out_sr = SR
        self.running = False
        self._want_run = False
        self._in_dev = None
        self._out_dev = None
        self._in_name = ''
        self._out_name = ''
        self._last_cb = 0.0
        self._last_out_cb = 0.0
        self.in_channels = 1
        self.out_channels = 1
        self.xruns = 0
        self._watchdog = None
        self._lock = threading.Lock()
        self.reconnects = 0
        self._generation = 0  # invalidates stale watchdog threads
        self.callback_errors = 0
        # On-demand mic: real-mic capture only while another app
        # uses the virtual mic (see demand.py). capture_active is
        # False while waiting idle - Windows then shows no mic icon.
        self.on_demand = False
        self.capture_active = False
        self._demand_probe = None
        self._gate = None
        self._in_res = None
        self._out_res = None
        self._in_channel = 0
        self._chan_switch_votes = 0

    # -- device helpers -------------------------------------------------
    @staticmethod
    def _device_channels(sd, index, kind):
        """Channels to open: stereo when the device offers it.

        VB-CABLE Input is a stereo device; opening it mono under
        WASAPI can land the voice on one channel only, and some call
        apps then hear near-silence. Likewise a stereo mic may carry
        voice on one channel only. Open up to 2 channels both ways
        and mix/duplicate in the callbacks."""
        try:
            info = sd.query_devices(index)
            key = ("max_input_channels" if kind == "in"
                   else "max_output_channels")
            return max(1, min(2, int(info.get(key) or 1)))
        except Exception:
            return 1

    @classmethod
    def _device_sr(cls, sd, index, kind, channels=1):
        """Pick a sample rate the device actually accepts. WASAPI shared
        mode only accepts the rate set in Windows Sound settings, which
        is the device default; Bluetooth HFP is often 16kHz. If the
        default is rejected, probe common rates instead of failing."""
        try:
            info = sd.query_devices(index)
            default = int(info.get("default_samplerate") or SR)
            if not 8000 <= default <= 192000:
                default = SR
        except Exception:
            default = SR
        check = getattr(sd, "check_input_settings" if kind == "in"
                        else "check_output_settings", None)
        if check is None:
            return default
        for sr in dict.fromkeys([default, SR, 44100, 32000, 24000,
                                 16000, 22050, 11025, 8000, 96000]):
            for ch in dict.fromkeys([channels, 1]):
                try:
                    check(device=index, samplerate=sr, channels=ch,
                          dtype="float32")
                    return sr
                except Exception:
                    continue
        return default  # let stream open raise the real error

    # Attempt order matters on real Windows PCs:
    # 1) ~80ms latency, 20ms blocks: stable for Bluetooth HFP +
    #    VB-CABLE (the old "low" latency opened fine but delivered
    #    bursty audio -> chopped voice in calls).
    # 2) low latency, 3) driver defaults, 4) mono fallback for
    #    drivers that reject stereo opens (some MME/WDM-KS).
    @staticmethod
    def _attempts(channels, sr):
        block = max(128, int(sr * 0.02))
        return [(0.08, channels, block), ("low", channels, block),
                (None, channels, 0), (None, 1, 0)]

    def _prepare(self, sd, in_dev, out_dev):
        self.in_channels = self._device_channels(sd, in_dev, "in")
        self.out_channels = self._device_channels(sd, out_dev, "out")
        self.in_sr = self._device_sr(sd, in_dev, "in", self.in_channels)
        self.out_sr = self._device_sr(sd, out_dev, "out", self.out_channels)
        self._in_res = Resampler(self.in_sr, SR)
        self._out_res = Resampler(SR, self.out_sr)
        # Jitter buffer (~150ms prime) absorbs Bluetooth burst delivery
        # and headset/cable clock drift; see JitterBuffer docstring.
        self.ring = JitterBuffer(self.out_sr, target_ms=150)

    def _in_cb(self, indata, frames, time_info, status):
        # An exception inside a PortAudio callback can kill the
        # stream silently; never let one escape.
        self._last_cb = time.monotonic()
        if status:
            self.xruns += 1
        try:
            data = np.asarray(indata, dtype=np.float32)
            if data.ndim == 1:
                x = data
            elif data.shape[1] == 1:
                x = data[:, 0]
            else:
                # Voice may live on one channel only (headsets):
                # take the louder channel instead of averaging it
                # down with a silent one - but stick to it. Picking
                # per-block flipped channels mid-word whenever the
                # levels crossed, chopping the voice.
                rms = np.sqrt(np.mean(data.astype(np.float64) ** 2,
                                      axis=0))
                cur = min(self._in_channel, data.shape[1] - 1)
                loudest = int(np.argmax(rms))
                if loudest != cur and rms[loudest] > 2.0 * max(rms[cur], 1e-6):
                    self._chan_switch_votes += 1
                    if self._chan_switch_votes >= 5:
                        cur = loudest
                        self._chan_switch_votes = 0
                else:
                    self._chan_switch_votes = 0
                self._in_channel = cur
                x = data[:, cur]
            y48 = self.processor.process(self._in_res.process(x))
            if len(y48):
                self.ring.write(self._out_res.process(y48))
        except Exception:
            self.callback_errors += 1

    def _out_cb(self, outdata, frames, time_info, status):
        self._last_out_cb = time.monotonic()
        if status:
            self.xruns += 1
        try:
            mono = self.ring.read(frames)
            if outdata.ndim == 1:
                outdata[:] = mono
            else:
                # Duplicate to every channel (stereo CABLE Input):
                # call apps must hear voice on both channels.
                for ch in range(outdata.shape[1]):
                    outdata[:, ch] = mono
        except Exception:
            self.callback_errors += 1
            try:
                outdata[:] = 0
            except Exception:
                pass

    def _open_input(self, sd, in_dev):
        """Open only the real-mic capture stream. Closing this is
        what makes the Windows mic-in-use icon disappear."""
        self._close_input()
        self._in_res = Resampler(self.in_sr, SR)
        last_err = None
        for latency, ch, block in self._attempts(self.in_channels,
                                                 self.in_sr):
            try:
                kw = {} if latency is None else {"latency": latency}
                self.in_stream = sd.InputStream(
                    samplerate=self.in_sr, blocksize=block,
                    dtype="float32", channels=ch, device=in_dev,
                    callback=self._in_cb, **kw)
                self.in_stream.start()
                self.in_channels = ch
                self._last_cb = time.monotonic()
                return
            except Exception as e:
                last_err = e
                self._close_input()
        raise last_err

    def _open_output(self, sd, out_dev):
        self._close_output()
        last_err = None
        for latency, ch, block in self._attempts(self.out_channels,
                                                 self.out_sr):
            try:
                kw = {} if latency is None else {"latency": latency}
                self.out_stream = sd.OutputStream(
                    samplerate=self.out_sr, blocksize=block,
                    dtype="float32", channels=ch, device=out_dev,
                    callback=self._out_cb, **kw)
                self.out_stream.start()
                self.out_channels = ch
                self._last_out_cb = time.monotonic()
                return
            except Exception as e:
                last_err = e
                self._close_output()
        raise last_err

    def _open_streams(self, sd, in_dev, out_dev, open_input=True):
        self._prepare(sd, in_dev, out_dev)
        try:
            self._open_output(sd, out_dev)
            if open_input:
                self._open_input(sd, in_dev)
        except Exception:
            self._close_streams()
            raise
        self._last_cb = time.monotonic()
        self._last_out_cb = self._last_cb

    @staticmethod
    def _close_one(stream):
        if stream is not None:
            try:
                stream.stop(); stream.close()
            except Exception:
                pass

    def _close_input(self):
        self._close_one(self.in_stream)
        self.in_stream = None

    def _close_output(self):
        self._close_one(self.out_stream)
        self.out_stream = None

    def _close_streams(self):
        self._close_input()
        self._close_output()

    # -- public ---------------------------------------------------------
    def start(self, in_dev, out_dev, strength=1.0, bypass=False,
              in_name='', out_name='', on_demand=False,
              demand_probe=None):
        import sounddevice as sd  # imported here so tests don't need it
        with self._lock:
            self.stop_locked()
            self._generation += 1
            gen = self._generation
            denoiser = RNNoise(strength=strength)
            self.processor = FrameProcessor(denoiser, strength, bypass)
            self._in_dev, self._out_dev = in_dev, out_dev
            self._in_name, self._out_name = in_name, out_name
            self.on_demand = bool(on_demand)
            self._demand_probe = demand_probe
            self._gate = None
            open_input = True
            if self.on_demand:
                from demand import DemandGate, virtual_mic_in_use
                if self._demand_probe is None:
                    self._demand_probe = virtual_mic_in_use
                self._gate = DemandGate()
                try:
                    demand = self._demand_probe()
                except Exception:
                    demand = None
                if demand is False:
                    # Nobody is using the virtual mic: start idle,
                    # real mic stays OFF (no Windows mic icon)
                    # until an app asks for it.
                    open_input = False
                    self._gate.active = False
                    self._gate.known = True
                elif demand is True:
                    self._gate.known = True
                # demand None: detection unavailable -> always-on.
            try:
                self._open_streams(sd, in_dev, out_dev,
                                   open_input=open_input)
            except Exception:
                self.stop_locked()  # close denoiser, clear state
                raise
            self.capture_active = open_input
            self.running = True
            self._want_run = True
            self._watchdog = threading.Thread(
                target=self._watch, args=(sd, gen), daemon=True)
            self._watchdog.start()

    def stop_locked(self):
        self._generation += 1
        self._want_run = False
        self.running = False
        self.capture_active = False
        self._close_streams()
        if self.processor is not None and self.processor.denoiser is not None:
            try:
                self.processor.denoiser.close()
            except Exception:
                pass
        self.processor = None

    def stop(self):
        with self._lock:
            self.stop_locked()

    def set_strength(self, v):
        if self.processor:
            self.processor.strength = float(v)

    def set_bypass(self, v):
        if self.processor:
            self.processor.bypass = bool(v)

    @property
    def in_level(self):
        return self.processor.in_level if self.processor else 0.0

    @property
    def out_level(self):
        return self.processor.out_level if self.processor else 0.0

    @property
    def mic_waiting(self):
        """Running but real mic intentionally off until an app
        uses the virtual mic (on-demand mode)."""
        return bool(self.running and self.on_demand
                    and not self.capture_active)

    @property
    def vad(self):
        return self.processor.vad if self.processor else 0.0

    @staticmethod
    def _resolve(sd, name, kind, fallback):
        if not name:
            return fallback
        try:
            devs = []
            for i, d in enumerate(sd.query_devices()):
                ch = d['max_input_channels'] if kind == 'in' else d['max_output_channels']
                if ch > 0:
                    devs.append((i, d['name']))
            pos = match_device(devs, name)
            return devs[pos][0] if pos is not None else fallback
        except Exception:
            return fallback

    # -- watchdog -------------------------------------------------------
    def _demand_step(self, sd, gen):
        """On-demand mic: open/close real-mic capture to match
        whether another app is using the virtual mic. Returns
        False when this watchdog generation is stale."""
        if not self.on_demand or self._gate is None:
            return True
        try:
            demand = self._demand_probe()
        except Exception:
            demand = None
        want = self._gate.update(demand)
        if want == self.capture_active:
            return True
        with self._lock:
            if not self._want_run or gen != self._generation:
                return False
            if want and not self.capture_active:
                in_dev = self._resolve(sd, self._in_name, 'in',
                                       self._in_dev)
                self._in_dev = in_dev
                if self.ring is not None:
                    self.ring.clear()
                self._open_input(sd, in_dev)
                self.capture_active = True
            elif not want and self.capture_active:
                self._close_input()
                self.capture_active = False
                if self.ring is not None:
                    self.ring.clear()
        return True

    def _watch(self, sd, gen):
        """Poll on-demand mic state; if callbacks stop (Bluetooth
        drop, device unplugged), reopen the streams with backoff
        until the user presses Stop."""
        backoff = 1.0
        while self._want_run and gen == self._generation:
            time.sleep(0.25)
            if not self._want_run or gen != self._generation:
                return
            try:
                if not self._demand_step(sd, gen):
                    return
            except Exception:
                # Mic open failed on resume (device busy/gone):
                # mark inactive so we retry, with backoff outside
                # any lock so Stop never freezes.
                self.capture_active = False
                if self._gate is not None:
                    self._gate.active = False
                time.sleep(backoff)
                backoff = min(backoff * 2, 5.0)
                continue
            try:
                now = time.monotonic()
                out_alive = (self.out_stream is not None
                             and self.out_stream.active
                             and now - self._last_out_cb < 2.5)
                in_alive = (not self.capture_active
                            or (self.in_stream is not None
                                and self.in_stream.active
                                and now - self._last_cb < 2.5))
                alive = out_alive and in_alive
            except Exception:
                alive = False
            if alive:
                backoff = 1.0
                continue
            self.on_status(
                "Mic disconnect hoyeche - abar connect korar chesta korchi... "
                "/ Mic disconnected, reconnecting...", ok=False)
            failed = False
            with self._lock:
                if not self._want_run or gen != self._generation:
                    return
                self._close_streams()
                try:
                    # device indices may change after a Bluetooth drop;
                    # re-resolve by saved name when possible
                    in_dev = self._resolve(sd, self._in_name, 'in', self._in_dev)
                    out_dev = self._resolve(sd, self._out_name, 'out', self._out_dev)
                    self._in_dev, self._out_dev = in_dev, out_dev
                    self._open_streams(
                        sd, in_dev, out_dev,
                        open_input=self.capture_active)
                    self.reconnects += 1
                    self.on_status(
                        "Abar connect hoyeche. / Reconnected.", ok=True)
                    backoff = 1.0
                except Exception:
                    failed = True
            if failed:
                # Sleep OUTSIDE the lock, otherwise Stop freezes the GUI
                # for up to 10 seconds.
                time.sleep(backoff)
                backoff = min(backoff * 2, 10.0)
