"""RNNoise wrapper (ctypes) — Windows/Linux, CPU-only, 48kHz, 480-sample frames (10ms)."""
import ctypes, os, sys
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
    def __init__(self, lib_path=None, strength=1.0):
        """strength 0..1: 0 = no suppression (dry), 1 = full RNNoise."""
        path = lib_path or _find_lib()
        if not path:
            raise FileNotFoundError(
                "rnnoise.dll paoa jay nai. setup.bat chalao, ba rnnoise.dll "
                "app folder-e rakho (README dekho). / rnnoise.dll not found — "
                "run setup.bat or put rnnoise.dll next to the app.")
        self.state = None
        try:
            if os.name == "nt" and hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(os.path.dirname(os.path.abspath(path)))
                except Exception:
                    pass
            self.lib = ctypes.CDLL(os.path.abspath(path))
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
        self.lib.rnnoise_create.restype = ctypes.c_void_p
        self.lib.rnnoise_create.argtypes = [ctypes.c_void_p]
        self.lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
        self.lib.rnnoise_process_frame.restype = ctypes.c_float
        self.lib.rnnoise_process_frame.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        self.state = self.lib.rnnoise_create(None)
        if not self.state:
            raise RuntimeError("rnnoise_create failed")
        self.strength = float(strength)
        self.last_vad = 0.0
        self._in = np.zeros(FRAME, dtype=np.float32)
        self._dry_queue = np.zeros(2 * FRAME, dtype=np.float32)
        self._out = np.zeros(FRAME, dtype=np.float32)

    def process_frame(self, frame_float):
        """frame_float: np array 480 float32 in [-1,1]. Returns denoised float32 + VAD prob."""
        x = np.asarray(frame_float, dtype=np.float32).reshape(-1)
        if x.size != FRAME:
            raise ValueError(f"frame must be {FRAME} samples, got {x.size}")
        # RNNoise expects float samples in int16 range
        np.multiply(x, 32768.0, out=self._in)
        vad = self.lib.rnnoise_process_frame(
            self.state, self._out.ctypes.data, self._in.ctypes.data)
        self.last_vad = float(vad)
        wet = self._out / 32768.0
        # RNNoise output is delayed TWO frames (20ms), so dry
        # mixed back must be delayed two frames too - mixing the
        # current frame comb-filters the voice into a robot.
        dry = self._dry_queue[:FRAME].copy()
        self._dry_queue = np.concatenate(
            [self._dry_queue[FRAME:], x])
        if self.strength >= 0.999:
            return wet.copy(), float(vad)
        if self.strength <= 0.001:
            return dry.copy(), float(vad)
        return (dry * (1 - self.strength) + wet * self.strength).astype(np.float32), float(vad)

    def process(self, audio_float):
        """Whole signal (mono float32 [-1,1] @48kHz) -> denoised. Pads to frame multiple."""
        x = np.asarray(audio_float, dtype=np.float32).reshape(-1)
        pad = (-len(x)) % FRAME
        if pad:
            x = np.concatenate([x, np.zeros(pad, dtype=np.float32)])
        out = np.empty_like(x)
        for i in range(0, len(x), FRAME):
            out[i:i+FRAME], _ = self.process_frame(x[i:i+FRAME])
        return out[:len(audio_float)] if pad else out

    def close(self):
        state = getattr(self, "state", None)
        if state:
            self.state = None
            try:
                self.lib.rnnoise_destroy(state)
            except Exception:
                pass

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
