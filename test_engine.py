"""MuteNoise engine tests — run: python -m pytest test_engine.py -q
(or plain: python test_engine.py)"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import (FrameProcessor, Resampler, RingBuffer, load_settings,
                    match_device, save_settings)
from rnnoise import FRAME, SR


class FakeDenoiser:
    """Halves amplitude, reports VAD — stands in for RNNoise in unit tests."""
    def __init__(self):
        self.strength = 1.0
        self.last_vad = 0.9

    def process(self, x):
        return (x * 0.5).astype(np.float32)


def test_resampler_16k_to_48k():
    r = Resampler(16000, 48000)
    x = np.sin(2 * np.pi * 440 * np.arange(16000) / 16000).astype(np.float32)
    out = np.concatenate([r.process(x[i:i + 320]) for i in range(0, len(x), 320)])
    assert abs(len(out) - 48000) < 200, len(out)
    assert np.max(np.abs(out)) > 0.8  # signal preserved


def test_resampler_44100_to_48k_and_back():
    x = np.random.default_rng(1).standard_normal(44100).astype(np.float32) * 0.1
    up = Resampler(44100, 48000).process(x)
    assert abs(len(up) - 48000) < 100
    down = Resampler(48000, 16000).process(up)
    assert abs(len(down) - 16000) < 100


def test_resampler_same_rate_passthrough():
    x = np.arange(100, dtype=np.float32)
    assert np.array_equal(Resampler(48000, 48000).process(x), x)


def test_frame_processor_buffers_partial_chunks():
    p = FrameProcessor(FakeDenoiser(), strength=1.0)
    assert len(p.process(np.ones(100, dtype=np.float32))) == 0
    out = p.process(np.ones(FRAME, dtype=np.float32))
    assert len(out) == FRAME
    assert np.allclose(out, 0.5)  # fake denoiser halved it
    assert p.vad == 0.9


def test_bypass_and_zero_strength():
    x = np.ones(FRAME * 2, dtype=np.float32) * 0.25
    assert np.allclose(FrameProcessor(FakeDenoiser(), bypass=True).process(x), x)
    assert np.allclose(FrameProcessor(FakeDenoiser(), strength=0).process(x), x)


def test_ring_buffer_wrap_underrun_overflow():
    rb = RingBuffer(10)
    rb.write(np.arange(8, dtype=np.float32))
    assert np.array_equal(rb.read(6), np.arange(6, dtype=np.float32))
    rb.write(np.arange(9, dtype=np.float32))  # wraps, drops oldest 1
    assert rb.size == 10
    out = rb.read(12)
    assert len(out) == 12 and out[-1] == 0  # underrun padded with silence
    assert rb.underruns == 1 and rb.dropped >= 1


def test_settings_roundtrip(tmp_path=None):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        ".test-settings.json")
    try:
        save_settings({"input_device_name": "Airbuds Hands-Free",
                       "strength": 80, "bypass": True}, path=path)
        got = load_settings(path=path)
        assert got["input_device_name"] == "Airbuds Hands-Free"
        assert got["strength"] == 80 and got["bypass"] is True
        assert got["output_device_name"] == "CABLE Input"  # default kept
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_match_device_by_name_not_index():
    devs = [(3, "Microphone (Realtek)"), (7, "Headset (Airbuds Hands-Free)")]
    assert match_device(devs, "Headset (Airbuds Hands-Free)") == 1
    assert match_device(devs, "Airbuds") == 1
    assert match_device(devs, "", prefer_substr="hands-free") == 1
    assert match_device(devs, "Nai") is None


def test_real_rnnoise_if_available():
    try:
        from rnnoise import RNNoise
        den = RNNoise(strength=1.0)
    except Exception:
        return  # dll/so not present on this machine; demo test covers it
    rng = np.random.default_rng(0)
    noise = (rng.standard_normal(SR) * 0.2).astype(np.float32)
    out = den.process(noise)
    assert len(out) == SR
    # steady noise should get much quieter in the second half
    assert np.sqrt(np.mean(out[SR // 2:] ** 2)) < np.sqrt(np.mean(noise[SR // 2:] ** 2)) * 0.5
    den.close()


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All tests passed.")
