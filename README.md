# MuteNoise

![MuteNoise banner](banner.png)

**Mic noise off. Voice clear. — যেকোনো Windows PC-তে, GPU ছাড়াই।**

[![Get it on GitHub](https://img.shields.io/badge/GET_IT_ON-GitHub-black?style=for-the-badge&logo=github&logoColor=white)](https://github.com/Saifbro01/MuteNoise/releases/latest/download/MuteNoise-Setup.exe)

MuteNoise removes background noise (fan, traffic, people talking nearby)
from your microphone in real time, so the other side hears only your voice.
Like NVIDIA Broadcast — but it runs on **any Windows PC or laptop**, even
old ones, because it uses the lightweight RNNoise AI model on CPU.
No RTX GPU, no subscription, no cloud: everything runs on your own PC.

> এটা headphone-এর ANC না। ANC হলো তুমি যা শোনো সেটা কমানো।
> MuteNoise হলো **তোমার mic দিয়ে অপর পাশে যা যায়** সেটা পরিষ্কার করা।

```
[Airbuds / any mic] -> [MuteNoise: AI noise removal] -> [Virtual mic] -> [Zoom / Discord / Meet / Messenger]
```

## Demo

Synthetic demo (TTS voice + fan/traffic noise mixed in, then cleaned):

- Before (noisy): `noise-demo-before.mp3`
- After (clean): `noise-demo-after.mp3`

In our test, noise between words dropped by about **25 dB**, using only
~5% of one CPU core. Try it on your own recording:

```
python demo_offline.py your-recording.mp3
```

## What's new in v2.0.0

- 🎙️ **Clearer, more natural voice**: gentler strength curve with a
  smoothed dry-voice mix (no robotic warble), a de-esser that tames
  harsh "s" sounds, and an adaptive pause gate that learns your room
  and eases background noise right down between words — with a
  hangover so word endings are never chopped. In our synthetic test
  (voice + fan noise) long pauses dropped by ~35 dB at the default
  strength while speech stayed as clean as before.
- ✨ **Premium new look**: status card with the live wave, status and
  big Start/Stop together, cleaner spacing and typography in both
  dark and light mode.
- 🎚️ **Strength presets**: one tap for **Natural** (55), **Balanced**
  (75, default) or **Strong** (92) — or use the slider for anything
  in between. The current strength is always shown as a percentage.
- 🎙 The **Noise test** is now a full-width button — record 5 seconds
  and hear Before vs After on your own mic.

## Features

- 🎙️ Real-time AI noise suppression (RNNoise, ~10 ms delay)
- 💻 Runs on old/low-end laptops — CPU only, no GPU needed
- 🎧 Works with Bluetooth earbuds, headset, USB or built-in mic
  (16 kHz / 44.1 kHz / 48 kHz mics are auto-resampled)
- 🎚️ Strength presets (Natural / Balanced / Strong) + slider + one-click Bypass
- 📊 Input & clean-output level meters + voice detection indicator
- 🔁 Auto-reconnect if the Bluetooth mic drops mid-call
- 💾 Select your microphone only - output is automatic. Remembers mic/strength — after the first **Start** it
  auto-starts on launch with the same settings (Stop turns that off)
- 🎤 On Start, **Mute Noise Microphone becomes the Windows default
  microphone**, so every app using the system default gets your clean
  voice automatically. Stop/Exit restores your previous default mic.
  (An app with its own explicit mic choice keeps that choice - set it
  to Default or Mute Noise Microphone there.)
- 🔇 **Mic only on when needed** (Advanced, on by default): your real
  microphone stays OFF — no Windows mic-in-use icon — until an app
  actually uses Mute Noise Microphone, then it turns on automatically
  (and off again a few seconds after the app stops). Turn it off in
  Advanced if you prefer always-on capture.
- 🪟 Optional **Windows startup** (Advanced → *Windows start hole auto
  chalao*): at PC boot MuteNoise starts **hidden in the system tray**
  and begins cleaning your mic automatically — no window shown.
  Tray icon menu: **Open / Start / Stop / Exit**. Closing the window
  (X) also minimizes to tray and keeps it running in the background
- 🇧🇩 English / Bangla language toggle (bottom of the window,
  remembered; **English by default**, switch to Bangla anytime)
- ❤️ Donate button: Bangladesh via Bangla QR (bKash/Nagad/MFS),
  worldwide via Binance crypto QR — manual verification only
- 🔒 Your voice never leaves your PC (only an update check touches the internet)
- ⬆️ In-app updates: Skip/Update dialog with release notes, downloads
  and installs inside the app — no GitHub visit needed
- 🎙 **Noise test**: record 5 seconds, then play **Before** (raw mic)
  vs **After** (MuteNoise cleaned) and hear the difference yourself
- 🔊 **Smart voice gain**: quiet mics are boosted and loud mics are
  turned down automatically to a steady call level — gain holds
  through pauses, so room noise is never pumped up

## Dark mode & animation / ডার্ক মোড ও অ্যানিমেশন

Tap **🌙 Dark** (bottom row) for dark mode; your choice is remembered. Dark/light applies seamlessly to the whole app — mic dropdown, scrollbars, meters, slider, checkboxes, Donate, Noise test, update and message dialogs, and the Windows title bar.
The header shows a live sound-wave animation that dances with your
clean voice while running.

## Updates / আপডেট

MuteNoise checks for updates on startup. When a newer version is
published, a dialog pops up in the app showing **what's new**, with
**Skip** (never nagged again for that version) and **Update now**.
Update downloads inside the app with a progress bar, installs
silently and reopens MuteNoise — you never have to visit GitHub.
Your settings are kept. The download is verified before it runs
(exact file size, and the SHA-256 digest GitHub reports for the
release), and only the official `MuteNoise-Setup.exe` from the
GitHub release is ever downloaded. You can also press **Check for
updates** anytime.

> ⚠️ **Portable `MuteNoise.exe` users:** the in-app update always
> downloads and runs the **installer** (`MuteNoise-Setup.exe`) — it
> does not replace your portable file in place. After updating,
> MuteNoise is installed normally (Start Menu entry, uninstaller);
> delete the old portable `MuteNoise.exe` yourself so you do not
> keep launching the old version by mistake. Settings in
> `%APPDATA%\MuteNoise\` are kept either way. Maintainers: see [RELEASING.md](RELEASING.md); write the
release notes in the GitHub Release body — that text is what users
see in the dialog.

## Install (Windows, step by step)

### Option A: MuteNoise-Setup.exe — installer, no Python needed (easiest)
Download **`MuteNoise-Setup.exe`** from the
[latest GitHub Release](https://github.com/Saifbro01/MuteNoise/releases)
and run it (64-bit Windows 10 or 11). It installs MuteNoise
properly: **Start Menu entry and an uninstaller**, plus a Desktop
icon and Windows auto-start (background tray) if you tick those
boxes in the installer — they are unticked by default, and updates
never re-add an icon/auto-start you removed. No Python install
needed. A portable single-file **`MuteNoise.exe`** is also attached
if you prefer (see the portable update warning above).
**VB-CABLE is included** — no separate download. MuteNoise needs
the VB-CABLE virtual microphone driver, so the installer bundles
it and installs it silently if it is not already on your PC
(Windows asks for administrator permission once — click **Yes**),
then asks you to **restart your PC once**.

> **VB-CABLE credit:** VB-CABLE is developed by **VB-Audio**
> (official website: **www.vb-cable.com**). It is distributed
> under a **donationware** model — if you find it useful, you are
> welcome to support VB-Audio through donations or licensing on
> their website. MuteNoise bundles it with VB-Audio's permission
> under that model; the same credit is shown in the installer and
> in the app's Donate dialog.
Then open MuteNoise from the Desktop icon, select your microphone
(it starts automatically) or press the big **Start** button.
**Mute Noise Microphone** (shown as `CABLE Output` if Windows rename
needs admin) becomes the Windows default mic, so Zoom/Discord/Meet
use it automatically when set to the system default. Settings are saved in `%APPDATA%\MuteNoise\`,
never next to the exe.

> ⚠️ **Windows SmartScreen warning / "Windows protected your PC"**
> MuteNoise is a free open-source app and is **not code-signed yet**,
> so Windows may show this warning when you first run the installer
> or exe. This is normal for new unsigned apps. Click
> **More info → Run anyway** to continue.
>
> 🇧🇩 Bangla: MuteNoise free open-source app, ekhono code-signing
> certificate kena hoy nai (certificate kinte taka lage), tai
> Windows warning dekhate pare. **More info** chap diye
> **Run anyway** chap dilei cholbe. Warning ta free-te sorano jay
> na — code-signing certificate kena future plan.
>
> Only download MuteNoise from the official GitHub repo above.

### Option B: ZIP + setup.bat (Python auto-installed)
Download this project as a ZIP and extract it anywhere
(e.g. `C:\MuteNoise`), then double-click **`setup.bat`**. It will:
1. Check Python — if missing, **auto-download and silently install**
   Python 3.12 (winget, or python.org installer as fallback)
2. Install the needed libraries
3. Check `rnnoise.dll`
4. Guide you to install **VB-CABLE** (free virtual mic driver) if missing

> VB-CABLE: download from https://vb-audio.com/Cable/ , extract,
> right-click `VBCABLE_Setup_x64.exe` → **Run as administrator**,
> then **restart your PC**.

### Step 3: Run MuteNoise
Double-click **`run.bat`**, then just press the big **Start** button.
The black CMD window closes by itself as soon as the app opens
(`run.bat` launches the app with `pythonw.exe`, no console window).
If the app ever fails to open, it writes `mutenoise-error.log`
next to `app.py` and shows a dialog — run `setup.bat` again.
MuteNoise auto-detects your mic (Bluetooth **"Hands-Free"** headset
preferred) and sends clean voice to **`CABLE Input`** — the selected
devices are shown in small text under the button. Adjust the strength
slider if needed — 75% (the default) keeps your voice natural.
Need manual device choice, bypass or level meters? Press
**Advanced / Bistarito**.

### Step 4: Use it in your app
MuteNoise sets **`Mute Noise Microphone`** (shown as `CABLE Output`
if Windows rename needs admin) as the Windows default microphone
while it runs, so Zoom / Discord / Google Meet / Messenger use your
clean voice automatically when their mic is set to Default. If an
app has a specific mic chosen, change it to Default or
Mute Noise Microphone once. Pressing Stop/Exit restores your
previous default mic.

### Building the .exe yourself
The exe is built by GitHub Actions on a Windows runner
(`.github/workflows/build-windows.yml`): repo → **Actions** →
**Build MuteNoise.exe (Windows)** → **Run workflow**, then download
`MuteNoise-Setup.exe` + portable `MuteNoise.exe` from the run's
Artifacts. Pushing a version tag (e.g. `v1.0.0`) also attaches both
to a GitHub Release.
Or run **`build_exe.bat`** on a Windows PC to build
`dist\MuteNoise.exe` locally (PyInstaller). The installer bundles
VB-CABLE (fetched at build time from VB-Audio's official site by
`fetch_vbcable.py`, SHA-256 verified — driver binaries are not
stored in this repo). The portable exe alone still needs VB-CABLE
installed on the PC (the installer puts it there).

## Troubleshooting / সমস্যা হলে

- **Old app delete hocche na / cannot delete MuteNoise.exe:** the app
  is still running hidden in the system tray (bottom-right, near the
  clock), which locks the file. **Right-click the MuteNoise tray
  icon → Exit**, then delete/uninstall. Bangla: niche tray icon-e
  right-click kore **Exit** dao, tarpor delete koro. The installer
  and uninstaller also stop a running MuteNoise automatically and
  remove the Windows auto-start entry.
- **Uninstall / completely remove:** uninstalling removes the app
  and the auto-start entry, but deliberately keeps your settings
  in `%APPDATA%\MuteNoise\` so a reinstall/update remembers your
  mic. For a completely clean removal, delete that folder (and
  `%TEMP%\MuteNoise-update\`, where downloaded updates are kept)
  by hand after uninstalling. VB-CABLE is a separate driver —
  uninstall it separately from Windows Settings if you want it gone.
- **SmartScreen warning:** see Option A above — **More info →
  Run anyway** (unsigned free app; signing certificate is a future,
  paid step).

- **Call-e voice jay na / majhe majhe ektu jay:** MuteNoise-e Output
  **CABLE Input** ar call app-e (Messenger/Zoom/Discord) mic
  **CABLE Output** thakte hobe — ulta hole voice jabe na. Strength
  slider 100 rakho, kotha bolar somoy niche level meter norche kina
  dekho. Meter na norle mic select vul (Advanced-e Hands-Free mic dao).
  / Voice not reaching the call: output must be CABLE Input here and
  microphone Mute Noise Microphone (CABLE Output) in the call app; watch the level meter.

- **CABLE Input দেখা যাচ্ছে না:** VB-CABLE install করে PC restart দাও,
  তারপর MuteNoise-এ **Advanced / Bistarito** খুলে **Refresh** চাপ দাও।
- **Voice robot-এর মতো শোনাচ্ছে:** Strength slider কমিয়ে ৬০–৭৫% করে দাও।
- **Bluetooth mic quality খারাপ:** Hands-Free mode-এ quality এমনিতেই কম।
  Noise কমবে, কিন্তু voice studio-quality হবে না।
- **নিজের clean voice শুনতে চাও:** **Advanced / Bistarito**-তে Output হিসেবে headphone select করে
  Start দাও (speaker ব্যবহার করলে echo হবে)।
- **"Python paoa jay nai" / Microsoft Store khule jay:** python.org theke
  **64-bit** Python install koro, "Add python.exe to PATH" tick diye,
  tarpor `setup.bat` abar chalao. (32-bit Python-e `rnnoise.dll` cholbe na.)
- **Mic list-e ek device bar bar:** MuteNoise ekhon WASAPI device-i
  dekhay, tai duplicate thakbe na. Bluetooth **Hands-Free** mic auto-select hoy; bodlate chaile **Advanced / Bistarito**.
- **Hothat jore awaj (horn, door):** Steady noise (fan, rasta) bhalo kome,
  hothat awaj puropuri katbe na — RNNoise-er limitation.

## How it works

Mic audio (any sample rate) is resampled to 48 kHz with a
band-limited (windowed-sinc) resampler, processed in 480-sample
(10 ms) frames by RNNoise, and mixed with the dry signal according
to the strength slider (75% default). The dry signal is delayed by
RNNoise's exact two-frame latency before mixing — without that,
wet+dry comb-filter into a robotic voice. The result is resampled
to the output rate and sent to VB-CABLE Input (both stereo
channels) through a ~150ms jitter buffer that absorbs Bluetooth
burst delivery and clock drift (pitch-preserving stretch, never a
pitch drop). Quiet mics are auto-boosted by a slow, VAD-gated AGC
that never pumps room noise up in pauses, a knee limiter only
touches true peaks, and 10% aligned dry voice is always kept at
full strength so speech can never be gated to silence.
A watchdog reopens the streams automatically if the mic disconnects.

## Project files

| File | What it is |
|---|---|
| `app.py` | Windows GUI (device select, slider, meters) |
| `engine.py` | Audio engine: resampling, ring buffer, auto-reconnect |
| `rnnoise.py` | RNNoise ctypes wrapper |
| `demo_offline.py` | Clean a recording offline (before/after demo) |
| `test_engine.py` | Engine + live-stream simulation tests (`python test_engine.py`) |
| `test_app_gui.py` | Headless GUI tests, mocked tkinter (`python test_app_gui.py`) |
| `setup.bat` | One-click setup (Python, libraries, VB-CABLE guide) |
| `run.bat` | Launcher (pythonw, no CMD window stays open) |
| `build_exe.bat` | Build single-file `MuteNoise.exe` |
| `build_windows.bat` | Build `rnnoise.dll` from source (only if missing) |
| `rnnoise.dll` | Prebuilt RNNoise library (Windows x64) |
| `rnnoise-src/` | RNNoise source (Xiph.Org, BSD license) |

## License & credits

- **MuteNoise** code: MIT License — see `LICENSE`.
- **RNNoise** © Jean-Marc Valin / Xiph.Org Foundation and contributors,
  BSD-style license — see `rnnoise-src/COPYING`. The bundled
  `rnnoise.dll` was cross-compiled from that source.
- **VB-CABLE** is developed by **VB-Audio** — official website
  **www.vb-cable.com**. It is distributed under a **donationware**
  model: if you find it useful, please support VB-Audio through
  donations or licensing on their website. With VB-Audio's
  permission, MuteNoise's installer bundles VB-CABLE and installs
  it silently if missing (credit also shown in the installer info
  page and the app's Donate dialog). Driver binaries are fetched
  from VB-Audio at build time, not stored in this repo.

## Roadmap

- [ ] System tray + start with Windows
- [ ] Echo cancellation
- [ ] Speaker-side noise removal (clean what you hear)
- [ ] DeepFilterNet "Quality Mode" for stronger PCs
- [ ] Own virtual mic driver (no VB-CABLE needed)

---

Made in Bangladesh 🇧🇩 — for every old laptop that NVIDIA forgot.

> **Note:** Binary files (`rnnoise.dll`, `logo.png`, `banner.png`, demo MP3s) are not stored in this Git repository. Use the distributed ZIP (`mutenoise-prototype.zip`) for the ready-to-run package, or build `rnnoise.dll` from source with `build_windows.bat`.


## Donate / সাহায্য করো

MuteNoise is free and open source. If it helps you:

- **Bangladesh:** press **Donate** in the app → **Pay With MFS** →
  scan the Bangla QR with bKash/Nagad/Rocket/bank app.
- **Worldwide:** press **Donate** → **Pay With Crypto** → scan the
  Binance QR.
- Or via [GitHub Sponsors](https://github.com/sponsors/Saifbro01).

Donations are verified manually only — the app never auto-verifies.
Maintainers: donation QR files are `donate-mfs-qr.jpg` /
`donate-crypto-qr.jpg`, configured in the `DONATE` dict in `app.py`.

