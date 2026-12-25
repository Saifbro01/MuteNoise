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
import math
import os
import sys
import threading
import time

import numpy as np

from rnnoise import RNNoise, FRAME, SR

APP_NAME = "MuteNoise"
SETTINGS_FILE = "mutenoise-settings.json"


# ---------------------------------------------------------------- sanitising
def sanitize(x):
    """Mono float32 copy with NaN/Inf replaced by 0.

    A single NaN from a glitching driver would otherwise poison
    every stateful stage downstream (resampler history, AGC level,
    RNNoise state, ring buffer) and the mic would stay silent or
    screaming until restart. Non-finite samples become silence;
    the finite audio around them survives."""
    a = np.asarray(x, dtype=np.float32).reshape(-1)
    if a.size and not np.isfinite(a).all():
        a = np.where(np.isfinite(a), a, np.float32(0.0)).astype(np.float32)
        return a
    return a


def _finite_float(v, default):
    try:
        f = float(v)
    except Exception:
        return default
    return f if math.isfinite(f) else default


# ---------------------------------------------------------------- resampler
class Resampler:
    """Streaming band-limited (windowed-sinc) resampler, polyphase.

    The old linear-interpolation resampler left strong spectral
    images when upsampling a 16kHz Bluetooth mic to 48kHz (and
    aliasing on the way down) - a harsh, metallic edge on the voice
    that RNNoise then exaggerated. A 32-tap Hann-windowed sinc
    kernel suppresses those images by >40dB.

    Polyphase implementation: the fractional phase of each output
    sample is quantised to 1/256 of an input sample and the kernel
    for every phase is precomputed once (float32) and cached per
    sample-rate pair, shared by every instance/reconnect. The old
    code rebuilt a float64 sinc/cos matrix on every callback -
    the single biggest CPU cost on an old laptop. Now a callback
    is one float32 gather + multiply-sum.
    """

    TAPS = 16  # kernel half-width in output-rate samples
    PHASES = 256
    _bank_cache = {}
    _bank_lock = threading.Lock()

    def __init__(self, in_sr, out_sr):
        self.in_sr = int(in_sr)
        self.out_sr = int(out_sr)
        self.ratio = self.in_sr / self.out_sr  # input samples per output
        self._scale = max(1.0, self.ratio)  # anti-alias stretch
        self._half = self.TAPS * self._scale  # half-width, input samples
        self._k_half = int(np.ceil(self._half))
        self._bank = self._kernel_bank(self.in_sr, self.out_sr)
        self.reset()

    @classmethod
    def _kernel_bank(cls, in_sr, out_sr):
        key = (int(in_sr), int(out_sr))
        with cls._bank_lock:
            bank = cls._bank_cache.get(key)
            if bank is not None:
                return bank
            ratio = in_sr / out_sr
            scale = max(1.0, ratio)
            half = cls.TAPS * scale
            k_half = int(np.ceil(half))
            offsets = np.arange(-k_half, k_half + 1, dtype=np.float64)
            phases = (np.arange(cls.PHASES, dtype=np.float64)
                      / cls.PHASES)[:, None]
            d = phases - offsets[None, :]  # distance in input samples
            w = np.sinc(d / scale) * (0.5 + 0.5 * np.cos(np.pi * d / half))
            w[np.abs(d) >= half] = 0.0
            w /= np.sum(w, axis=1, keepdims=True)  # exact DC gain
            bank = np.ascontiguousarray(w, dtype=np.float32)
            cls._bank_cache[key] = bank
            return bank

    def reset(self):
        # Zero history before sample 0 so the first output lines up
        # with the first input sample (no start-up time shift).
        self._buf = np.zeros(self._k_half, dtype=np.float32)
        self._pos = float(self._k_half)  # next output pos inside _buf

    def process(self, x):
        x = sanitize(x)
        if self.in_sr == self.out_sr:
            return x.copy()
        if len(x):
            self._buf = np.concatenate([self._buf, x])
        if not math.isfinite(self._pos):  # auto-reset poisoned state
            self.reset()
            return np.zeros(0, dtype=np.float32)
        # Only emit outputs whose whole kernel is inside the buffer.
        last = len(self._buf) - 1 - self._half
        if self._pos > last:
            return np.zeros(0, dtype=np.float32)
        n_out = int(np.floor((last - self._pos) / self.ratio)) + 1
        pos = self._pos + np.arange(n_out, dtype=np.float64) * self.ratio
        centre = np.floor(pos).astype(np.int64)
        phase_idx = ((pos - centre) * self.PHASES).astype(np.int64)
        np.clip(phase_idx, 0, self.PHASES - 1, out=phase_idx)
        k = centre[:, None] + np.arange(-self._k_half,
                                         self._k_half + 1)[None, :]
        segments = self._buf[k]              # float32 gather
        weights = self._bank[phase_idx]      # float32 polyphase rows
        out = np.einsum('ij,ij->i', segments, weights)
        self._pos = float(pos[-1] + self.ratio)
        # Drop input no future kernel can reach.
        drop = int(np.floor(self._pos - self._half)) - 1
        if drop > 0:
            self._buf = self._buf[drop:]
            self._pos -= drop
        return sanitize(out).astype(np.float32)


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
        x = sanitize(x)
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

    def peek(self, n):
        """Copy of the oldest n samples without consuming them."""
        with self._lock:
            take = min(int(n), self._size)
            out = np.zeros(take, dtype=np.float32)
            if take:
                end = self._read + take
                if end <= self.capacity:
                    out[:] = self._buf[self._read:end]
                else:
                    first = self.capacity - self._read
                    out[:first] = self._buf[self._read:]
                    out[first:] = self._buf[:take - first]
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

    Fix: prime before outputting anything, stretch a short buffer
    instead of padding silence, re-prime after a real underrun, and
    trim excess so latency cannot grow without bound.

    Latency: stability first. The prime target starts at ~150ms
    (v1.9.x tried 70ms for lower lag; on Bluetooth headsets and
    older laptops that underran repeatedly and the voice cut out
    again and again). Every stretch/underrun raises the target
    quickly (cap ~320ms) and it does NOT decay during a session:
    decaying back toward a too-small prime caused an endless
    underrun -> re-prime -> decay -> underrun cycle. ~150ms of
    buffer is barely noticeable on a call; chopped voice is.

    Drift: a fast mic clock is trimmed gradually - a few samples
    per read, crossfaded out of the middle of the block - instead
    of the old behaviour of suddenly dropping everything above
    2.5x target (an audible time-jump/click). A hard cap still
    applies after a stall burst, also crossfaded.

    Every discontinuity (prime, stretch, underrun, trim) is
    crossfaded from the last emitted sample so splices do not click.
    """

    FADE = 128  # crossfade length, samples (~2.7ms @48kHz)

    def __init__(self, sample_rate, target_ms=150, capacity_s=1.0):
        self.sr = int(sample_rate)
        self.base_target = max(256, int(self.sr * target_ms / 1000))
        self.target = self.base_target
        self.max_target = max(self.base_target,
                              int(self.sr * 0.320))
        self.ring = RingBuffer(max(int(self.sr * capacity_s),
                                   self.max_target * 2))
        self.primed = False
        self.underruns = 0
        self.stretches = 0
        self.reprimes = 0
        self.trims = 0
        self._last_sample = 0.0
        self._fade_in = True  # first audio fades in from silence
        # Samples needed before (re)starting output. Full target
        # at first; after an underrun only half, so the silence
        # gap while re-priming is as short as possible while
        # still rebuilding real headroom.
        self._prime_needed = self.target

    def write(self, x):
        self.ring.write(sanitize(x))

    @property
    def size(self):
        return self.ring.size

    @property
    def dropped(self):
        return self.ring.dropped

    # -- helpers --------------------------------------------------------
    def _adapt_up(self, ms):
        self.target = min(self.max_target,
                          self.target + max(1, int(self.sr * ms / 1000)))

    def _finish(self, out, fade_in=False, fade_out=False):
        out = sanitize(out).astype(np.float32)
        n = len(out)
        f = min(self.FADE, n)
        if f and (fade_in or self._fade_in):
            w = np.linspace(0.0, 1.0, f, dtype=np.float32)
            out[:f] = self._last_sample * (1.0 - w) + out[:f] * w
        if f and fade_out:
            w = np.linspace(1.0, 0.0, f, dtype=np.float32)
            out[-f:] = out[-f:] * w
        self._fade_in = False
        if n:
            self._last_sample = float(out[-1]) \
                if math.isfinite(float(out[-1])) else 0.0
        return out

    def _read_trimmed(self, n, drop_k):
        """Read n samples while crossfade-deleting drop_k samples
        from the middle (gradual drift compensation: the splice is
        blended, not a hard cut, so pitch/phase do not jump)."""
        total = self.ring.read(n + drop_k)
        if len(total) < n + drop_k or drop_k <= 0:
            return total[:n]
        f = min(self.FADE, n // 2)
        m = max(0, n // 2 - f // 2)
        out = np.empty(n, dtype=np.float32)
        out[:m] = total[:m]
        if f:
            w = np.linspace(0.0, 1.0, f, dtype=np.float32)
            out[m:m + f] = (total[m:m + f] * (1.0 - w)
                            + total[m + drop_k:m + drop_k + f] * w)
        rest = n - m - f
        if rest > 0:
            out[m + f:] = total[m + drop_k + f:m + drop_k + f + rest]
        self.trims += drop_k
        return out

    def read(self, n):
        n = int(n)
        if n <= 0:
            return np.zeros(0, dtype=np.float32)
        if not self.primed:
            if self.ring.size < self._prime_needed:
                return np.zeros(n, dtype=np.float32)
            self.primed = True
            self._fade_in = True
        size = self.ring.size
        # Hard latency cap after a stall burst: crossfade-drop
        # back to ~1.5x target in one go (still click-free).
        hard_cap = int(self.target * 2.5)
        if size > hard_cap and size >= n:
            drop_k = min(size - int(self.target * 1.5),
                         size - n)
            if drop_k > 0:
                return self._finish(self._read_trimmed(n, drop_k))
            size = self.ring.size
        if size >= n:
            # Gradual drift trim: above 1.25x target the mic clock
            # is running fast; shave a few samples per read
            # (~1% max, inaudible) instead of letting latency grow
            # until a big drop is forced.
            excess = size - int(self.target * 1.25)
            if excess > 0 and size >= n + 4:
                drop_k = min(excess, max(4, n // 100), size - n)
                if drop_k > 0:
                    return self._finish(
                        self._read_trimmed(n, drop_k))
            # No decay: headroom earned from a bursty device is
            # kept for the whole session (see class docstring).
            return self._finish(self.ring.read(n))
        avail = size
        if avail >= max(64, n // 4):
            # Short but usable: stretch what we have to fill the
            # block instead of chopping voice with silence. Plain
            # resampling here dropped the pitch by up to an octave
            # for a block at a time (robotic warble); overlap-add
            # grains keep the pitch and only lengthen the sound.
            x = self.ring.read(avail)
            self.stretches += 1
            self._adapt_up(10)
            return self._finish(self._ola_stretch(x, n), fade_in=True)
        # Real underrun (device stall/disconnect): fade out what
        # is left, then re-prime so the next audio is continuous,
        # not chopped. Earn a little more prime headroom.
        self.underruns += 1
        self.reprimes += 1
        self._adapt_up(20)
        self.primed = False
        self._prime_needed = max(n, self.target // 2)
        out = np.zeros(n, dtype=np.float32)
        if avail:
            out[:avail] = self.ring.read(avail)
        return self._finish(out, fade_out=True)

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
        self.target = self.base_target
        self._prime_needed = self.target
        self._last_sample = 0.0
        self._fade_in = True


# ---------------------------------------------------------------- voice gain
class HighPass:
    """75Hz biquad high-pass (RBJ, Q=0.707) at 48kHz.

    Removes DC, handling rumble, fan thump and desk bumps before
    they can drive the AGC or fool RNNoise; voice fundamentals
    (>=100Hz) pass essentially untouched. Stateful across frames;
    auto-resets if its state is ever poisoned by non-finite audio.
    """

    FC = 75.0

    def __init__(self, sample_rate=SR, fc=FC):
        w = 2.0 * np.pi * float(fc) / float(sample_rate)
        alpha = np.sin(w) / (2.0 * 0.7071067811865476)
        cosw = np.cos(w)
        a0 = 1.0 + alpha
        self.b = np.array([(1.0 + cosw) / 2.0, -(1.0 + cosw),
                           (1.0 + cosw) / 2.0], dtype=np.float64) / a0
        self.a = np.array([1.0, -2.0 * cosw / a0,
                           (1.0 - alpha) / a0], dtype=np.float64)
        self.reset()

    def reset(self):
        self._x1 = self._x2 = 0.0
        self._y1 = self._y2 = 0.0

    def process(self, x):
        x = sanitize(x).astype(np.float64)
        if not all(math.isfinite(v) for v in
                   (self._x1, self._x2, self._y1, self._y2)):
            self.reset()  # auto-reset poisoned filter state
        b0, b1, b2 = self.b
        a1, a2 = self.a[1], self.a[2]
        x1, x2, y1, y2 = self._x1, self._x2, self._y1, self._y2
        y = np.empty_like(x)
        # Direct-form loop: 480 samples/frame is trivial, and a
        # Python loop keeps exact state continuity across frames
        # without scipy. (Measured well under 0.1ms/frame.)
        for i in range(len(x)):
            xn = x[i]
            yn = b0 * xn + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            y[i] = yn
            x2, x1 = x1, xn
            y2, y1 = y1, yn
        self._x1, self._x2, self._y1, self._y2 = x1, x2, y1, y2
        return sanitize(y).astype(np.float32)


class VoiceGain:
    """Automatic voice level normalization (AGC), frame by frame.

    Old behaviour was boost-only and very slow, so a quiet Bluetooth
    mic stayed quiet for seconds and a loud mic clipped. This version:
    - targets speech RMS ~0.09 (-21 dBFS), the level call apps like;
    - boosts quiet mics up to 6x AND turns loud mics down to 0.3x;
    - adapts slowly once settled (fast only in the first half
      second) with a deadband, so gain never pumps syllable to
      syllable - that pumping is a big part of "robotic" voice;
    - EXCEPT fast turn-down: a sudden loud frame (mic bumped,
      user leans in, device switch) that would clip is pulled
      down within a frame or two, ramped across the frame so it
      does not click. Slow turn-down meant seconds of clipping;
    - learns the room noise floor and only adapts on speech-like
      frames, so pauses/fan noise are never pumped up;
    - quiet-speech override: when RNNoise's VAD is confident it
      is voice, adapt even if the level is under the noise-floor
      gate - otherwise a whisper-quiet mic whose speech sits
      below the learned floor never gets boosted at all;
    - holds gain through pauses (no breathing/pumping);
    - ramps gain smoothly across each 10ms frame (no clicks/zipper);
    - reset() on reconnect/demand/device change so a gain learned
      for one mic/room is never applied to another.
    """

    TARGET_RMS = 0.09
    MIN_GAIN = 0.3
    MAX_GAIN = 6.0

    def __init__(self):
        self.reset()

    def reset(self):
        self.gain = 1.0
        self.noise_floor = 0.002
        self.level = 0.0  # smoothed speech RMS estimate
        self._speech_frames = 0

    @staticmethod
    def _rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) \
            if len(x) else 0.0

    def _check_state(self):
        if not all(math.isfinite(v) for v in
                   (self.gain, self.noise_floor, self.level)):
            self.reset()  # auto-reset poisoned AGC state
        self.gain = min(self.MAX_GAIN, max(self.MIN_GAIN, self.gain))

    def process_frame(self, frame, vad=None):
        """One 480-sample frame in, gain-normalized frame out.

        vad: RNNoise voice probability for (roughly) this frame,
        when available. Without it, loud room noise in pauses
        looks like quiet speech and the gain pumps it up; with it,
        gain only ever adapts on real voice."""
        self._check_state()
        x = sanitize(frame)
        if vad is not None:
            vad = min(1.0, max(0.0, _finite_float(vad, 0.0)))
        rms = self._rms(x)
        peak = float(np.max(np.abs(x))) if len(x) else 0.0
        # Speech-like? Clearly above the learned noise floor,
        # and RNNoise agrees it is voice (when we have its VAD).
        # Quiet-speech override: confident VAD counts as speech
        # even under the floor gate (but never on near-silence,
        # so a VAD false-positive cannot pump the room up).
        gate = max(0.004, self.noise_floor * 2.5)
        speech = rms > gate and (vad is None or vad > 0.35)
        if not speech and vad is not None and vad > 0.65 \
                and rms > 0.0015:
            speech = True
        if speech:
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
            # Fast turn-down (clip protection): peaks that would
            # clip at the current gain, or a level far above
            # target, pull gain down immediately - still ramped
            # across the frame, so no click.
            if peak * self.gain > 0.98 and peak > 0:
                new_gain = min(self.gain, max(self.MIN_GAIN,
                                              0.90 / peak))
                # Keep the level estimate honest for what follows.
                self.level = max(self.level, rms)
            elif want < self.gain * 0.5:
                new_gain = self.gain + (want - self.gain) * 0.20
            elif abs(want - self.gain) < 0.10 * self.gain \
                    and not settling:
                new_gain = self.gain  # deadband: close enough, hold
            else:
                if settling:
                    step = 0.10 if want < self.gain else 0.05
                else:
                    # tau ~0.5s down, ~1.2s up.
                    step = 0.02 if want < self.gain else 0.008
                new_gain = self.gain + (want - self.gain) * step
        else:
            # Pause / room noise: learn the floor, hold the gain.
            # Floor falls fast, rises very slowly so speech tails
            # do not teach it that voice is "noise". Never learn
            # the floor from confident-voice frames.
            if vad is None or vad <= 0.65:
                if rms < self.noise_floor:
                    self.noise_floor += (rms - self.noise_floor) * 0.2
                else:
                    self.noise_floor += (rms - self.noise_floor) * 0.005
                self.noise_floor = min(max(self.noise_floor, 0.0002),
                                       0.05)
            new_gain = self.gain
            # Even in a "pause", a clipping peak (door slam into a
            # boosted quiet mic) gets pulled down at once.
            if peak * self.gain > 0.98 and peak > 0:
                new_gain = min(self.gain, max(self.MIN_GAIN,
                                              0.90 / peak))
        new_gain = min(self.MAX_GAIN,
                       max(self.MIN_GAIN,
                           _finite_float(new_gain, 1.0)))
        if new_gain == self.gain or len(x) == 0:
            self.gain = new_gain
            return sanitize(x * self.gain).astype(np.float32)
        if new_gain < self.gain * 0.7:
            # Fast turn-down: reach the new gain within ~1ms so
            # the loud peak itself does not clip, without a
            # sample-to-sample click.
            t = np.arange(len(x), dtype=np.float32)
            ramp = (self.gain + (new_gain - self.gain)
                    * (1.0 - np.exp(-t / 12.0))).astype(np.float32)
        else:
            ramp = np.linspace(self.gain, new_gain, len(x),
                               dtype=np.float32)
        self.gain = new_gain
        return sanitize(x * ramp).astype(np.float32)


class DeEsser:
    """Gentle high-frequency harshness control (de-essing).

    RNNoise on narrowband/Bluetooth mics can leave a harsh, spitty
    edge on sibilants ("s", "sh") - part of the "robotic" sound.
    Split the signal at ~5kHz with a one-pole crossover; only
    when the high band dominates the frame (a sibilant or a harsh
    artefact, never normal voiced speech, whose energy sits far
    lower) is the high band turned down, by at most ~6dB, with
    smoothed, ramped gain so it never pumps or clicks. Voiced
    frames pass bit-identical apart from the crossover sum, which
    reconstructs the input exactly (lp + hf == x)."""

    FC = 5000.0
    RATIO_ON = 0.28      # hf/total RMS above this = sibilant/harsh
    MIN_HF_GAIN = 0.50   # at most -6dB on the high band

    def __init__(self, sample_rate=SR):
        self.alpha = 1.0 - math.exp(
            -2.0 * math.pi * self.FC / float(sample_rate))
        self.reset()

    def reset(self):
        self._lp = 0.0
        self.hf_gain = 1.0

    def process(self, x, amount=1.0):
        x = sanitize(x)
        if len(x) == 0:
            return x
        if not math.isfinite(self._lp) \
                or not math.isfinite(self.hf_gain):
            self.reset()
        amount = min(1.0, max(0.0, _finite_float(amount, 1.0)))
        a = self.alpha
        lp = np.empty(len(x), dtype=np.float64)
        state = self._lp
        xf = x.astype(np.float64)
        for i in range(len(x)):
            state += a * (xf[i] - state)
            lp[i] = state
        self._lp = float(state)
        hf = xf - lp
        total_rms = float(np.sqrt(np.mean(xf ** 2)))
        hf_rms = float(np.sqrt(np.mean(hf ** 2)))
        ratio = hf_rms / total_rms if total_rms > 1e-9 else 0.0
        if ratio <= self.RATIO_ON or total_rms < 0.01:
            target = 1.0
        else:
            target = max(self.MIN_HF_GAIN, self.RATIO_ON / ratio)
        target = 1.0 - (1.0 - target) * amount
        # Fast attack (catch the sibilant), slow release (no pumping).
        coef = 0.35 if target < self.hf_gain else 0.08
        new_gain = self.hf_gain + (target - self.hf_gain) * coef
        if new_gain == self.hf_gain == 1.0:
            return x.copy()  # voiced frame: untouched
        ramp = np.linspace(self.hf_gain, new_gain, len(x))
        self.hf_gain = float(new_gain)
        return sanitize(lp + hf * ramp).astype(np.float32)


def soft_limit(x, knee=0.85):
    """Identity below the knee, tanh soft-clip above it (max 1.0)."""
    x = sanitize(x)
    ax = np.abs(x)
    over = ax > knee
    if not np.any(over):
        return x.copy()
    y = x.copy()
    y[over] = np.sign(x[over]) * (
        knee + (1.0 - knee) * np.tanh((ax[over] - knee) / (1.0 - knee)))
    return sanitize(y).astype(np.float32)


# ---------------------------------------------------------------- processor
class FrameProcessor:
    """Buffers arbitrary chunks into 480-sample RNNoise frames at 48kHz.

    Chain per frame: 75Hz high-pass -> voice gain (AGC) -> RNNoise
    -> VAD-adaptive dry mix -> adaptive pause gate -> de-esser ->
    soft limiter.

    Dry mix: even at strength 100 a little aligned dry voice is
    mixed back so RNNoise can never gate the voice to silence or
    strip it to a robot on narrowband Bluetooth audio. The dry
    weight adapts to RNNoise's VAD: in pauses (low VAD) it drops
    to a small fraction, so room noise between words stays quiet
    instead of leaking through the dry path; during confident
    speech it is full; and if RNNoise gates confident speech to
    near-silence (quiet voice it misjudges), the dry weight rises
    to override the gate. VAD is smoothed with a hangover so word
    tails are not chopped. The dry weight itself is smoothed and
    ramped across each frame - frame-to-frame jumps in the mix
    amplitude-modulate the voice, another robotic artefact.

    Pause gate: RNNoise's wet output plus the dry leak still let
    audible room noise through between words. A soft gate learns
    the room noise floor during pauses and, when VAD says nobody
    is speaking and the level sits at that floor, eases the whole
    output down (more at higher strength, never a hard mute).
    It opens fast on voice (VAD or a level clearly above the
    floor with some VAD agreement) and closes slowly after the
    VAD hangover, so word tails and quiet consonants survive -
    the gate must never be what chops the voice.

    Bypass is a true bypass for the listener (untouched original
    voice out) but the denoiser/AGC/high-pass still run on the
    audio internally, so toggling bypass off resumes with warm
    state instead of a burst of stale-state artefacts.
    """

    DRY_BASE = 0.08        # dry weight at strength 1, speech present
    PAUSE_DRY_FACTOR = 0.15
    GATED_DRY_MAX = 0.50   # dry override when RNNoise gates speech

    def __init__(self, denoiser=None, strength=1.0, bypass=False):
        self.denoiser = denoiser
        self._strength = 1.0
        self.strength = strength
        self.bypass = bool(bypass)
        self._pending = np.zeros(0, dtype=np.float32)
        self.voice_gain = VoiceGain()
        self.high_pass = HighPass(SR)
        # RNNoise output is delayed exactly TWO frames (20ms: the
        # analysis window is [prev, curr] and synthesis uses the
        # previous analysis - delayed_X in denoise.c; verified by
        # cross-correlation). The dry signal mixed back for
        # naturalness MUST be delayed by the same amount, otherwise
        # wet+dry comb-filter each other into a metallic/robotic
        # voice. This was the main "robot" bug.
        self._dry_tail = np.zeros(2 * FRAME, dtype=np.float32)
        self.vad = 0.0
        self._vad_smooth = 0.0
        self._dry_w_smooth = None   # smoothed dry weight (None=unset)
        self._gate_gain = 1.0       # smoothed pause-gate gain
        self._gate_hangover = 0     # frames gate stays open post-voice
        self._noise_floor = 0.002   # learned room floor (dry RMS)
        self.de_esser = DeEsser(SR)
        self.in_level = 0.0
        self.out_level = 0.0
        self.resets = 0  # auto-resets after non-finite audio/state

    @property
    def strength(self):
        return self._strength

    @strength.setter
    def strength(self, v):
        # NaN/Inf from a UI glitch must not silence or explode audio.
        self._strength = min(1.0, max(0.0,
                                      _finite_float(v, self._strength)))

    @property
    def gain(self):
        return self.voice_gain.gain

    @property
    def delay_frames(self):
        """Pipeline delay in frames (for offline alignment)."""
        if self.bypass or self.denoiser is None \
                or self.strength <= 0.001:
            return 0
        return 2

    @staticmethod
    def _rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) \
            if len(x) else 0.0

    def set_bypass(self, v):
        self.bypass = bool(v)

    def reset_state(self, reset_denoiser=True):
        """Reset AGC/high-pass/buffers/VAD (reconnect, demand
        open/close, device change). A gain or filter state learned
        on one mic must never be applied to another."""
        self.voice_gain.reset()
        self.high_pass.reset()
        self.de_esser.reset()
        self._pending = np.zeros(0, dtype=np.float32)
        self._dry_tail = np.zeros(2 * FRAME, dtype=np.float32)
        self.vad = 0.0
        self._vad_smooth = 0.0
        self._dry_w_smooth = None
        self._gate_gain = 1.0
        self._gate_hangover = 0
        self._noise_floor = 0.002
        self.in_level = 0.0
        self.out_level = 0.0
        if reset_denoiser and self.denoiser is not None:
            reset = getattr(self.denoiser, "reset", None)
            if callable(reset):
                try:
                    reset()
                except Exception:
                    pass

    def _dry_weight(self, wet, dry_aligned):
        # Gentler curve than the old linear 1-0.9*s: a little more
        # suppression through the mid range (where most users sit)
        # while keeping an 8% aligned dry floor at strength 100 so
        # the voice can never be stripped to a robot. At the 75
        # default the speech dry share is ~27% (was 32.5%).
        base = 1.0 - (1.0 - self.DRY_BASE) \
            * min(1.0, self.strength) ** 0.8
        # Pause: shrink the dry leak. Speech: full dry floor.
        factor = self.PAUSE_DRY_FACTOR + (1.0 - self.PAUSE_DRY_FACTOR) \
            * self._vad_smooth
        dry_w = base * factor
        # Quiet-speech gate override: confident voice but the wet
        # path is near-silent compared with the dry voice ->
        # RNNoise is gating real speech; let the dry voice through.
        if self._vad_smooth > 0.50:
            dry_rms = self._rms(dry_aligned)
            # 0.42, not 0.50: a wet path at exactly half the dry
            # level is working, not gating - only a clearly
            # gated wet path earns the dry override.
            if dry_rms > 0.004 and self._rms(wet) < 0.42 * dry_rms:
                dry_w = max(dry_w, min(self.GATED_DRY_MAX,
                                       base + 0.40 * self._vad_smooth))
        return min(1.0, max(0.0, dry_w))

    @staticmethod
    def _smoothstep(v):
        v = min(1.0, max(0.0, v))
        return v * v * (3.0 - 2.0 * v)

    def _gate_target(self, dry_aligned):
        """Pause-gate target gain for this frame (see class docs).

        Learns the room floor only in clear pauses; opens on VAD,
        or on a level well above the floor when VAD at least
        partly agrees (a loud noise burst alone must not open it,
        and quiet speech near the floor opens via VAD)."""
        dry_rms = self._rms(dry_aligned)
        if not math.isfinite(self._noise_floor) \
                or not math.isfinite(self._gate_gain):
            self._noise_floor = 0.002
            self._gate_gain = 1.0
        # Hangover: confident voice holds the gate fully open for
        # 180ms after VAD drops, so word tails/consonants are
        # never gated; after that the gate may close between
        # words instead of waiting on the slow VAD smoothing.
        if self.vad > 0.45:
            self._gate_hangover = 18
        elif self._gate_hangover > 0:
            self._gate_hangover -= 1
        if self.vad < 0.12 and self._gate_hangover == 0:
            # Clear pause: track the room. Falls fast, rises at a
            # moderate rate so a fan switching on is learned in
            # ~half a second instead of holding the gate open.
            coef = 0.2 if dry_rms < self._noise_floor else 0.02
            self._noise_floor += (dry_rms - self._noise_floor) * coef
            self._noise_floor = min(max(self._noise_floor, 0.0003),
                                    0.08)
        vad_open = self._smoothstep((self.vad - 0.08) / 0.25)
        if self._gate_hangover > 0:
            vad_open = 1.0
        level_open = 0.0
        if self.vad > 0.08 and dry_rms > 0:
            ratio = dry_rms / max(self._noise_floor, 1e-6)
            level_open = self._smoothstep(
                (math.log2(max(ratio, 1e-6)) - 1.0) / 2.0)
        open_amt = max(vad_open, level_open)
        # Never a hard mute: at strength 75 pauses ease to ~-10dB
        # extra, at 100 to -20dB, at 55 only ~-6dB (Natural).
        min_gain = 1.0 - 0.90 * min(1.0, self.strength)
        return min_gain + (1.0 - min_gain) * open_amt

    def _process_frames(self, ready):
        """ready: whole frames @48kHz. Returns processed audio.
        Always runs the full chain (also while bypassed, to keep
        state warm); the caller decides what to emit."""
        frames_out = []
        use_denoiser = self.denoiser is not None \
            and self.strength > 0.001
        feed_denoiser = self.denoiser is not None
        if feed_denoiser:
            try:
                self.denoiser.strength = 1.0  # pure wet; mix here
            except Exception:
                pass
        for i in range(0, len(ready), FRAME):
            frame = self.high_pass.process(ready[i:i + FRAME])
            # Voice gain first, per frame: RNNoise and call apps
            # both work best when speech arrives at a steady level,
            # whether the mic is a whisper-quiet headset or a loud
            # laptop mic next to the user's mouth. RNNoise's VAD
            # (previous frame) stops the gain adapting on room
            # noise in pauses, and overrides the floor gate for
            # quiet speech.
            boosted = self.voice_gain.process_frame(frame, vad=self.vad)
            dry_aligned = self._dry_tail[:FRAME].copy()
            self._dry_tail = np.concatenate(
                [self._dry_tail[FRAME:], boosted])
            if not feed_denoiser:
                # Strength 0 / no denoiser = original voice
                # (high-passed, level-normalized), NEVER silence.
                frames_out.append(boosted)
                continue
            try:
                wet = sanitize(self.denoiser.process(boosted))
                if len(wet) != FRAME:
                    wet = np.resize(wet, FRAME).astype(np.float32)
                vad = _finite_float(
                    getattr(self.denoiser, "last_vad", self.vad), 0.0)
            except Exception:
                # Denoiser died/glitched: auto-reset it and pass
                # the dry voice for this frame rather than silence.
                self.resets += 1
                reset = getattr(self.denoiser, "reset", None)
                if callable(reset):
                    try:
                        reset()
                    except Exception:
                        pass
                wet = dry_aligned.copy()
                vad = self.vad
            self.vad = min(1.0, max(0.0, vad))
            # VAD smoothing: fast attack, slow release (hangover)
            # so the dry mix does not pump between syllables.
            coef = 0.5 if self.vad > self._vad_smooth else 0.09
            self._vad_smooth += (self.vad - self._vad_smooth) * coef
            if not use_denoiser:
                frames_out.append(boosted)  # fed only to stay warm
                continue
            # Smooth + ramp the dry weight: rising fast protects
            # speech RNNoise is gating, falling slowly avoids
            # pumping between syllables. Ramping across the frame
            # (instead of a 10ms step) removes mix modulation.
            dry_target = self._dry_weight(wet, dry_aligned)
            if self._dry_w_smooth is None \
                    or not math.isfinite(self._dry_w_smooth):
                self._dry_w_smooth = dry_target
            coef = 0.4 if dry_target > self._dry_w_smooth else 0.18
            dry_new = self._dry_w_smooth \
                + (dry_target - self._dry_w_smooth) * coef
            dry_ramp = np.linspace(self._dry_w_smooth, dry_new,
                                   FRAME, dtype=np.float32)
            self._dry_w_smooth = float(dry_new)
            mixed = wet * (1.0 - dry_ramp) + dry_aligned * dry_ramp
            # Adaptive pause gate, likewise smoothed and ramped:
            # opens fast on voice, closes slowly after the VAD
            # hangover so tails are never chopped.
            gate_target = self._gate_target(dry_aligned)
            coef = 0.55 if gate_target > self._gate_gain else 0.12
            gate_new = self._gate_gain \
                + (gate_target - self._gate_gain) * coef
            gate_ramp = np.linspace(self._gate_gain, gate_new,
                                    FRAME, dtype=np.float32)
            self._gate_gain = float(gate_new)
            mixed = mixed * gate_ramp
            # De-ess harsh sibilance (full effect from strength
            # ~75 up, gentler below so Natural stays natural).
            mixed = self.de_esser.process(
                mixed, amount=min(1.0, self.strength * 1.33))
            frames_out.append(sanitize(mixed).astype(np.float32))
        return np.concatenate(frames_out) if frames_out \
            else np.zeros(0, dtype=np.float32)

    def process(self, x48):
        """x48: mono float32 @48kHz, any length. Returns processed audio
        (may be shorter; remainder is kept for the next call)."""
        x = sanitize(x48)
        if len(x):
            self.in_level = max(self._rms(x), self.in_level * 0.7)
            if not math.isfinite(self.in_level):
                self.in_level = 0.0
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
            # True bypass out; full chain still fed internally so
            # AGC/high-pass/RNNoise state stays warm and toggling
            # back is seamless. A denoiser fault must never break
            # bypass.
            try:
                self._process_frames(ready)
            except Exception:
                self.resets += 1
            out = ready.copy()
        else:
            out = self._process_frames(ready)
            # Peak limiter with a knee: identity below 0.85, soft
            # above. (The old always-on tanh() distorted every
            # sample - up to 10% at normal voice peaks - adding
            # harsh harmonics.)
            out = soft_limit(out)
        out = np.clip(sanitize(out), -1.0, 1.0).astype(np.float32)
        if len(out):
            self.out_level = max(self._rms(out), self.out_level * 0.7)
            if not math.isfinite(self.out_level):
                self.out_level = 0.0
        return out


def process_recording(samples, sample_rate, strength=1.0, denoiser=None):
    """Noise-test helper: process a whole recording offline.

    Returns (before, after) mono float32 @48kHz, same length, so the
    app can play the raw mic recording and the cleaned version back
    to back. Uses the exact live pipeline (high-pass + voice gain +
    RNNoise + dry mix + limiter), just not in real time.

    The cleaned version is delay-aligned with the original: the
    live pipeline delays audio by two RNNoise frames, so offline
    we flush two extra frames and shift back - before/after line
    up sample-for-sample instead of the cleaned voice lagging
    20ms behind in the comparison."""
    x = sanitize(samples)
    sr = int(_finite_float(sample_rate, SR)) or SR
    if sr != SR:
        x = Resampler(sr, SR).process(x)
    before = np.clip(sanitize(x), -1.0, 1.0).astype(np.float32)
    if len(before) == 0:
        return before, before.copy()
    proc = FrameProcessor(denoiser, strength=strength)
    delay = proc.delay_frames * FRAME
    # Pad so the last partial frame is processed too, plus the
    # pipeline delay so the tail is flushed, then shift/trim.
    total = len(before) + delay
    pad = (-total) % FRAME
    padded = np.concatenate(
        [before, np.zeros(delay + pad, dtype=np.float32)])
    # Feed in small chunks: FrameProcessor caps its pending buffer
    # (live stall protection), a whole recording at once would be
    # truncated to the last half second.
    after = np.concatenate([
        proc.process(padded[i:i + FRAME * 10])
        for i in range(0, len(padded), FRAME * 10)])
    after = after[delay:delay + len(before)]
    if len(after) < len(before):  # defensive: never return short
        after = np.concatenate(
            [after, np.zeros(len(before) - len(after), dtype=np.float32)])
    return before, sanitize(after).astype(np.float32)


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
    """Atomic save: write a temp file in the same folder, fsync,
    then os.replace() over the target. A crash/power cut mid-save
    can never leave a half-written settings file that loses the
    user's device choice; the old file stays intact until the new
    one is complete."""
    merged = _clean_settings(data if isinstance(data, dict) else {})
    candidates = [path] if path else [settings_path()]
    for cand in candidates:
        tmp = None
        try:
            folder = os.path.dirname(cand) or "."
            os.makedirs(folder, exist_ok=True)
            tmp = os.path.join(
                folder, ".%s.tmp-%d" % (os.path.basename(cand),
                                        os.getpid()))
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(merged, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, cand)
            tmp = None
            return True
        except Exception:
            if tmp:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
            continue
    return False


def match_device(devices, saved_name, prefer_substr=None):
    """devices: list of (index, name). Return position in list or None.

    Device indices change between reboots/replugs; names are the
    identity. Matching is strictest-first so we never silently
    land on the wrong device:
    1. exact name, then case-insensitive exact;
    2. otherwise the *closest* substring match - scored by how
       much of the longer name the shorter covers, longest name
       winning ties - and only when the overlap is substantial
       (or one name is a prefix of the other, which Windows does
       when it truncates long endpoint names). A weak overlap
       returns None rather than guessing a wrong mic.
    prefer_substr (e.g. "cable input") picks the closest name
    containing it, not merely the first."""
    devices = [(i, str(name)) for i, name in devices]
    if isinstance(saved_name, str) and saved_name:
        for pos, (_i, name) in enumerate(devices):
            if name == saved_name:
                return pos
        low = saved_name.lower()
        for pos, (_i, name) in enumerate(devices):
            if name.lower() == low:
                return pos
        best_pos, best_key = None, None
        for pos, (_i, name) in enumerate(devices):
            nlow = name.lower()
            if low in nlow:
                score = len(low) / max(len(nlow), 1)
            elif nlow in low:
                score = len(nlow) / max(len(low), 1)
            else:
                continue
            prefix = nlow.startswith(low) or low.startswith(nlow)
            if low in nlow and len(low) >= 4:
                pass  # saved token found verbatim in the device name
            elif score >= 0.35:
                pass
            elif prefix and min(len(low), len(nlow)) >= 8:
                pass  # Windows-truncated endpoint name
            else:
                continue  # too weak: guessing risks the wrong mic
            key = (score, len(name))
            if best_key is None or key > best_key:
                best_pos, best_key = pos, key
        if best_pos is not None:
            return best_pos
    if prefer_substr:
        pref = str(prefer_substr).lower()
        candidates = [(len(name), pos) for pos, (_i, name)
                      in enumerate(devices) if pref in name.lower()]
        if candidates:
            # Closest (shortest) containing name wins, e.g. plain
            # "CABLE Input" over "CABLE Input (VB-Audio ...)" only
            # when both are offered as separate endpoints... in
            # practice the longer WASAPI name is the real one and
            # the short one is a different host API; both point at
            # the same cable, so either is correct.
            return min(candidates)[1]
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
        # Latency escalation: 0 = low-latency attempt first;
        # raised by the watchdog after callback-error/xrun storms
        # so a reconnect opens with safer buffering instead of
        # repeating the exact configuration that just failed.
        self._latency_step = 0
        self._last_cb_errors = 0
        self._last_xruns = 0
        self._err_streak = 0
        self._last_trouble_reconnect = 0.0

    def _notify(self, msg, ok=True):
        # A broken GUI status callback must never kill the
        # watchdog thread (that would silently end auto-reconnect).
        try:
            self.on_status(msg, ok=ok)
        except Exception:
            pass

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

    # Attempt order matters on real Windows PCs. Stability first:
    # v1.9.x opened 50ms/10ms first and voice cut out repeatedly
    # on Bluetooth + older laptops (xrun storms, jitter underruns).
    # 1) 100ms latency, 20ms blocks: proven-stable headroom for
    #    Bluetooth HFP + VB-CABLE on old PCs.
    # 2) 150ms latency, 20ms blocks: safer still (watchdog
    #    escalates here after real callback trouble).
    # 3) driver defaults, 4) "low" latency, 5) mono fallback for
    #    drivers that reject stereo opens (some MME/WDM-KS).
    def _attempts(self, channels, sr):
        block20 = max(128, int(sr * 0.02))
        attempts = [(0.10, channels, block20),
                    (0.15, channels, block20),
                    (None, channels, 0),
                    ("low", channels, block20),
                    (None, 1, 0)]
        step = min(max(int(getattr(self, "_latency_step", 0)), 0),
                   len(attempts) - 1)
        return attempts[step:]

    def _prepare(self, sd, in_dev, out_dev):
        self.in_channels = self._device_channels(sd, in_dev, "in")
        self.out_channels = self._device_channels(sd, out_dev, "out")
        self.in_sr = self._device_sr(sd, in_dev, "in", self.in_channels)
        self.out_sr = self._device_sr(sd, out_dev, "out", self.out_channels)
        self._in_res = Resampler(self.in_sr, SR)
        self._out_res = Resampler(SR, self.out_sr)
        # Jitter buffer: ~150ms prime absorbs Bluetooth burst
        # delivery and headset/cable clock drift; it earns more
        # headroom automatically if delivery is bursty and keeps
        # it for the session (stability over lowest lag).
        self.ring = JitterBuffer(self.out_sr)

    def _select_channel(self, data):
        """Pick the voice channel from stereo input, with hysteresis
        and a crossfade on switch.

        Voice may live on one channel only (headsets): take the
        louder channel instead of averaging it down with a silent
        one - but stick to it. Picking per-block flipped channels
        mid-word whenever the levels crossed, chopping the voice;
        switching only after sustained votes, and crossfading the
        switch block, keeps it seamless."""
        if data.ndim == 1:
            return data
        if data.shape[1] == 1:
            return data[:, 0]
        rms = np.sqrt(np.mean(data.astype(np.float64) ** 2, axis=0))
        if not np.isfinite(rms).all():
            rms = np.where(np.isfinite(rms), rms, 0.0)
        cur = min(self._in_channel, data.shape[1] - 1)
        loudest = int(np.argmax(rms))
        if loudest != cur and rms[loudest] > 2.0 * max(rms[cur], 1e-6):
            self._chan_switch_votes += 1
            if self._chan_switch_votes >= 5:
                self._chan_switch_votes = 0
                self._in_channel = loudest
                # Crossfade old -> new channel over ~10ms so the
                # switch does not click or chop a syllable.
                x_new = data[:, loudest].astype(np.float32)
                x_old = data[:, cur].astype(np.float32)
                f = min(len(x_new), max(64, self.in_sr // 100))
                if f > 1:
                    w = np.linspace(0.0, 1.0, f, dtype=np.float32)
                    x_new[:f] = x_old[:f] * (1.0 - w) + x_new[:f] * w
                return x_new
        else:
            self._chan_switch_votes = 0
        self._in_channel = cur
        return data[:, cur]

    def _in_cb(self, indata, frames, time_info, status):
        # An exception inside a PortAudio callback can kill the
        # stream silently; never let one escape.
        self._last_cb = time.monotonic()
        if status:
            self.xruns += 1
        try:
            data = np.asarray(indata, dtype=np.float32)
            if data.size and not np.isfinite(data).all():
                data = np.where(np.isfinite(data), data,
                                np.float32(0.0)).astype(np.float32)
            x = self._select_channel(data)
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
            mono = sanitize(self.ring.read(frames))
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
            self._latency_step = 0
            self.callback_errors = 0
            self.xruns = 0
            self._last_cb_errors = 0
            self._last_xruns = 0
            self._err_streak = 0
            self._last_trouble_reconnect = 0.0
            self._in_channel = 0
            self._chan_switch_votes = 0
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
            self.processor.strength = _finite_float(
                v, self.processor.strength)

    def set_bypass(self, v):
        if self.processor:
            self.processor.set_bypass(bool(v))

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
    def _resolve(sd, name, kind, fallback=None):
        """Current index for a named device, or None.

        NEVER falls back to a stale index when a name is known:
        after a Bluetooth drop/replug the old index can point at
        a completely different device (the wrong mic - a privacy
        problem - or speakers instead of the cable). Returning
        None makes the watchdog wait/retry until the named device
        reappears. The fallback index is used only when no name
        was ever recorded for the device."""
        if not name:
            return fallback
        try:
            devs = []
            for i, d in enumerate(sd.query_devices()):
                ch = d['max_input_channels'] if kind == 'in' \
                    else d['max_output_channels']
                if ch > 0:
                    devs.append((i, d['name']))
            pos = match_device(devs, name)
            return devs[pos][0] if pos is not None else None
        except Exception:
            return None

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
                if in_dev is None:
                    # Named mic not present right now; never open
                    # whatever now sits at the stale index. The
                    # watchdog retries with backoff.
                    raise RuntimeError(
                        "input device not present: %r" % self._in_name)
                self._in_dev = in_dev
                if self.ring is not None:
                    self.ring.clear()
                if self.processor is not None:
                    # Fresh AGC/filter/RNNoise state for the new
                    # capture session.
                    self.processor.reset_state()
                self._in_channel = 0
                self._chan_switch_votes = 0
                self._open_input(sd, in_dev)
                self.capture_active = True
            elif not want and self.capture_active:
                self._close_input()
                self.capture_active = False
                if self.ring is not None:
                    self.ring.clear()
                if self.processor is not None:
                    self.processor.reset_state()
        return True

    def _watch(self, sd, gen):
        """Poll on-demand mic state; if callbacks stop (Bluetooth
        drop, device unplugged), reopen the streams with backoff
        until the user presses Stop.

        Also acts on callback trouble while streams still look
        "alive": repeated callback exceptions or an xrun storm
        mean the current configuration is failing (driver glitch,
        too-low latency for this PC), so reconnect - escalating
        to safer stream latency - instead of limping forever."""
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
            # Callback-error / xrun accounting since last check.
            err_delta = self.callback_errors - self._last_cb_errors
            xrun_delta = self.xruns - self._last_xruns
            self._last_cb_errors = self.callback_errors
            self._last_xruns = self.xruns
            if err_delta > 0:
                self._err_streak += 1
            else:
                self._err_streak = 0
            # Xruns alone NEVER trigger a reconnect: Bluetooth
            # drivers flag overflow/underflow status constantly
            # while audio still flows, and reconnecting (streams
            # closed, buffer re-primed) chops the voice far worse
            # than the xruns did - that loop was a main cause of
            # "voice cuts out again and again". Only real callback
            # exceptions count as trouble, and even then at most
            # one trouble-reconnect per cooldown window.
            if xrun_delta >= 50:
                # Remember for the next natural reconnect only
                # (one step, not compounding every poll - a demand
                # reopen must not land on the riskiest attempt).
                self._latency_step = max(self._latency_step, 1)
            trouble = (err_delta >= 10 or self._err_streak >= 8)
            if alive and not trouble:
                backoff = 1.0
                continue
            if alive and trouble and \
                    now - self._last_trouble_reconnect < 20.0:
                continue  # limping beats a reconnect loop
            if trouble:
                # Same configuration would likely fail again:
                # next open uses safer buffering.
                self._latency_step = min(self._latency_step + 1, 3)
                self._err_streak = 0
                self._last_trouble_reconnect = now
            self._notify(
                "Mic disconnect hoyeche - abar connect korar chesta korchi... "
                "/ Mic disconnected, reconnecting...", ok=False)
            failed = False
            with self._lock:
                if not self._want_run or gen != self._generation:
                    return
                self._close_streams()
                try:
                    # Device indices may change after a Bluetooth
                    # drop; re-resolve by saved name. A named
                    # device that is absent returns None - wait
                    # for it, never open the stale index (which
                    # may now be a different mic/speakers).
                    in_dev = self._resolve(sd, self._in_name, 'in',
                                           self._in_dev)
                    out_dev = self._resolve(sd, self._out_name,
                                            'out', self._out_dev)
                    if in_dev is None or out_dev is None:
                        raise RuntimeError(
                            "named device not present (in=%r out=%r)"
                            % (self._in_name, self._out_name))
                    self._in_dev, self._out_dev = in_dev, out_dev
                    if self.processor is not None:
                        # Fresh AGC/filter/RNNoise state: the
                        # reconnected device may be a different
                        # mic at a different level.
                        self.processor.reset_state()
                    self._in_channel = 0
                    self._chan_switch_votes = 0
                    self._open_streams(
                        sd, in_dev, out_dev,
                        open_input=self.capture_active)
                    self.reconnects += 1
                    self._last_cb_errors = self.callback_errors
                    self._last_xruns = self.xruns
                    self._notify(
                        "Abar connect hoyeche. / Reconnected.",
                        ok=True)
                    backoff = 1.0
                except Exception:
                    failed = True
            if failed:
                # Sleep OUTSIDE the lock, otherwise Stop freezes the GUI
                # for up to 10 seconds.
                time.sleep(backoff)
                backoff = min(backoff * 2, 10.0)
