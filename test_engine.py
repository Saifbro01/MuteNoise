"""MuteNoise engine tests — run: python -m pytest test_engine.py -q
(or plain: python test_engine.py)"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import (FrameProcessor, JitterBuffer, Resampler, RingBuffer,
                    load_settings,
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
    # Fake denoiser halved it; dry floor is the previous frame
    # (zeros here, aligned with RNNoise's one-frame delay), and
    # the limiter is identity at this level. Voice gain starts
    # turning this very loud (RMS 1.0) signal down.
    assert 0.35 < float(np.mean(out)) < 0.55
    assert p.vad == 0.9


def test_bypass_and_zero_strength():
    x = np.ones(FRAME * 2, dtype=np.float32) * 0.25
    assert np.allclose(FrameProcessor(FakeDenoiser(), bypass=True).process(x), x)
    # Strength 0 = original voice, never silence (voice gain only;
    # limiter must not distort normal levels).
    out0 = FrameProcessor(FakeDenoiser(), strength=0).process(x)
    assert float(np.max(out0)) <= 0.25 + 1e-6
    assert np.max(np.abs(out0)) > 0.2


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




# ---------------------------------------------------------- live simulation
class _FakeStream:
    def __init__(self, sd, kind, **kw):
        self.sd, self.kind, self.kw = sd, kind, kw
        self.callback = kw["callback"]
        self.active = False
        sd.streams.append(self)

    def start(self):
        if self.sd.fail_open:
            raise RuntimeError("Invalid device [PaErrorCode -9996]")
        if self.kw.get("latency") == "low" and self.sd.fail_low_latency:
            raise RuntimeError("low latency not supported")
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.active = False


class _FakeSD:
    """Minimal sounddevice stand-in: 16kHz Bluetooth mic, 48kHz cable."""

    def __init__(self):
        self.streams = []
        self.fail_open = False
        self.fail_low_latency = False
        self._devs = {
            1: {"name": "Headset (Airbuds Hands-Free)",
                "max_input_channels": 1, "max_output_channels": 0,
                "default_samplerate": 16000},
            2: {"name": "CABLE Input (VB-Audio Virtual Cable)",
                "max_input_channels": 0, "max_output_channels": 2,
                "default_samplerate": 48000},
        }

    def query_devices(self, index=None):
        return self._devs[index] if index is not None else list(
            self._devs.values())

    def check_input_settings(self, device, samplerate, channels, dtype):
        if samplerate != 16000:
            raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")

    def check_output_settings(self, device, samplerate, channels, dtype):
        if samplerate != 48000:
            raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")

    def InputStream(self, **kw):
        return _FakeStream(self, "in", **kw)

    def OutputStream(self, **kw):
        return _FakeStream(self, "out", **kw)


def _live_engine_with_fake_sd():
    import engine as engine_mod
    from engine import LiveEngine
    fake_sd = _FakeSD()
    sys.modules["sounddevice"] = fake_sd
    orig_rnnoise = engine_mod.RNNoise
    engine_mod.RNNoise = lambda strength=1.0: FakeDenoiser()
    return LiveEngine(), fake_sd, engine_mod, orig_rnnoise


def test_live_start_callbacks_and_stop():
    import time as _time
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        eng.start(1, 2, strength=1.0, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)")
        assert eng.in_sr == 16000 and eng.out_sr == 48000
        in_stream = [s for s in fake_sd.streams if s.kind == "in"][-1]
        out_stream = [s for s in fake_sd.streams if s.kind == "out"][-1]
        # Feed 1s of 16kHz mic audio in 20ms chunks through the callback
        x = (np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)
             * 0.5).astype(np.float32).reshape(-1, 1)
        for i in range(0, len(x), 320):
            in_stream.callback(x[i:i + 320], 320, None, None)
        out = np.zeros((4800, 1), dtype=np.float32)
        out_stream.callback(out, 4800, None, None)
        assert np.max(np.abs(out)) > 0.01  # clean audio reached output
        assert eng.in_level > 0 and eng.callback_errors == 0
        t0 = _time.monotonic()
        eng.stop()
        assert _time.monotonic() - t0 < 2.0
        assert not eng.running
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


def test_live_low_latency_fallback_and_reconnect():
    import time as _time
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        fake_sd.fail_low_latency = True  # driver rejects low-latency open
        eng.start(1, 2, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)")
        assert eng.running  # fell back to driver defaults
        # Simulate Bluetooth drop: stream inactive, callbacks stopped
        eng.in_stream.active = False
        eng._last_cb = _time.monotonic() - 10
        deadline = _time.monotonic() + 5
        while eng.reconnects < 1 and _time.monotonic() < deadline:
            _time.sleep(0.1)
        assert eng.reconnects >= 1, "watchdog did not reconnect"
        # Now make reopening fail; Stop must not freeze during backoff
        fake_sd.fail_open = True
        eng.in_stream.active = False
        eng._last_cb = _time.monotonic() - 10
        _time.sleep(1.5)  # watchdog enters fail/backoff path
        t0 = _time.monotonic()
        eng.stop()
        assert _time.monotonic() - t0 < 2.0, "Stop froze during backoff"
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


# ------------------------------------------------- robustness (all PCs)
def test_all_sample_rates_to_48k_and_back():
    for sr in (8000, 16000, 22050, 32000, 44100, 48000, 96000):
        x = (np.sin(2 * np.pi * 440 * np.arange(sr) / sr)
             * 0.5).astype(np.float32)
        r = Resampler(sr, 48000)
        chunk = max(1, sr // 50)  # 20ms callbacks
        up = np.concatenate([r.process(x[i:i + chunk])
                             for i in range(0, len(x), chunk)])
        assert abs(len(up) - 48000) < 480, (sr, len(up))
        assert np.sqrt(np.mean(up ** 2)) > 0.2, sr  # voice preserved
        back = Resampler(48000, sr).process(up)
        assert abs(len(back) - sr) < sr // 50 + 50, (sr, len(back))


def test_jitter_buffer_primes_stretches_and_repriming():
    jb = JitterBuffer(48000, target_ms=150)  # target 7200
    assert np.all(jb.read(960) == 0)  # priming: silence, not chopped
    jb.write(np.ones(7200, dtype=np.float32) * 0.5)
    assert np.allclose(jb.read(960), 0.5)
    # Drain to a short buffer: stretch instead of silence gap.
    jb.ring.drop(jb.size - 600)
    out = jb.read(960)
    assert np.allclose(out, 0.5) and jb.stretches == 1
    # Real underrun -> re-prime, then continuous again.
    jb.read(960)
    assert jb.underruns >= 1 and not jb.primed
    jb.write(np.ones(8000, dtype=np.float32) * 0.25)
    assert np.allclose(jb.read(960), 0.25)


def test_bursty_bluetooth_input_no_chopped_voice():
    """16k HFP delivers 100ms bursts; output asks every 20ms.
    Old plain ring: silence gaps. Jitter buffer: continuous voice."""
    jb = JitterBuffer(48000, target_ms=150)
    proc = FrameProcessor(None, strength=0)
    res = Resampler(16000, 48000)
    voice = (np.sin(2 * np.pi * 220 * np.arange(16000 * 3) / 16000)
             * 0.5).astype(np.float32)
    blocks = []
    fed = 0
    for tick in range(150):  # 3s of 20ms output ticks
        if tick % 5 == 0 and fed < len(voice):  # burst every 100ms
            burst = voice[fed:fed + 1600]
            fed += len(burst)
            jb.write(proc.process(res.process(burst)))
        blocks.append(jb.read(960))
    rms = [float(np.sqrt(np.mean(b ** 2))) for b in blocks]
    # After the ~150ms prime, almost no silent blocks while voice lasts.
    silent = sum(1 for v in rms[15:140] if v < 0.02)
    assert silent <= 3, (silent, rms[15:40])


def test_agc_boosts_quiet_mic_and_dry_floor_saves_voice():
    class ZeroDenoiser:
        strength = 1.0
        last_vad = 0.0
        def process(self, x):
            return np.zeros_like(x)
    quiet = (np.sin(2 * np.pi * 220 * np.arange(48000) / 48000)
             * 0.02).astype(np.float32)
    out = FrameProcessor(FakeDenoiser(), strength=1.0).process(quiet)
    # AGC boosted well past the fake denoiser's halving.
    assert np.sqrt(np.mean(out[-12000:] ** 2)) > 0.02
    # Even if RNNoise gated everything, aligned dry voice passes.
    out2 = FrameProcessor(ZeroDenoiser(), strength=1.0).process(
        np.ones(4800, dtype=np.float32) * 0.5)
    assert np.max(np.abs(out2)) > 0.04


def test_settings_strength_zero_migration():
    from engine import _clean_settings
    assert _clean_settings({"strength": 0})["strength"] == 75
    assert _clean_settings(
        {"strength": 0, "settings_version": 3})["strength"] == 0
    # Old robotic 100 default migrates once to natural 75...
    assert _clean_settings(
        {"strength": 100, "settings_version": 2})["strength"] == 75
    # ...but deliberately choosing 100 on the current version sticks.
    assert _clean_settings(
        {"strength": 100, "settings_version": 3})["strength"] == 100
    assert _clean_settings({})["strength"] == 75
    assert _clean_settings({})["theme"] == "light"
    assert _clean_settings({"theme": "dark"})["theme"] == "dark"
    assert _clean_settings({"theme": "purple"})["theme"] == "light"
    assert _clean_settings(
        {"output_device_name": "CABLE Input"})["output_device_name"] \
        == "CABLE Input"


def test_live_stereo_right_channel_voice_both_output_channels():
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        fake_sd._devs[1]["max_input_channels"] = 2
        fake_sd._devs[1]["default_samplerate"] = 48000
        fake_sd.check_input_settings = lambda **kw: None
        eng.start(1, 2, strength=0,
                  in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)")
        assert eng.in_channels == 2 and eng.out_channels == 2
        in_stream = [s for s in fake_sd.streams if s.kind == "in"][-1]
        out_stream = [s for s in fake_sd.streams if s.kind == "out"][-1]
        x = np.zeros((48000, 2), dtype=np.float32)
        x[:, 1] = np.sin(2 * np.pi * 440 * np.arange(48000) / 48000) * 0.5
        for i in range(0, len(x), 960):
            in_stream.callback(x[i:i + 960], 960, None, None)
        out = np.zeros((960, 2), dtype=np.float32)
        out_stream.callback(out, 960, None, None)
        assert np.max(np.abs(out[:, 0])) > 0.1  # left hears voice
        assert np.allclose(out[:, 0], out[:, 1])  # both channels
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All tests passed.")


def test_on_demand_mic_stays_off_until_app_uses_virtual_mic():
    import time as _time
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    demand = {"value": False}
    try:
        eng.start(1, 2, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)",
                  on_demand=True,
                  demand_probe=lambda: demand["value"])
        # Idle: output open (silence to cable), real mic NOT captured.
        assert eng.running and eng.mic_waiting
        assert eng.in_stream is None
        assert eng.out_stream is not None and eng.out_stream.active
        _time.sleep(1.0)
        assert eng.in_stream is None  # watchdog keeps it off
        # A call app starts using Mute Noise Microphone -> mic opens.
        demand["value"] = True
        deadline = _time.monotonic() + 3
        while eng.in_stream is None and _time.monotonic() < deadline:
            _time.sleep(0.05)
        assert eng.in_stream is not None and eng.capture_active
        assert not eng.mic_waiting
        # App stops using it -> after grace, mic closes again.
        demand["value"] = False
        deadline = _time.monotonic() + 6
        while eng.in_stream is not None and _time.monotonic() < deadline:
            _time.sleep(0.05)
        assert eng.in_stream is None and eng.mic_waiting
        assert eng.running  # still running, just waiting
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


def test_on_demand_unknown_detection_falls_back_always_on():
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        eng.start(1, 2, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)",
                  on_demand=True, demand_probe=lambda: None)
        assert eng.in_stream is not None and eng.capture_active
        assert not eng.mic_waiting
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


def test_settings_mic_on_demand_roundtrip():
    from engine import _clean_settings
    assert _clean_settings({})["mic_on_demand"] is True
    assert _clean_settings(
        {"mic_on_demand": False})["mic_on_demand"] is False
    assert _clean_settings(
        {"mic_on_demand": "yes"})["mic_on_demand"] is True


def test_voice_gain_normalizes_quiet_and_loud():
    from engine import VoiceGain
    t = np.arange(48000 * 3) / 48000
    for amp, lo, hi in ((0.02, 0.06, 0.20), (0.8, 0.05, 0.25)):
        vg = VoiceGain()
        x = (np.sin(2 * np.pi * 220 * t) * amp).astype(np.float32)
        out = np.concatenate([vg.process_frame(x[i:i + FRAME])
                              for i in range(0, len(x), FRAME)])
        rms = float(np.sqrt(np.mean(out[-48000:] ** 2)))
        assert lo < rms < hi, (amp, rms, vg.gain)


def test_voice_gain_holds_through_pause_no_pumping():
    from engine import VoiceGain
    vg = VoiceGain()
    t = np.arange(48000) / 48000
    voice = (np.sin(2 * np.pi * 220 * t) * 0.02).astype(np.float32)
    for i in range(0, len(voice), FRAME):
        vg.process_frame(voice[i:i + FRAME])
    gain_after_voice = vg.gain
    assert gain_after_voice > 2.0  # quiet mic boosted
    noise = (np.random.default_rng(3).standard_normal(48000)
             * 0.001).astype(np.float32)
    out = np.concatenate([vg.process_frame(noise[i:i + FRAME])
                          for i in range(0, len(noise), FRAME)])
    # Gain held (not pumped up by silence) and noise stays quiet.
    assert abs(vg.gain - gain_after_voice) < 0.01
    assert float(np.sqrt(np.mean(out ** 2))) < 0.01


def test_process_recording_before_after_same_length():
    from engine import process_recording
    t = np.arange(16000 * 2) / 16000  # Bluetooth-rate recording
    x = (np.sin(2 * np.pi * 220 * t) * 0.02).astype(np.float32)
    before, after = process_recording(x, 16000, strength=1.0,
                                      denoiser=FakeDenoiser())
    assert len(before) == len(after)
    assert abs(len(before) - 96000) < 200
    # quiet voice normalized up in the cleaned version
    assert float(np.sqrt(np.mean(after[-24000:] ** 2))) > \
        float(np.sqrt(np.mean(before[-24000:] ** 2)))


# ------------------------------------------- robotic-voice regression
def _speech_like(sr=48000, dur=4.0, f0=120.0):
    """Harmonic voice-like signal: formant-weighted harmonics,
    syllable envelope with pauses. Deterministic."""
    t = np.arange(int(sr * dur)) / sr
    env = np.clip(np.sin(2 * np.pi * 2 * t), 0, 1) ** 1.5
    env[:sr // 2] = 0
    # Gliding pitch (like real speech) so delay/distortion
    # measurements are not fooled by a fixed period.
    f0_t = f0 + 35 * np.sin(2 * np.pi * 0.9 * t) \
        + 15 * np.sin(2 * np.pi * 2.7 * t)
    phase = np.cumsum(f0_t) / sr
    x = np.zeros_like(t)
    for h in range(1, 40):
        f = f0 * h
        if f > sr / 2 - 200:
            break
        formant = (np.exp(-((f - 500) / 300) ** 2)
                   + 0.7 * np.exp(-((f - 1500) / 500) ** 2)
                   + 0.4 * np.exp(-((f - 2500) / 700) ** 2))
        x += formant / h * np.sin(2 * np.pi * h * phase)
    return (x / np.max(np.abs(x)) * 0.25 * env).astype(np.float32)


def _distortion_db(clean, out, delay=2 * FRAME):
    """Error vs clean after best-fit gain, accounting for the
    pipeline's two-frame RNNoise delay. Higher = cleaner."""
    c = clean[:-delay].astype(np.float64)
    o = out[delay:delay + len(c)].astype(np.float64)
    scale = np.dot(c, o) / max(np.dot(c, c), 1e-12)
    err = o - scale * c
    return 10 * np.log10(np.dot(scale * c, scale * c)
                          / max(np.dot(err, err), 1e-12))


