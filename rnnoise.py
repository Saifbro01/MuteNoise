"""RNNoise wrapper (ctypes) — Windows/Linux, CPU-only, 48kHz, 480-sample frames (10ms).

Thread-safety: process/close/reset are serialised by a lock, so a
watchdog reconnect closing the denoiser can never free the C state
while an audio callback is inside rnnoise_process_frame (use-after
-free crash). The loaded DLL handle (and the add_dll_directory
handle) are kept for the life of the process and shared between
instances: dropping them could unload the DLL / remove its folder
from the search path under a live state.
"""
import ctypes, math, os, sys, threading
import numpy as np

FRAME = 480
SR = 48000

def _find_lib():
    here = os.path.dirname(os.path.abspath(__file__))
    # PyInstaller onefile exe: bundled files live in sys._MEIPASS
    bundle = getattr(sys, "_MEIPASS", None)
    # Platform-correct library first: on Linux the bundled Windows
    # rnnoise.dll must not shadow lib/librnnoise.so (and vice versa).
    if sys.platform.startswith("win"):
        names = ["rnnoise.dll"]
    elif sys.platform == "darwin":
        names = ["librnnoise.dylib", "librnnoise.so"]
    else:
        names = ["librnnoise.so"]
    dirs = [here, os.path.join(here, "lib"), os.path.join(os.path.dirname(here), "lib")]
    if bundle:
        dirs = [bundle, os.path.join(bundle, "lib")] + dirs
    if getattr(sys, "frozen", False):
        dirs.insert(0, os.path.dirname(os.path.abspath(sys.executable)))
    for d in dirs:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
    return None

