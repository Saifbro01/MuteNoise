# MuteNoise — Promotion Package (drafts only, nothing posted)

GitHub: https://github.com/Saifbro01/MuteNoise
Tagline: Mic noise off. Voice clear. — যেকোনো Windows PC-তে, GPU ছাড়াই।

## Facebook post — Banglish (short)
Call-e fan, rasta, pasher manush er awaj jay? 🎙️
Ami banaisi **MuteNoise** — free app, live mic noise komiye clean voice pathay Zoom/Discord/Meet-e. NVIDIA Broadcast er moto, kintu RTX GPU lage na, purano laptop-eo chole!
Open source 👉 https://github.com/Saifbro01/MuteNoise
Star diye pashe thako ⭐

## Facebook post — Bangla (long)
🎙️ অনলাইন ক্লাস বা কল-এ ফ্যানের শব্দ, রাস্তার আওয়াজ, পাশের মানুষের কথা — সবই অপর পাশে চলে যায়?

আমি নিজের এই সমস্যার জন্য বানিয়েছি **MuteNoise**।
এটা লাইভ তোমার মাইকের background noise কমিয়ে শুধু পরিষ্কার voice পাঠায় — Zoom, Discord, Google Meet, Messenger সব জায়গায়।

✅ সম্পূর্ণ ফ্রি ও Open Source
✅ RTX GPU লাগে না — পুরানো/সাধারণ Windows laptop-এও চলে
✅ Bluetooth earbuds, headset, যেকোনো mic
✅ Voice PC-র বাইরে যায় না, সব offline
✅ Bangla + English interface

আমি নিজে AirPods দিয়ে টেস্ট করেছি — কাজ করছে সুপার! 🔥
Demo (before/after) আর download: https://github.com/Saifbro01/MuteNoise

ভালো লাগলে GitHub-এ একটা ⭐ Star দিও, আর বন্ধুদের share করো যাদের call-এ noise সমস্যা।

#MuteNoise #OpenSource #Bangladesh #Windows #NoiseCancellation

## Facebook post — English (short)
Fan noise, traffic, people talking — all going through your mic on calls? 🎙️
I built **MuteNoise**: free, open-source live mic noise suppression for every Windows PC. Like NVIDIA Broadcast, but no RTX GPU needed — runs on old laptops too.
👉 https://github.com/Saifbro01/MuteNoise
A ⭐ star helps a lot!

## Facebook post — English (long)
🎙️ Tired of fan noise, traffic and background chatter leaking into your Zoom/Discord calls?

I built **MuteNoise** to fix my own problem. It removes background noise from your microphone in real time, so the other side hears only your voice.

✅ Free & open source (MIT)
✅ No RTX GPU — lightweight RNNoise AI on CPU, runs on old laptops
✅ Works with Bluetooth earbuds, headsets, any mic (16/44.1/48 kHz auto-resampled)
✅ Strength slider, bypass, level meters, auto-reconnect
✅ Fully offline — your voice never leaves your PC
✅ Bangla + English UI

Tested live on my own laptop with AirPods — works great.
Demo before/after + download: https://github.com/Saifbro01/MuteNoise

If it helps you, a GitHub ⭐ and a share mean the world.

#MuteNoise #OpenSource #Windows #NoiseSuppression #RNNoise

## WhatsApp / Telegram / Discord (short)
🎙️ Call-e background noise jay? MuteNoise try koro — free Windows app, live mic noise komay, RTX GPU lage na, purano laptop-eo chole. Open source: https://github.com/Saifbro01/MuteNoise ⭐

## Product Hunt draft
Name: MuteNoise
Tagline: Mic noise off. Voice clear — for every Windows PC, no RTX needed
Description: MuteNoise is a free, open-source Windows app that removes background noise (fan, traffic, nearby voices) from your microphone in real time using the lightweight RNNoise AI model on CPU. Like NVIDIA Broadcast, but for any PC — even old laptops. Works with Bluetooth earbuds and any mic, routes clean voice via a virtual mic to Zoom/Discord/Meet/Messenger. Fully offline, Bangla+English UI, strength slider, bypass, auto-reconnect.
First comment: Hi! I built MuteNoise because my Bluetooth earbuds picked up everything around me on calls, and NVIDIA Broadcast doesn't run on my old laptop. Tested live — noise between words dropped ~25 dB in our demo. Would love feedback!

## Reddit r/opensource draft
Title: I built MuteNoise — free/open-source live mic noise suppression for any Windows PC (no RTX GPU)
Body: NVIDIA Broadcast needs an RTX card; Krisp is subscription. My old laptop (i7-2620M, Intel HD 3000) couldn't run either well, so I built MuteNoise: RNNoise on CPU + VB-CABLE virtual mic, ~10ms delay, ~5% of one core. Works with Bluetooth earbuds (auto-resamples 16/44.1/48kHz), strength slider, bypass, auto-reconnect, fully offline. MIT licensed. Tested live on my laptop. Feedback/PRs welcome: https://github.com/Saifbro01/MuteNoise

## GitHub polish suggestions
- Description: "Lightweight live mic noise suppression for every Windows PC — no RTX GPU needed. Free & open source."
- Topics: noise-suppression, rnnoise, windows, microphone, audio, python, open-source, noise-cancellation, virtual-microphone, bangladesh
- Website: (none yet)
- Banner: README references banner.png but binary files could not be pushed via snapshot connector — upload banner.png/logo.png/demo mp3s via GitHub web UI (Add file → Upload files) or attach to Release v1.0. Until then banner won't render.
- Pin repo on profile, add social preview image (Settings → Social preview → upload mutenoise-poster.png)

## Release notes draft — v1.0
# MuteNoise v1.0 🎙️
First public release — tested live on a real laptop with AirPods Pro 3 Hands-Free mic.
- Real-time RNNoise noise suppression (~10 ms, CPU only)
- Any mic: Bluetooth 16kHz / 44.1kHz / 48kHz auto-resample
- Strength slider + bypass, input/output meters, voice detection
- Auto-reconnect on Bluetooth drop, remembers settings
- Bangla + English UI, friendly errors, setup.bat one-click install
- Includes rnnoise.dll (Windows x64), demo before/after mp3
Download mutenoise-prototype.zip, run setup.bat, then run.bat. VB-CABLE required (free, guided in setup).

## SmartScreen note (add to posts)
Windows warning ashle bhoy paiyo na — MuteNoise free open-source, code-signing certificate ekhono kena hoy nai tai "Windows protected your PC" dekhate pare. **More info > Run anyway** chap dilei cholbe. / If Windows SmartScreen warns, click **More info > Run anyway** — MuteNoise is unsigned (signing certificate costs money, future step). Download only from official GitHub: https://github.com/Saifbro01/MuteNoise
Old app delete na hole: tray icon right-click > Exit, tarpor delete.