def test_dry_mix_is_delay_aligned_no_comb_filter():
    """Wet delayed one frame + dry undelayed = comb filter (the
    robotic bug). With a denoiser that only delays (like RNNoise),
    the mix must reconstruct the voice almost perfectly."""
    class DelayDenoiser:
        strength = 1.0
        last_vad = 1.0
        def __init__(self):
            self._prev = np.zeros(2 * FRAME, dtype=np.float32)
        def process(self, x):
            out = np.concatenate([self._prev, x])[:len(x)]
            self._prev = np.concatenate([self._prev, x])[-2 * FRAME:]
            return out.astype(np.float32)
    clean = _speech_like()
    # Freeze gain at 1 so only the mix is measured.
    proc = FrameProcessor(DelayDenoiser(), strength=0.75)
    proc.voice_gain.process_frame = lambda f, vad=None: f
    out = np.concatenate([proc.process(clean[i:i + 960])
                          for i in range(0, len(clean), 960)])
    assert _distortion_db(clean, out) > 35


def test_limiter_does_not_distort_normal_voice():
    from engine import soft_limit
    x = _speech_like() * 2.0  # peaks 0.5, normal loud voice
    assert np.array_equal(soft_limit(x), x)  # identity below knee
    loud = soft_limit(x * 4.0)  # peaks 2.0
    assert np.max(np.abs(loud)) <= 1.0


