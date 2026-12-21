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

    @property
    def size(self):
        with self._lock:
            return self._size

    def clear(self):
        with self._lock:
            self._read = self._write = self._size = 0


# ---------------------------------------------------------------- processor
class FrameProcessor:
    """Buffers arbitrary chunks into 480-sample RNNoise frames at 48kHz."""

    def __init__(self, denoiser=None, strength=1.0, bypass=False):
        self.denoiser = denoiser
        self.strength = float(strength)
        self.bypass = bool(bypass)
        self._pending = np.zeros(0, dtype=np.float32)
        self.vad = 0.0
        self.in_level = 0.0
        self.out_level = 0.0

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
        n_frames = len(self._pending) // FRAME
        if n_frames == 0:
            return np.zeros(0, dtype=np.float32)
        ready = self._pending[:n_frames * FRAME]
        self._pending = self._pending[n_frames * FRAME:]
        if self.bypass or self.denoiser is None or self.strength <= 0.001:
            out = ready.copy()
            if self.denoiser is not None and not self.bypass:
                pass  # strength 0: still skip CPU work
        else:
            self.denoiser.strength = self.strength
            out = self.denoiser.process(ready)
            self.vad = getattr(self.denoiser, "last_vad", self.vad)
        out = np.clip(out, -1.0, 1.0).astype(np.float32)
        if len(out):
            self.out_level = max(self._rms(out), self.out_level * 0.7)
        return out


# ---------------------------------------------------------------- settings
def settings_path():
    # PyInstaller onefile: __file__ is a temp dir that vanishes on exit,
    # so keep settings next to the .exe instead.
    if getattr(sys, "frozen", False):
        here = os.path.dirname(os.path.abspath(sys.executable))
    else:
        here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, SETTINGS_FILE)


def _appdata_settings_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME, SETTINGS_FILE)


DEFAULT_SETTINGS = {
    "input_device_name": "",
    "output_device_name": "CABLE Input",
    "strength": 100,
    "bypass": False,
    "autostart": False,
    "windows_startup": False,
    "minimize_to_tray": True,
    "language": "bn",
}


def _clean_settings(saved):
    """Coerce saved values to safe types; a hand-edited/corrupt settings
    file must never crash startup."""
    data = dict(DEFAULT_SETTINGS)
    if not isinstance(saved, dict):
        return data
    for key in ("input_device_name", "output_device_name"):
        if isinstance(saved.get(key), str):
            data[key] = saved[key]
    try:
        data["strength"] = max(0, min(100, int(float(saved["strength"]))))
    except Exception:
        pass
    if saved.get("language") in ("bn", "en"):
        data["language"] = saved["language"]
    for key in ("bypass", "autostart", "windows_startup",
                "minimize_to_tray"):
        if isinstance(saved.get(key), bool):
            data[key] = saved[key]
    return data


def load_settings(path=None):
    candidates = [path] if path else [settings_path(),
                                       _appdata_settings_path()]
    for cand in candidates:
        try:
            with open(cand, "r", encoding="utf-8") as f:
                return _clean_settings(json.load(f))
        except Exception:
            continue
    return dict(DEFAULT_SETTINGS)


