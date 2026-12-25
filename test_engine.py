"""MuteNoise engine tests — run: python -m pytest test_engine.py -q
(or plain: python test_engine.py)"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import (DeEsser, FrameProcessor, HighPass, JitterBuffer,
                    LiveEngine,
                    Resampler, RingBuffer, VoiceGain, load_settings,
                    match_device, process_recording, sanitize,
                    save_settings, soft_limit)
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
    t = np.arange(FRAME) / SR
    loud = np.sin(2 * np.pi * 440 * t).astype(np.float32)  # RMS 0.71
    out = p.process(loud)
    assert len(out) == FRAME
    # Fake denoiser halved it; dry floor is the previous frame
    # (zeros here, aligned with RNNoise's two-frame delay), and
    # the limiter is identity at this level. Voice gain starts
    # turning this very loud signal down fast.
    rms = float(np.sqrt(np.mean(out.astype(np.float64) ** 2)))
    assert 0.15 < rms < 0.45, rms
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
    out = jb.read(960)
    assert out[0] == 0  # crossfade-in from silence, no click
    assert np.allclose(out[128:], 0.5)
    # Drain to a short buffer: stretch instead of silence gap.
    jb.ring.drop(jb.size - 600)
    out = jb.read(960)
    assert np.allclose(out, 0.5) and jb.stretches == 1
    # Real underrun -> re-prime, then continuous again.
    jb.read(960)
    assert jb.underruns >= 1 and not jb.primed
    jb.write(np.ones(8000, dtype=np.float32) * 0.25)
    out = jb.read(960)
    assert np.allclose(out[128:], 0.25)  # fade-in after re-prime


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
        # RNNoise gating confident speech to silence: VAD says
        # voice, wet path says nothing. Dry override must save it.
        strength = 1.0
        last_vad = 0.9
        def process(self, x):
            return np.zeros_like(x)
    quiet = (np.sin(2 * np.pi * 220 * np.arange(48000) / 48000)
             * 0.02).astype(np.float32)
    out = FrameProcessor(FakeDenoiser(), strength=1.0).process(quiet)
    # AGC boosted well past the fake denoiser's halving.
    assert np.sqrt(np.mean(out[-12000:] ** 2)) > 0.02
    # Even if RNNoise gated everything, aligned dry voice passes.
    t = np.arange(48000) / SR
    voice = (np.sin(2 * np.pi * 220 * t) * 0.5).astype(np.float32)
    out2 = FrameProcessor(ZeroDenoiser(), strength=1.0).process(voice)
    assert np.max(np.abs(out2[-12000:])) > 0.04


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
        # App stops using it -> after the (now 12s) idle grace,
        # mic closes again. Backdate the idle start instead of
        # sleeping through the whole grace in the test.
        demand["value"] = False
        _time.sleep(0.6)  # watchdog registers idle
        if eng._gate is not None and eng._gate._idle_since:
            eng._gate._idle_since -= 30.0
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
    # Freeze gain at 1 so only the mix is measured. Reference is
    # the high-passed clean signal: the 75Hz HP is intentional,
    # comb-filtering from a misaligned dry mix is not.
    hp = HighPass(SR)
    reference = np.concatenate([hp.process(clean[i:i + 960])
                                for i in range(0, len(clean), 960)])
    proc = FrameProcessor(DelayDenoiser(), strength=0.75)
    proc.voice_gain.process_frame = lambda f, vad=None: f
    out = np.concatenate([proc.process(clean[i:i + 960])
                          for i in range(0, len(clean), 960)])
    assert _distortion_db(reference, out) > 35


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
    hp = HighPass(SR)
    reference = np.concatenate([hp.process(clean[i:i + 960])
                                for i in range(0, len(clean), 960)])
    # Voice preserved far better than the old comb-filtered mix.
    assert _distortion_db(reference, out) > 3
    # Pause between syllables (0.8-0.95s, gain settled): room
    # noise is clearly quieter despite the natural dry mix.
    a, b = int(0.8 * SR), int(0.95 * SR)
    pause_in = float(np.sqrt(np.mean(noisy[a:b] ** 2)))
    pause_out = float(np.sqrt(np.mean(out[a + 2 * FRAME:b] ** 2)))
    assert pause_out < pause_in * 0.65, (pause_in, pause_out)


# ------------------------------------------- engine fixes regression
def test_sanitize_nan_inf_everywhere():
    bad = np.array([np.nan, np.inf, -np.inf, 0.5], dtype=np.float32)
    assert np.array_equal(sanitize(bad),
                          np.array([0, 0, 0, 0.5], dtype=np.float32))
    assert np.isfinite(Resampler(16000, 48000).process(
        np.tile(bad, 400))).all()
    rb = RingBuffer(16)
    rb.write(np.tile(bad, 4))
    assert np.isfinite(rb.read(16)).all()
    jb = JitterBuffer(48000)
    jb.write(np.tile(bad, 2000))
    assert np.isfinite(jb.read(960)).all()
    vg = VoiceGain()
    assert np.isfinite(vg.process_frame(np.tile(bad, 120))).all()
    assert math_isfinite(vg.gain)
    assert np.isfinite(soft_limit(np.tile(bad, 10))).all()
    proc = FrameProcessor(FakeDenoiser())
    assert np.isfinite(proc.process(np.tile(bad, 480))).all()
    before, after = process_recording(np.tile(bad, 4000), SR,
                                      denoiser=FakeDenoiser())
    assert np.isfinite(before).all() and np.isfinite(after).all()
    # Poisoned AGC state auto-resets instead of staying broken.
    vg.gain = float("nan")
    vg.level = float("inf")
    out = vg.process_frame(np.ones(FRAME, dtype=np.float32) * 0.1)
    assert np.isfinite(out).all() and math_isfinite(vg.gain)


def math_isfinite(v):
    import math
    return math.isfinite(v)


def test_resampler_polyphase_cached_float32():
    r1 = Resampler(44100, 48000)
    r2 = Resampler(44100, 48000)
    assert r1._bank is r2._bank  # cached/shared, not rebuilt
    assert r1._bank.dtype == np.float32
    assert r1._bank.shape[0] == Resampler.PHASES
    t = np.arange(44100) / 44100
    x = (np.sin(2 * np.pi * 440 * t) * 0.5).astype(np.float32)
    out = np.concatenate([r1.process(x[i:i + 441])
                          for i in range(0, len(x), 441)])
    assert abs(len(out) - 48000) < 100
    assert float(np.sqrt(np.mean(out[12000:36000] ** 2))) > 0.3
    r1.reset()  # reusable after reset, same timing
    out2 = r1.process(x)
    assert abs(len(out2) - 48000) < 100


def test_jitter_default_prime_150ms_stable_no_decay():
    # Stability first: 70ms prime underran repeatedly on Bluetooth
    # (voice cut out again and again), so default is 150ms, cap
    # 320ms, earned headroom never decays within a session, and
    # re-prime after an underrun needs only half the target.
    jb = JitterBuffer(48000)
    assert jb.target == int(48000 * 0.150)
    assert jb.max_target == int(48000 * 0.320)
    jb.write(np.ones(jb.target, dtype=np.float32) * 0.5)
    jb.read(960)
    assert jb.primed
    jb.ring.drop(jb.size - 10)
    jb.read(960)  # real underrun
    assert jb.underruns == 1 and not jb.primed
    assert jb.target > jb.base_target  # earned more headroom
    assert jb.target <= jb.max_target
    earned = jb.target
    # Half-target is enough to re-prime (short silence gap)...
    jb.write(np.ones(jb.target // 2 + 960, dtype=np.float32) * 0.5)
    out = jb.read(960)
    assert jb.primed and np.max(np.abs(out)) > 0.1
    # ...and stable reads never decay the earned target away.
    for _ in range(50):
        jb.write(np.ones(960, dtype=np.float32) * 0.5)
        jb.read(960)
    assert jb.target == earned


def test_default_buffer_survives_200ms_bluetooth_bursts():
    """Default settings, input in 200ms bursts (bad Bluetooth):
    after priming there must be no silent (cut-out) blocks."""
    jb = JitterBuffer(48000)
    blocks = []
    for tick in range(250):  # 5s of 20ms output ticks
        if tick % 10 == 0:  # 200ms burst, then silence from device
            jb.write(np.ones(9600, dtype=np.float32) * 0.5)
        blocks.append(jb.read(960))
    rms = [float(np.sqrt(np.mean(b ** 2))) for b in blocks]
    silent = sum(1 for v in rms[20:] if v < 0.02)
    assert silent == 0, (silent, jb.underruns, jb.stretches)


def test_stream_attempts_stability_first():
    eng = LiveEngine()
    attempts = eng._attempts(2, 48000)
    # 100ms/20ms first - never the 50ms/10ms that cut out.
    assert attempts[0] == (0.10, 2, 960), attempts
    assert attempts[1] == (0.15, 2, 960), attempts
    assert all(a[0] != 0.05 for a in attempts)


def test_watchdog_xrun_storm_does_not_reconnect():
    """Bluetooth xrun status flags while audio flows must not
    trigger a reconnect loop (that chopped the voice)."""
    import time as _time
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        eng.start(1, 2, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)")
        eng.xruns += 500  # xrun storm, streams still alive
        _time.sleep(1.2)
        assert eng.reconnects == 0, "xrun storm caused reconnect"
        assert eng.running
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


def test_jitter_gradual_drift_trim_crossfaded():
    jb = JitterBuffer(48000, target_ms=150)  # target 7200
    t = np.arange(12000) / 48000
    jb.write((np.sin(2 * np.pi * 220 * t) * 0.5).astype(np.float32))
    before = jb.size
    out = jb.read(960)
    # Gradual: only a few samples trimmed per read, not a big drop.
    assert 0 < jb.trims <= 20, jb.trims
    assert before - jb.size == 960 + jb.trims
    # Crossfaded splice: no sample-to-sample click.
    assert float(np.max(np.abs(np.diff(out)))) < 0.05


def test_match_device_exact_and_longest_no_weak_guess():
    devs = [(0, "Microphone"), (1, "Microphone (USB Headset)"),
            (2, "Microphone (USB Headset) Pro")]
    assert match_device(devs, "Microphone (USB Headset)") == 1
    assert match_device(devs, "microphone (usb headset)") == 1
    # Closest/longest substring wins, not the first hit.
    assert match_device(devs, "Microphone (USB Headset) Pro Max") == 2
    # Weak overlap must not guess a wrong mic.
    assert match_device([(0, "Mic"), (1, "Speakers")],
                        "Microphone (Realtek High Definition)") is None
    assert match_device([(0, "Headset"), (1, "Speakers")],
                        "Headset (Airbuds Hands-Free)") is None
    # Windows-truncated prefix still matches.
    assert match_device([(0, "Headset (Airbuds Hands"), (1, "Speakers")],
                        "Headset (Airbuds Hands-Free)") == 0


def test_resolve_never_stale_index():
    class SD:
        def query_devices(self, index=None):
            return [
                {"name": "Speakers", "max_input_channels": 0,
                 "max_output_channels": 2},
                {"name": "Microphone (Realtek)",
                 "max_input_channels": 1, "max_output_channels": 0},
                {"name": "Headset (Airbuds Hands-Free)",
                 "max_input_channels": 1, "max_output_channels": 0},
            ]
    sd = SD()
    # Named device present at its new index.
    assert LiveEngine._resolve(
        sd, "Headset (Airbuds Hands-Free)", "in", fallback=0) == 2
    # Named device absent: None, NEVER the stale fallback index
    # (which now points at Speakers / a different mic).
    assert LiveEngine._resolve(
        sd, "USB Mic (Gone)", "in", fallback=1) is None
    # No name recorded: fallback is all we have.
    assert LiveEngine._resolve(sd, "", "in", fallback=1) == 1


def test_agc_fast_turn_down():
    vg = VoiceGain()
    vg.gain = 4.0           # settled on a quiet mic...
    vg._speech_frames = 500
    vg.level = 0.02
    t = np.arange(FRAME) / SR
    loud = (np.sin(2 * np.pi * 220 * t) * 0.9).astype(np.float32)
    out = vg.process_frame(loud, vad=0.9)  # ...then a loud frame
    assert vg.gain < 1.2, vg.gain          # down within one frame
    assert float(np.max(np.abs(out))) < 1.0  # peak did not clip


def test_agc_quiet_speech_vad_override_and_reset():
    t = np.arange(FRAME) / SR
    quiet = (np.sin(2 * np.pi * 220 * t) * 0.007).astype(np.float32)
    vg = VoiceGain()
    vg.noise_floor = 0.01  # speech sits under the floor gate
    for _ in range(100):
        vg.process_frame(quiet, vad=0.95)  # confident voice: adapt
    assert vg.gain > 2.0, vg.gain
    vg2 = VoiceGain()
    vg2.noise_floor = 0.01
    for _ in range(100):
        vg2.process_frame(quiet, vad=0.1)  # not voice: hold
    assert vg2.gain == 1.0
    vg.reset()
    assert vg.gain == 1.0 and vg.level == 0.0
    proc = FrameProcessor(FakeDenoiser())
    proc.voice_gain.gain = 5.0
    proc.reset_state()
    assert proc.gain == 1.0 and proc.vad == 0.0


def test_high_pass_75hz():
    t = np.arange(SR) / SR
    for freq, lo, hi in ((30, 0.0, 0.25), (440, 0.95, 1.01)):
        x = (np.sin(2 * np.pi * freq * t) * 0.5).astype(np.float32)
        hp = HighPass(SR)
        y = np.concatenate([hp.process(x[i:i + FRAME])
                            for i in range(0, len(x), FRAME)])
        ratio = float(np.sqrt(np.mean(y[SR // 2:] ** 2))
                      / np.sqrt(np.mean(x[SR // 2:] ** 2)))
        assert lo < ratio < hi, (freq, ratio)
    hp = HighPass(SR)
    y = hp.process(np.ones(SR, dtype=np.float32))  # DC removed
    assert abs(float(y[-1])) < 0.01


def test_vad_adaptive_dry_mix_quiet_pause_and_gated_speech():
    def run(vad):
        class Zero:
            strength = 1.0
            last_vad = vad
            def process(self, x):
                return np.zeros_like(x)
        t = np.arange(SR) / SR
        voice = (np.sin(2 * np.pi * 220 * t) * 0.5).astype(np.float32)
        out = FrameProcessor(Zero(), strength=1.0).process(voice)
        return float(np.sqrt(np.mean(out[-12000:] ** 2)))
    pause_rms = run(0.0)    # dry leak shrinks in pauses
    gated_rms = run(0.9)    # dry override saves gated speech
    assert pause_rms < 0.02, pause_rms
    # >3.5x (was 5x): pause dry floor raised so voice is never
    # gated to near-silence between syllables (cut-out reports).
    assert gated_rms > 3.5 * pause_rms, (gated_rms, pause_rms)


def test_bypass_feeds_denoiser_and_toggle_warm():
    class Counting:
        strength = 1.0
        last_vad = 0.9
        def __init__(self):
            self.calls = 0
        def process(self, x):
            self.calls += 1
            return (x * 0.5).astype(np.float32)
    den = Counting()
    proc = FrameProcessor(den, strength=1.0, bypass=True)
    x = np.ones(FRAME * 3, dtype=np.float32) * 0.25
    out = proc.process(x)
    assert np.allclose(out, x)      # true bypass out...
    assert den.calls == 3           # ...but denoiser kept warm
    proc.set_bypass(False)
    proc.process(x)
    assert den.calls == 6


def test_frame_processor_auto_reset_on_denoiser_glitch():
    class Glitchy:
        strength = 1.0
        last_vad = float("nan")
        def __init__(self):
            self.calls = 0
            self.reset_calls = 0
        def process(self, x):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("glitch")
            return np.full_like(x, np.nan)
        def reset(self):
            self.reset_calls += 1
    den = Glitchy()
    t = np.arange(FRAME * 4) / SR
    x = (np.sin(2 * np.pi * 220 * t) * 0.3).astype(np.float32)
    proc = FrameProcessor(den, strength=1.0)
    out = proc.process(x)
    assert np.isfinite(out).all()
    assert proc.resets >= 1 and den.reset_calls >= 1
    assert proc.vad == 0.0  # NaN VAD sanitised


def test_process_recording_delay_aligned():
    class DelayDenoiser:
        strength = 1.0
        last_vad = 1.0
        def __init__(self):
            self._prev = np.zeros(2 * FRAME, dtype=np.float32)
        def process(self, x):
            out = np.concatenate([self._prev, x])[:len(x)]
            self._prev = np.concatenate([self._prev, x])[-2 * FRAME:]
            return out.astype(np.float32)
    # Aperiodic signal so correlation has one unambiguous peak.
    rng = np.random.default_rng(11)
    env = np.clip(np.sin(2 * np.pi * 3 * np.arange(SR) / SR), 0, 1)
    x = (rng.standard_normal(SR) * 0.15 * env).astype(np.float32)
    before, after = process_recording(x, SR, strength=1.0,
                                      denoiser=DelayDenoiser())
    assert len(before) == len(after)
    seg_b = before[12000:36000].astype(np.float64)
    lags = range(-960, 961, 8)
    scores = []
    for lag in lags:
        seg_a = after[12000 + lag:36000 + lag].astype(np.float64)
        scores.append(float(np.dot(seg_b, seg_a)))
    best_lag = list(lags)[int(np.argmax(scores))]
    assert abs(best_lag) <= 16, best_lag  # aligned, not 960 late


def test_atomic_settings_save_failure_keeps_original():
    import engine as engine_mod
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          ".test-atomic")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "settings.json")
    try:
        assert save_settings({"strength": 80}, path=path)
        real_replace = os.replace
        def boom(a, b):
            raise OSError("simulated crash during save")
        engine_mod.os.replace = boom
        try:
            assert save_settings({"strength": 10}, path=path) is False
        finally:
            engine_mod.os.replace = real_replace
        # Original intact, no temp file left behind.
        assert load_settings(path=path)["strength"] == 80
        assert os.listdir(folder) == ["settings.json"]
    finally:
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)


def test_settings_and_strength_nan_guards():
    from engine import _clean_settings
    assert _clean_settings({"strength": float("nan")})["strength"] == 75
    assert _clean_settings({"strength": float("inf")})["strength"] == 75
    proc = FrameProcessor(FakeDenoiser(), strength=float("nan"))
    assert proc.strength == 1.0
    proc.strength = float("inf")
    assert proc.strength == 1.0


def test_channel_switch_crossfade():
    eng = LiveEngine()
    eng.in_sr = SR
    data = np.zeros((960, 2), dtype=np.float32)
    data[:, 0] = 0.1   # current channel, quiet
    data[:, 1] = 1.0   # voice actually on the right
    out = None
    for _ in range(5):  # sustained votes, then switch
        out = eng._select_channel(data.copy())
    assert eng._in_channel == 1
    assert abs(float(out[0]) - 0.1) < 0.05   # starts at old channel
    assert abs(float(out[-1]) - 1.0) < 1e-6  # ends at new channel
    assert float(np.max(np.abs(np.diff(out)))) < 0.01  # no click


def test_watchdog_acts_on_callback_errors_and_status_raises():
    import time as _time
    eng, fake_sd, engine_mod, orig = _live_engine_with_fake_sd()
    try:
        eng.start(1, 2, in_name="Headset (Airbuds Hands-Free)",
                  out_name="CABLE Input (VB-Audio Virtual Cable)")
        eng.processor.voice_gain.gain = 5.0
        def raiser(msg, ok=True):
            raise RuntimeError("GUI gone")
        eng.on_status = raiser  # must not kill the watchdog
        eng.callback_errors += 10  # callback trouble storm
        deadline = _time.monotonic() + 4
        while eng.reconnects < 1 and _time.monotonic() < deadline:
            _time.sleep(0.05)
        assert eng.reconnects >= 1, "watchdog ignored callback errors"
        assert eng._latency_step >= 1  # safer buffering next open
        assert eng.processor.gain == 1.0  # AGC reset on reconnect
        assert eng.running
    finally:
        eng.stop()
        engine_mod.RNNoise = orig


def test_rnnoise_close_thread_safe_and_dll_kept():
    try:
        from rnnoise import RNNoise
        den = RNNoise(strength=1.0)
    except Exception:
        return
    import threading
    den2 = RNNoise(strength=1.0)
    assert den.lib is den2.lib  # DLL handle kept/shared, not reloaded
    errors = []
    def work():
        try:
            for _ in range(200):
                den.process_frame(np.zeros(FRAME, dtype=np.float32))
        except RuntimeError:
            pass  # closed under us: clean failure, no crash
        except Exception as e:  # pragma: no cover
            errors.append(e)
    threads = [threading.Thread(target=work) for _ in range(4)]
    for th in threads:
        th.start()
    den.close()
    den.close()  # idempotent
    for th in threads:
        th.join()
    assert not errors
    try:
        den.process_frame(np.zeros(FRAME, dtype=np.float32))
        raise AssertionError("closed RNNoise must not process")
    except RuntimeError:
        pass
    den.reset()  # revives with fresh state
    out, vad = den.process_frame(
        np.full(FRAME, np.nan, dtype=np.float32))
    assert np.isfinite(out).all() and vad == vad  # finite, not NaN
    den.close()
    den2.close()


def test_demand_probe_caches_endpoint_and_result():
    import demand
    import default_mic
    counts = {"endpoint": 0, "sessions": 0}
    orig_platform = demand.sys.platform
    orig_find = default_mic.find_virtual_mic_endpoint_id
    orig_sessions = demand._list_sessions
    orig_cache = dict(demand._probe_cache)
    try:
        demand.sys.platform = "win32"
        def fake_find():
            counts["endpoint"] += 1
            return "{0.0.1.00000000}.{fake}"
        def fake_sessions(endpoint_id):
            counts["sessions"] += 1
            return [(demand.SESSION_ACTIVE, 424242, False)]
        default_mic.find_virtual_mic_endpoint_id = fake_find
        demand._list_sessions = fake_sessions
        demand._probe_cache.update(
            {"endpoint_id": None, "endpoint_at": 0.0, "result": None,
             "result_at": 0.0, "has_result": False})
        assert demand.virtual_mic_in_use() is True
        assert demand.virtual_mic_in_use() is True  # 500ms cache
        assert counts == {"endpoint": 1, "sessions": 1}, counts
        # Result expires after 500ms; endpoint stays cached (30s).
        demand._probe_cache["result_at"] -= 1.0
        assert demand.virtual_mic_in_use() is True
        assert counts == {"endpoint": 1, "sessions": 2}, counts
    finally:
        demand.sys.platform = orig_platform
        default_mic.find_virtual_mic_endpoint_id = orig_find
        demand._list_sessions = orig_sessions
        demand._probe_cache.update(orig_cache)


def test_com_init_once_per_thread():
    import threading
    import default_mic
    calls = []
    class FakeOle:
        def CoInitializeEx(self, a, b):
            calls.append(threading.current_thread().name)
            return 0
    fake = FakeOle()
    def run():
        assert default_mic._ensure_com(fake)
        assert default_mic._ensure_com(fake)  # second time: no-op
    t1 = threading.Thread(target=run, name="com-t1")
    t1.start(); t1.join()
    assert calls == ["com-t1"], calls
    t2 = threading.Thread(target=run, name="com-t2")
    t2.start(); t2.join()
    assert calls == ["com-t1", "com-t2"], calls


# ------------------------------------------- v2.0.0 voice quality
def test_pause_gate_silences_long_pause_not_speech():
    """Adaptive gate: a long noise-only pause eases right down,
    but confident speech (even gated to silence by RNNoise) and
    its 180ms tail pass at full level - no chopped endings."""
    class Zero:
        strength = 1.0
        last_vad = 0.0
        def process(self, x):
            return np.zeros_like(x)
    rng = np.random.default_rng(5)
    noise = (rng.standard_normal(SR * 3) * 0.03).astype(np.float32)
    den = Zero()
    proc = FrameProcessor(den, strength=0.75)
    out = np.concatenate([proc.process(noise[i:i + FRAME])
                          for i in range(0, len(noise), FRAME)])
    tail = float(np.sqrt(np.mean(out[-SR:] ** 2)))
    assert tail < 0.03 * 0.05, tail  # >26dB down in a long pause
    # Speech the denoiser gates away: dry override + open gate.
    den.last_vad = 0.9
    t = np.arange(SR) / SR
    voice = (np.sin(2 * np.pi * 220 * t) * 0.3).astype(np.float32)
    out = np.concatenate([proc.process(voice[i:i + FRAME])
                          for i in range(0, len(voice), FRAME)])
    speech_rms = float(np.sqrt(np.mean(out[-12000:] ** 2)))
    assert speech_rms > 0.035, speech_rms
    # Tail right after VAD drops: hangover keeps it open.
    den.last_vad = 0.0
    tail_out = np.concatenate([proc.process(voice[i:i + FRAME])
                               for i in range(0, FRAME * 10, FRAME)])
    assert float(np.sqrt(np.mean(tail_out ** 2))) > 0.4 * speech_rms
    # Latency unchanged: still exactly the two RNNoise frames.
    assert proc.delay_frames == 2


def test_deesser_tames_sibilance_leaves_voice():
    t = np.arange(SR) / SR
    harsh = (np.sin(2 * np.pi * 200 * t) * 0.2
             + np.sin(2 * np.pi * 8000 * t) * 0.2).astype(np.float32)
    d = DeEsser()
    y = np.concatenate([d.process(harsh[i:i + FRAME])
                        for i in range(0, len(harsh), FRAME)])
    def band(sig, f):
        seg = sig[SR // 2:]
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        freqs = np.fft.rfftfreq(len(seg), 1 / SR)
        return spec[np.argmin(np.abs(freqs - f))]
    assert band(y, 8000) < band(harsh, 8000) * 0.85   # harshness cut
    assert band(y, 200) > band(harsh, 200) * 0.98     # voice intact
    # Pure voiced frame passes untouched; NaN never poisons it.
    voice = (np.sin(2 * np.pi * 200 * t) * 0.3).astype(np.float32)
    d2 = DeEsser()
    out = np.concatenate([d2.process(voice[i:i + FRAME])
                          for i in range(0, len(voice), FRAME)])
    assert np.allclose(out, voice, atol=1e-6)
    bad = np.tile(np.array([np.nan, np.inf, 0.5], dtype=np.float32),
                  FRAME // 3)
    assert np.isfinite(d2.process(bad)).all()
    assert np.isfinite(d2.process(voice[:FRAME])).all()


def test_dry_weight_smoothed_no_mix_steps():
    """Dry weight must glide, not step frame to frame (steps
    amplitude-modulate the voice into a robotic warble)."""
    class Flip:
        strength = 1.0
        last_vad = 0.9
        def process(self, x):
            return np.zeros_like(x)
    den = Flip()
    proc = FrameProcessor(den, strength=0.75)
    t = np.arange(FRAME) / SR
    frame = (np.sin(2 * np.pi * 220 * t) * 0.3).astype(np.float32)
    for _ in range(50):
        proc.process(frame)
    before = proc._dry_w_smooth
    den.last_vad = 0.0
    proc.process(frame)
    assert abs(proc._dry_w_smooth - before) < 0.12, (
        before, proc._dry_w_smooth)


def test_real_rnnoise_long_pause_near_silent_v2():
    """End-to-end, real RNNoise: speech + fan noise, then a long
    pause. Pause must be near-silent at the 75 default while the
    speech distortion stays at least as good as v1.9.3 (~8.5dB
    on this synthetic voice; assert with margin)."""
    try:
        from rnnoise import RNNoise
        den = RNNoise(strength=1.0)
    except Exception:
        return
    clean = _speech_like(dur=3.0)
    rng = np.random.default_rng(3)
    def fan(n):
        x = rng.standard_normal(n).astype(np.float32)
        low = np.convolve(x, np.ones(24) / 24, mode="same")
        return (low * 0.10 + x * 0.008).astype(np.float32)
    sig = np.concatenate([clean + fan(len(clean)),
                          fan(3 * SR)]).astype(np.float32)
    proc = FrameProcessor(den, strength=0.75)
    out = np.concatenate([proc.process(sig[i:i + 960])
                          for i in range(0, len(sig), 960)])
    den.close()
    assert np.isfinite(out).all()
    a, b = int(4.5 * SR), int(5.9 * SR)
    pin = float(np.sqrt(np.mean(sig[a:b] ** 2)))
    pout = float(np.sqrt(np.mean(out[a:b] ** 2)))
    assert 20 * np.log10(pin / max(pout, 1e-9)) > 25, (pin, pout)
    hp = HighPass(SR)
    ref = np.concatenate([hp.process(clean[i:i + 960])
                          for i in range(0, len(clean), 960)])
    assert _distortion_db(ref, out[:len(clean)]) > 7.0


if __name__ == "__main__":
    _tests = [(name, fn) for name, fn in sorted(list(globals().items()))
              if name.startswith("test_") and callable(fn)]
    for name, fn in _tests:
        fn()
        print("PASS", name)
    print("All %d tests passed." % len(_tests))