def test_resampler_suppresses_upsampling_images():
    """16kHz Bluetooth mic -> 48kHz: linear interpolation left a
    loud image tone (metallic edge); windowed sinc must not."""
    sr_in, f = 16000, 6000
    x = (np.sin(2 * np.pi * f * np.arange(sr_in * 2) / sr_in)
         * 0.5).astype(np.float32)
    r = Resampler(sr_in, 48000)
    out = np.concatenate([r.process(x[i:i + 320])
                          for i in range(0, len(x), 320)])
    spec = np.abs(np.fft.rfft(out[48000:] * np.hanning(len(out) - 48000)))
    freqs = np.fft.rfftfreq(len(out) - 48000, 1 / 48000)
    def level(freq):
        return spec[np.argmin(np.abs(freqs - freq))]
    # Image of 6kHz around 16kHz sampling sits at 10kHz.
    assert 20 * np.log10(level(6000) / max(level(10000), 1e-9)) > 30


def test_jitter_stretch_preserves_pitch():
    jb = JitterBuffer(48000, target_ms=150)
    t = np.arange(7200) / 48000
    jb.write((np.sin(2 * np.pi * 220 * t) * 0.5).astype(np.float32))
    jb.read(960)
    jb.ring.drop(jb.size - 600)  # force a stretch read
    out = jb.read(960)
    assert jb.stretches == 1
    crossings = int(np.sum(np.diff(np.signbit(out))))
    # 220Hz for 20ms = ~8.8 crossings; pitch-dropping resample
    # to 960 from 600 would give ~5.5.
    assert crossings >= 7, crossings
    assert float(np.sqrt(np.mean(out ** 2))) > 0.15


