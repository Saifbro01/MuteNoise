"""Offline demo: clean voice + synthetic fan/traffic noise -> noisy -> RNNoise clean.
Synthetic demo (user recording na). Run: python3 demo_offline.py [voice.mp3]
Outputs to ~/workspace/your_files/noise-demo-before.mp3 / noise-demo-after.mp3
"""
import os, shutil, subprocess, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rnnoise import RNNoise, SR

def load_voice(path):
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
         "-f", "f32le", "-"])
    return np.frombuffer(raw, dtype=np.float32).copy()

def synth_noise(n, rng):
    t = np.arange(n) / SR
    white = rng.standard_normal(n).astype(np.float32)
    # pink-ish (fan/traffic rumble): cumulative filter
    pink = np.zeros(n, dtype=np.float32); b = 0.0
    for i in range(n):
        b = 0.98 * b + 0.02 * white[i]; pink[i] = b
    pink /= (np.max(np.abs(pink)) + 1e-9)
    hum = 0.15 * np.sin(2 * np.pi * 100 * t) + 0.08 * np.sin(2 * np.pi * 200 * t)  # fan hum
    hiss = 0.25 * white  # fan hiss
    # slow traffic swell
    swell = 0.6 + 0.4 * np.sin(2 * np.pi * 0.07 * t)
    noise = (pink * 1.2 + hiss + hum.astype(np.float32)) * swell.astype(np.float32)
    return noise.astype(np.float32)

def rms(x): return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12)

def save_mp3(x, path):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR),
                    "-ac", "1", "-i", "-", "-codec:a", "libmp3lame", "-q:a", "3", path],
                   input=pcm, check=True)

def main():
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg paoa jay nai. ffmpeg install kore abar chalao. / "
                 "ffmpeg not found - install ffmpeg first.")
    voice_path = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser(
        "~/workspace/your_files/bangla-quote-voice.mp3")
    voice = load_voice(voice_path)
    voice = voice / (np.max(np.abs(voice)) + 1e-9) * 0.8
    rng = np.random.default_rng(42)
    noise = synth_noise(len(voice), rng)
    # mix at ~5 dB SNR (besh noisy)
    noise *= rms(voice) / rms(noise) / (10 ** (5 / 20))
    noisy = np.clip(voice + noise, -1, 1)

    den = RNNoise(strength=1.0)
    t0 = time.time(); clean = den.process(noisy); dt = time.time() - t0
    # RNNoise has ~1 frame lookahead delay; align roughly for metrics
    outdir = os.path.expanduser("~/workspace/your_files")
    if not os.path.isdir(os.path.dirname(outdir)):
        outdir = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(outdir, exist_ok=True)
    before = os.path.join(outdir, "noise-demo-before.mp3")
    after = os.path.join(outdir, "noise-demo-after.mp3")
    save_mp3(noisy, before); save_mp3(clean, after)
    dur = len(voice) / SR
    print(f"voice: {voice_path} ({dur:.1f}s)")
    print(f"noisy RMS {rms(noisy):.4f}  clean RMS {rms(clean):.4f}")
    # noise-only tail estimate: first 0.3s assumed mostly noise in TTS? report overall
    print(f"process time {dt:.2f}s for {dur:.1f}s audio = {dt/dur*100:.1f}% of realtime (1 core)")
    print(f"before: {before}\nafter:  {after}")

if __name__ == "__main__":
    main()