class RNNoise:
    _lib_cache = {}          # abspath -> CDLL, kept forever
    _dll_dir_handles = []    # add_dll_directory handles, kept forever
    _lib_lock = threading.Lock()

    def __init__(self, lib_path=None, strength=1.0):
        """strength 0..1: 0 = no suppression (dry), 1 = full RNNoise."""
        path = lib_path or _find_lib()
        if not path:
            raise FileNotFoundError(
                "rnnoise.dll paoa jay nai. setup.bat chalao, ba rnnoise.dll "
                "app folder-e rakho (README dekho). / rnnoise.dll not found — "
                "run setup.bat or put rnnoise.dll next to the app.")
        self.state = None
        self._lock = threading.Lock()
        self.resets = 0
        try:
            self.lib = self._load_lib(path)
        except OSError as e:
            if sys.platform.startswith("win"):
                hint = ("Python 64-bit kina check koro - dll ta 64-bit, "
                        "32-bit Python-e cholbe na. python.org theke "
                        "64-bit Python install kore setup.bat abar chalao. "
                        "/ It is 64-bit, so Python must be 64-bit too.")
            else:
                hint = "Library file ta ei OS-er jonno kina check koro."
            raise OSError(
                "rnnoise library load hoilo na (%s). %s" % (e, hint)) from e
        self.strength = self._clean_strength(strength)
        self.last_vad = 0.0
        self._in = np.zeros(FRAME, dtype=np.float32)
        self._dry_queue = np.zeros(2 * FRAME, dtype=np.float32)
        self._out = np.zeros(FRAME, dtype=np.float32)
        self.state = self._create_state()

    @staticmethod
    def _clean_strength(v):
        try:
            f = float(v)
        except Exception:
            return 1.0
        if not math.isfinite(f):
            return 1.0
        return min(1.0, max(0.0, f))

    @classmethod
    def _load_lib(cls, path):
        apath = os.path.abspath(path)
        with cls._lib_lock:
            lib = cls._lib_cache.get(apath)
            if lib is not None:
                return lib
            if os.name == "nt" and hasattr(os, "add_dll_directory"):
                try:
                    # Keep the handle: closing it removes the
                    # folder from the DLL search path.
                    cls._dll_dir_handles.append(
                        os.add_dll_directory(os.path.dirname(apath)))
                except Exception:
                    pass
            lib = ctypes.CDLL(apath)
            lib.rnnoise_create.restype = ctypes.c_void_p
            lib.rnnoise_create.argtypes = [ctypes.c_void_p]
            lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
            lib.rnnoise_process_frame.restype = ctypes.c_float
            lib.rnnoise_process_frame.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
            cls._lib_cache[apath] = lib
            return lib

    def _create_state(self):
        state = self.lib.rnnoise_create(None)
        if not state:
            raise RuntimeError("rnnoise_create failed")
        return state

    @property
    def strength(self):
        return self._strength

    @strength.setter
    def strength(self, v):
        self._strength = self._clean_strength(v)

    def process_frame(self, frame_float):
        """frame_float: np array 480 float32 in [-1,1]. Returns denoised float32 + VAD prob."""
        x = np.asarray(frame_float, dtype=np.float32).reshape(-1)
        if x.size != FRAME:
            raise ValueError(f"frame must be {FRAME} samples, got {x.size}")
        if not np.isfinite(x).all():
            # NaN/Inf into RNNoise poisons its recurrent state for
            # good; silence those samples instead.
            x = np.where(np.isfinite(x), x,
                         np.float32(0.0)).astype(np.float32)
        with self._lock:
            if not self.state:
                raise RuntimeError("RNNoise is closed")
            # RNNoise expects float samples in int16 range
            np.multiply(x, 32768.0, out=self._in)
            vad = self.lib.rnnoise_process_frame(
                self.state, self._out.ctypes.data,
                self._in.ctypes.data)
            wet = self._out / 32768.0
            if not (math.isfinite(float(vad))
                    and np.isfinite(wet).all()):
                # State poisoned despite sanitising: auto-reset
                # and pass the dry frame rather than NaN/silence
                # forever.
                self._reset_locked()
                self.last_vad = 0.0
                dry = self._dry_queue[:FRAME].copy()
                self._dry_queue = np.concatenate(
                    [self._dry_queue[FRAME:], x])
                return dry.copy(), 0.0
            vad = min(1.0, max(0.0, float(vad)))
            self.last_vad = vad
            # RNNoise output is delayed TWO frames (20ms), so dry
            # mixed back must be delayed two frames too - mixing the
            # current frame comb-filters the voice into a robot.
            dry = self._dry_queue[:FRAME].copy()
            self._dry_queue = np.concatenate(
                [self._dry_queue[FRAME:], x])
            if self.strength >= 0.999:
                return wet.copy(), vad
            if self.strength <= 0.001:
                return dry.copy(), vad
            return (dry * (1 - self.strength)
                    + wet * self.strength).astype(np.float32), vad

    def process(self, audio_float):
        """Whole signal (mono float32 [-1,1] @48kHz) -> denoised. Pads to frame multiple."""
        x = np.asarray(audio_float, dtype=np.float32).reshape(-1)
        if x.size and not np.isfinite(x).all():
            x = np.where(np.isfinite(x), x,
                         np.float32(0.0)).astype(np.float32)
        pad = (-len(x)) % FRAME
        if pad:
            x = np.concatenate([x, np.zeros(pad, dtype=np.float32)])
        out = np.empty_like(x)
        for i in range(0, len(x), FRAME):
            out[i:i+FRAME], _ = self.process_frame(x[i:i+FRAME])
        return out[:len(audio_float)] if pad else out

    def _reset_locked(self):
        state, self.state = self.state, None
        if state:
            try:
                self.lib.rnnoise_destroy(state)
            except Exception:
                pass
        self._dry_queue[:] = 0
        self.last_vad = 0.0
        self.resets += 1
        self.state = self._create_state()

    def reset(self):
        """Destroy + recreate the C state (reconnect/device change,
        or recovery from poisoned state). Safe from any thread;
        also revives a closed instance."""
        with self._lock:
            self._reset_locked()

    def close(self):
        """Idempotent and thread-safe: waits for any in-flight
        process_frame, and later process calls fail cleanly
        instead of touching freed C state. The DLL itself stays
        loaded (cached) for the next instance."""
        lock = getattr(self, "_lock", None)
        if lock is None:
            return
        with lock:
            state, self.state = getattr(self, "state", None), None
            if state:
                try:
                    self.lib.rnnoise_destroy(state)
                except Exception:
                    pass

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
