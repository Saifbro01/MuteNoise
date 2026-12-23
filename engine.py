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
    """Streaming linear resampler. Feed chunks, get chunks back."""

    def __init__(self, in_sr, out_sr):
        self.in_sr = int(in_sr)
        self.out_sr = int(out_sr)
        self.ratio = self.in_sr / self.out_sr  # input samples per output
        self._buf = np.zeros(0, dtype=np.float32)
        self._pos = 0.0  # fractional read position inside _buf
        # one-pole lowpass coefficient for anti-aliasing when downsampling
        self._lp = 0.0
        self._alpha = 1.0
        if self.ratio > 1.0:
            # cutoff ~ out_sr/2 relative to in_sr
            self._alpha = float(1.0 - np.exp(-2.0 * np.pi * 0.45 / self.ratio))

    def process(self, x):
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if self.in_sr == self.out_sr:
            return x.copy()
        if self._alpha < 1.0:
            # simple IIR lowpass, sample by sample (chunks are small)
            y = np.empty_like(x)
            lp = self._lp
            a = self._alpha
            for i, v in enumerate(x):
                lp += a * (v - lp)
                y[i] = lp
            self._lp = lp
            x = y
        self._buf = np.concatenate([self._buf, x])
        if self._pos >= len(self._buf) - 1:
            return np.zeros(0, dtype=np.float32)
        n_out = int(np.floor((len(self._buf) - 1 - 1e-6 - self._pos) / self.ratio)) + 1
        if n_out <= 0:
            return np.zeros(0, dtype=np.float32)
        idx = self._pos + np.arange(n_out) * self.ratio
        base = np.floor(idx).astype(np.int64)
        frac = (idx - base).astype(np.float32)
        out = self._buf[base] * (1.0 - frac) + self._buf[base + 1] * frac
        consumed = int(np.floor(idx[-1])) + 1
        self._pos = float(idx[-1] + self.ratio - consumed)
        self._buf = self._buf[consumed:]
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
            # Short but usable: time-stretch what we have to fill the
            # block instead of chopping voice with silence.
            x = self.ring.read(avail)
            idx = np.linspace(0, avail - 1, n)
            base = np.floor(idx).astype(np.int64)
            frac = (idx - base).astype(np.float32)
            nxt = np.minimum(base + 1, avail - 1)
            self.stretches += 1
            return (x[base] * (1.0 - frac) + x[nxt] * frac).astype(np.float32)
        # Real underrun (device stall/disconnect): play what is left,
        # then re-prime so the next audio is continuous, not chopped.
        self.underruns += 1
        self.reprimes += 1
        self.primed = False
        out = np.zeros(n, dtype=np.float32)
        if avail:
            out[:avail] = self.ring.read(avail)
        return out

    def clear(self):
        self.ring.clear()
        self.primed = False


# ---------------------------------------------------------------- voice gain
class VoiceGain:
    """Automatic voice level normalization (AGC), frame by frame.

    Old behaviour was boost-only and very slow, so a quiet Bluetooth
    mic stayed quiet for seconds and a loud mic clipped. This version:
    - targets speech RMS ~0.12 (-18 dBFS), the level call apps like;
    - boosts quiet mics up to 10x AND turns loud mics down to 0.3x;
    - learns the room noise floor and only adapts on speech-like
      frames, so pauses/fan noise are never pumped up;
    - holds gain through pauses (no breathing/pumping);
    - ramps gain smoothly across each 10ms frame (no clicks/zipper).
    """

    TARGET_RMS = 0.12
    MIN_GAIN = 0.3
    MAX_GAIN = 10.0

    def __init__(self):
        self.gain = 1.0
        self.noise_floor = 0.002
        self.level = 0.0  # smoothed speech RMS estimate

    @staticmethod
    def _rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) \
            if len(x) else 0.0

    def process_frame(self, frame):
        """One 480-sample frame in, gain-normalized frame out."""
        x = np.asarray(frame, dtype=np.float32).reshape(-1)
        rms = self._rms(x)
        # Speech-like? Clearly above the learned noise floor.
        gate = max(0.004, self.noise_floor * 2.5)
        if rms > gate:
            # Speech level estimate: react fast when voice gets
            # louder (protects from clipping), slow when quieter
            # (a soft word must not slam the gain up).
            coef = 0.25 if rms > self.level else 0.03
            self.level += (rms - self.level) * coef \
                if self.level else rms
            want = min(self.MAX_GAIN,
                       max(self.MIN_GAIN, self.TARGET_RMS / self.level))
            # Gain down (loud) faster than gain up (quiet).
            step = 0.10 if want < self.gain else 0.03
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


# ---------------------------------------------------------------- processor
class FrameProcessor:
    """Buffers arbitrary chunks into 480-sample RNNoise frames at 48kHz."""

    def __init__(self, denoiser=None, strength=1.0, bypass=False):
        self.denoiser = denoiser
        self.strength = float(strength)
        self.bypass = bool(bypass)
        self._pending = np.zeros(0, dtype=np.float32)
        self.voice_gain = VoiceGain()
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
        else:
            # Voice gain first, per frame: RNNoise and call apps both
            # work best when speech arrives at a steady level,
            # whether the mic is a whisper-quiet headset or a loud
            # laptop mic next to the user's mouth.
            boosted = np.concatenate([
                self.voice_gain.process_frame(
                    ready[i:i + FRAME])
                for i in range(0, len(ready), FRAME)])
            if self.denoiser is None or self.strength <= 0.001:
                # Strength 0 = original voice (level-normalized),
                # NEVER silence.
                out = boosted
            else:
                self.denoiser.strength = self.strength
                wet = self.denoiser.process(boosted)
                self.vad = getattr(self.denoiser, "last_vad", self.vad)
                # Voice-preservation floor: keep 10% dry signal at full
                # strength so RNNoise can never gate the voice to
                # silence on narrowband Bluetooth audio. Noise is
                # still ~20dB down.
                dry = 0.10 * min(1.0, self.strength)
                out = wet * (1.0 - dry) + boosted * dry
        # Soft limiter instead of hard clipping (bypass stays exact).
        if not self.bypass:
            out = np.tanh(out)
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
    "strength": 100,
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
    "settings_version": 2,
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
    # Migration: old versions saved strength 0 from an accidental
    # slider drag and then auto-started forever with no suppression
    # (user screenshot: slider stuck at 0). Reset that once to 100;
    # an intentional 0 saved by a current version is respected.
    try:
        version = int(saved.get("settings_version") or 1)
    except Exception:
        version = 1
    if version < 2 and data["strength"] == 0:
        data["strength"] = 100
    data["settings_version"] = 2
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
                # take the louder channel instead of averaging
                # it down with a silent one.
                rms = np.sqrt(np.mean(data.astype(np.float64) ** 2,
                                      axis=0))
                x = data[:, int(np.argmax(rms))]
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