def save_settings(data, path=None):
    merged = _clean_settings(data if isinstance(data, dict) else {})
    candidates = [path] if path else [settings_path(),
                                       _appdata_settings_path()]
    for cand in candidates:
        try:
            os.makedirs(os.path.dirname(cand) or ".", exist_ok=True)
            with open(cand, "w", encoding="utf-8") as f:
                json.dump(merged, f, indent=2, ensure_ascii=False)
            return True
        except Exception:
            continue  # e.g. app folder read-only -> try %APPDATA%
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
        self._watchdog = None
        self._lock = threading.Lock()
        self.reconnects = 0
        self._generation = 0  # invalidates stale watchdog threads
        self.callback_errors = 0

    # -- device helpers -------------------------------------------------
    @staticmethod
    def _device_sr(sd, index, kind):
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
        for sr in dict.fromkeys([default, SR, 44100, 32000, 16000,
                                 22050, 8000]):
            try:
                check(device=index, samplerate=sr, channels=1,
                      dtype="float32")
                return sr
            except Exception:
                continue
        return default  # let stream open raise the real error

    def _open_streams(self, sd, in_dev, out_dev):
        self.in_sr = self._device_sr(sd, in_dev, "in")
        self.out_sr = self._device_sr(sd, out_dev, "out")
        in_res = Resampler(self.in_sr, SR)
        out_res = Resampler(SR, self.out_sr)
        # ~0.5s of output audio; small enough for low delay, big enough
        # to absorb Bluetooth jitter.
        self.ring = RingBuffer(max(self.out_sr // 2, 4096))
        proc = self.processor
        ring = self.ring

        def in_cb(indata, frames, time_info, status):
            # An exception inside a PortAudio callback can kill the
            # stream silently; never let one escape.
            self._last_cb = time.monotonic()
            try:
                x = np.asarray(indata[:, 0], dtype=np.float32)
                y48 = proc.process(in_res.process(x))
                if len(y48):
                    ring.write(out_res.process(y48))
            except Exception:
                self.callback_errors += 1

        def out_cb(outdata, frames, time_info, status):
            try:
                outdata[:, 0] = ring.read(frames)
            except Exception:
                self.callback_errors += 1
                try:
                    outdata[:] = 0
                except Exception:
                    pass

        # ~20ms blocks at native rate. Some drivers (Bluetooth, VB-CABLE
        # on some PCs) reject low-latency/fixed-blocksize opens, so fall
        # back to driver defaults instead of failing Start.
        attempts = [
            {"latency": "low",
             "in_block": max(128, int(self.in_sr * 0.02)),
             "out_block": max(128, int(self.out_sr * 0.02))},
            {"latency": None, "in_block": 0, "out_block": 0},
        ]
        last_err = None
        for att in attempts:
            try:
                kw = {} if att["latency"] is None else {"latency": att["latency"]}
                self.in_stream = sd.InputStream(
                    samplerate=self.in_sr, blocksize=att["in_block"],
                    dtype="float32", channels=1, device=in_dev,
                    callback=in_cb, **kw)
                self.out_stream = sd.OutputStream(
                    samplerate=self.out_sr, blocksize=att["out_block"],
                    dtype="float32", channels=1, device=out_dev,
                    callback=out_cb, **kw)
                self.out_stream.start()
                self.in_stream.start()
                break
            except Exception as e:
                last_err = e
                self._close_streams()
        else:
            raise last_err
        self._last_cb = time.monotonic()

    def _close_streams(self):
        for s in (self.in_stream, self.out_stream):
            if s is not None:
                try:
                    s.stop(); s.close()
                except Exception:
                    pass
        self.in_stream = None
        self.out_stream = None

    # -- public ---------------------------------------------------------
    def start(self, in_dev, out_dev, strength=1.0, bypass=False, in_name='', out_name=''):
        import sounddevice as sd  # imported here so tests don't need it
        with self._lock:
            self.stop_locked()
            self._generation += 1
            gen = self._generation
            denoiser = RNNoise(strength=strength)
            self.processor = FrameProcessor(denoiser, strength, bypass)
            self._in_dev, self._out_dev = in_dev, out_dev
            self._in_name, self._out_name = in_name, out_name
            try:
                self._open_streams(sd, in_dev, out_dev)
            except Exception:
                self.stop_locked()  # close denoiser, clear state
                raise
            self.running = True
            self._want_run = True
            self._watchdog = threading.Thread(
                target=self._watch, args=(sd, gen), daemon=True)
            self._watchdog.start()

    def stop_locked(self):
        self._generation += 1
        self._want_run = False
        self.running = False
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
    def _watch(self, sd, gen):
        """If callbacks stop (Bluetooth drop, device unplugged), reopen
        the streams with backoff until the user presses Stop."""
        backoff = 1.0
        while self._want_run and gen == self._generation:
            time.sleep(0.5)
            if not self._want_run or gen != self._generation:
                return
            try:
                alive = (self.in_stream is not None and self.in_stream.active
                         and time.monotonic() - self._last_cb < 2.5)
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
                    self._open_streams(sd, in_dev, out_dev)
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