def test_voice_gain_does_not_pump_syllable_to_syllable():
    from engine import VoiceGain
    vg = VoiceGain()
    clean = _speech_like(dur=6.0)
    gains = []
    for i in range(0, len(clean), FRAME):
        vg.process_frame(clean[i:i + FRAME])
        gains.append(vg.gain)
    gains = np.array(gains[100:])  # after settling
    # Settled gain must be nearly steady across syllables/pauses.
    assert gains.max() / max(gains.min(), 1e-6) < 1.35, (
        gains.min(), gains.max())


def test_real_rnnoise_speech_distortion_at_default_strength():
    """End-to-end with the real RNNoise: speech + room noise at the
    new default 75 must keep the voice recognisably intact and
    still cut noise in the pauses."""
    try:
        from rnnoise import RNNoise
        den = RNNoise(strength=1.0)
    except Exception:
        return
    clean = _speech_like()
    rng = np.random.default_rng(7)
    noisy = (clean + rng.standard_normal(len(clean)).astype(np.float32)
             * 0.02).astype(np.float32)
    proc = FrameProcessor(den, strength=0.75)
    out = np.concatenate([proc.process(noisy[i:i + 960])
                          for i in range(0, len(noisy), 960)])
    den.close()
    # Voice preserved far better than the old comb-filtered mix.
    assert _distortion_db(clean, out) > 3
    # Pause between syllables (0.8-0.95s, gain settled): room
    # noise is clearly quieter despite the natural dry mix.
    a, b = int(0.8 * SR), int(0.95 * SR)
    pause_in = float(np.sqrt(np.mean(noisy[a:b] ** 2)))
    pause_out = float(np.sqrt(np.mean(out[a + 2 * FRAME:b] ** 2)))
    assert pause_out < pause_in * 0.65, (pause_in, pause_out)
