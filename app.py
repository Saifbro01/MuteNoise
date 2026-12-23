"""MuteNoise - live mic noise suppression for any Windows PC.

Mic -> RNNoise (AI) -> VB-CABLE Input (virtual mic).
Zoom/Discord/Meet-e mic hishebe "CABLE Output" select korte hobe.
Run: python app.py   (age README poro / read README first)
"""
import base64
import io
import math
import os
import queue
import re
import sys
import threading
import webbrowser
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import pystray
    from PIL import Image, ImageDraw, ImageTk
except Exception:  # tray optional: app still works without it
    pystray = None
    Image = ImageDraw = ImageTk = None

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - shown to user in GUI
    sd = None

try:
    from engine import (LiveEngine, load_settings, match_device,
                        process_recording, save_settings)
    _ENGINE_ERROR = None
except Exception as _e:  # e.g. numpy missing: show a dialog, not a traceback
    LiveEngine = load_settings = match_device = save_settings = None
    process_recording = None
    _ENGINE_ERROR = _e


try:
    from donate_assets import CRYPTO_QR_B64, LOGO_PNG_B64, MFS_QR_B64
except Exception:  # old checkout without embedded assets: file fallback
    CRYPTO_QR_B64 = LOGO_PNG_B64 = MFS_QR_B64 = None

try:
    from updater import (APP_VERSION, check_update_status,
                         download_update, launch_installer)
except Exception:  # update check is optional, never block the app
    APP_VERSION = "1.8.0"
    check_update_status = download_update = launch_installer = None

try:
    from rnnoise import RNNoise
except Exception:
    RNNoise = None

try:
    from default_mic import activate_default_mic, restore_default_mic
except Exception:  # default-mic switching is best-effort, never block
    activate_default_mic = restore_default_mic = None

# ---------------------------------------------------------------- donate
# Donation destination - edit here. Bangladesh: Bangla QR (bKash/Nagad/
# Rocket/bank via MFS). World: Binance crypto QR. Manual verification
# only - the app never auto-verifies a donation.
DONATE = {
    "sponsors_url": "https://github.com/sponsors/Saifbro01",
    "mfs_qr": "donate-mfs-qr.jpg",
    "crypto_qr": "donate-crypto-qr.jpg",
}
# Embedded REAL QRs (base64 in donate_assets.py) come first: the exe
# build has no QR files in the repo, and a placeholder QR is useless.
DONATE_B64 = {"mfs_qr": MFS_QR_B64, "crypto_qr": CRYPTO_QR_B64}

STRINGS = {
    "bn": {
        "subtitle": "মাইকের নয়েজ কমাও, পরিষ্কার ভয়েস পাঠাও",
        "start": "চালু করো", "stop": "বন্ধ করো",
        "status_off": "মাইক্রোফোন বেছে নিলেই অটো চালু হবে।",
        "status_stopped": "বন্ধ আছে। আবার চালু না করলে পেছনেও চলবে না।",
        "status_auto": "অটো-স্টার্ট হচ্ছে...",
        "status_running": "চলছে! 'Mute Noise Microphone' এখন উইন্ডোজের ডিফল্ট মাইক — সব অ্যাপে অটো ব্যবহার হবে।",
        "status_running_manual": "চলছে! কল অ্যাপে মাইক হিসেবে 'Mute Noise Microphone' বেছে নাও (CABLE Output)।",
        "status_waiting": "অপেক্ষা করছে — কোনো অ্যাপ 'Mute Noise Microphone' ব্যবহার করলেই আসল মাইক চালু হবে। এখন মাইক বন্ধ।",
        "mic_on_demand": "মাইক শুধু দরকার হলেই চালু হবে (কল অ্যাপ ব্যবহার করলে)",
        "auto_fail": "অটো চালু হলো না। মাইক কানেক্ট করে আবার বেছে নাও।",
        "strength": "নয়েজ কমানোর লেভেল:",
        "strength_hint": "৭৫% স্বাভাবিক ভয়েসের জন্য। শব্দ বেশি হলে বাড়াও, রোবটের মতো শোনালে কমাও।",
        "advanced": "বিস্তারিত",
        "mic_label": "মাইক্রোফোন বেছে নাও:",
        "virtual_mic": "ডিফল্ট মাইক হবে: Mute Noise Microphone (CABLE Output)",
        "refresh": "হালনাগাদ",
        "bypass": "বাইপাস (নয়েজ কমানো বন্ধ, আসল ভয়েস যাবে)",
        "win_startup": "উইন্ডোজ চালু হলে অটো চালাও",
        "tray_close": "বন্ধের বোতামে ট্রেতে লুকাবে (চলতে থাকবে)",
        "mic_level": "মাইকের মাত্রা (আসল):",
        "out_level": "পরিষ্কার ভয়েসের মাত্রা:",
        "vad": "ভয়েস ধরা পড়ছে: ", "vad_yes": "হ্যাঁ", "vad_no": "না",
        "donate": "সাহায্য করো",
        "donate_title": "MuteNoise-কে সাহায্য করো",
        "donate_text": "MuteNoise ফ্রি ও ওপেন সোর্স। ভালো লাগলে যেকোনো পরিমাণ সাহায্য করতে পারো — ধন্যবাদ!",
        "pay_mfs": "এমএফএস দিয়ে দাও (বাংলাদেশ)",
        "pay_crypto": "ক্রিপ্টো দিয়ে দাও (বিশ্ব)",
        "donate_note": "QR স্ক্যান করে পেমেন্ট করো। যাচাই ম্যানুয়ালি হয়, অটো-ভেরিফাই হয় না।",
        "sponsors": "গিটহাব স্পনসরস",
        "close": "বন্ধ করো",
        "no_device": "মাইক্রোফোন পাওয়া যায়নি। মাইক কানেক্ট করে হালনাগাদ চাপ দাও।",
        "no_cable": "ভার্চুয়াল মাইক পাওয়া যায়নি — ভিবি-কেবল ইনস্টল করে পিসি রিস্টার্ট দাও।",
        "win_on": "উইন্ডোজ চালু হলে অটো খুলবে।",
        "win_off": "উইন্ডোজ অটো চালু বন্ধ।",
        "win_fail": "উইন্ডোজ অটো চালু সেট হলো না।",
        "check_update": "আপডেট দেখো",
        "dark_mode": "🌙 ডার্ক", "light_mode": "☀ লাইট",
        "update_available": "নতুন আপডেট v{v} — আপডেট করো",
        "up_to_date": "তুমি সর্বশেষ ভার্সনেই আছো (v{v})।",
        "update_fail": "আপডেট দেখা গেল না। ইন্টারনেট চেক করে আবার চেষ্টা করো।",
        "update_title": "MuteNoise আপডেট",
        "update_heading": "MuteNoise v{v} এসে গেছে!",
        "update_current": "তুমি এখন v{v} ব্যবহার করছো।",
        "whats_new": "আপডেটে যা আছে:",
        "update_notes_fallback": "নতুন ভার্সনে উন্নতি আর বাগ ফিক্স আছে।",
        "update_now": "এখনই আপডেট করো",
        "skip_update": "বাদ দাও",
        "update_downloading": "আপডেট ডাউনলোড হচ্ছে… {pct}%",
        "update_installing": "ডাউনলোড শেষ! ইনস্টল হচ্ছে, অ্যাপ আবার খুলবে…",
        "update_download_fail": "ডাউনলোড হলো না। ইন্টারনেট চেক করে আবার চেষ্টা করো।",
        "noise_test": "🎙 নয়েজ টেস্ট",
        "test_title": "নয়েজ টেস্ট",
        "test_hint": "৫ সেকেন্ড রেকর্ড করো — কথা বলো, আশেপাশে নয়েজ থাকলেও চলবে। তারপর আগের আর পরিষ্কারটা শুনে তুলনা করো।",
        "test_record": "● ৫ সেকেন্ড রেকর্ড করো",
        "test_recording": "রেকর্ড হচ্ছে… {s}",
        "test_processing": "পরিষ্কার করা হচ্ছে…",
        "test_done": "হয়ে গেছে! দুটোই শুনে দেখো।",
        "test_play_before": "▶ আগেরটা (আসল মাইক)",
        "test_play_after": "▶ পরিষ্কারটা (MuteNoise)",
        "test_fail": "রেকর্ড হলো না। মাইক কানেক্ট আছে কিনা দেখে আবার চেষ্টা করো।",
    },
    "en": {
        "subtitle": "Remove mic noise, send clean voice",
        "start": "Start", "stop": "Stop",
        "status_off": "Select your microphone - it starts automatically.",
        "status_stopped": "Off. It will not run in the background until you press Start again.",
        "status_auto": "Auto-starting...",
        "status_running": "Running! 'Mute Noise Microphone' is now the Windows default mic - every app uses it automatically.",
        "status_running_manual": "Running! In your call app select 'Mute Noise Microphone' (CABLE Output) as the mic.",
        "status_waiting": "Waiting - your real mic stays OFF until an app uses 'Mute Noise Microphone'. It turns on automatically then.",
        "mic_on_demand": "Mic only on when needed (when a call app uses it)",
        "auto_fail": "Auto-start failed. Connect your mic and select it again.",
        "strength": "Noise suppression strength:",
        "strength_hint": "75% keeps your voice natural. Raise it for more noise removal, lower it if you sound robotic.",
        "advanced": "Advanced",
        "mic_label": "Select microphone:",
        "virtual_mic": "Becomes default mic: Mute Noise Microphone (CABLE Output)",
        "refresh": "Refresh",
        "bypass": "Bypass (suppression off, raw voice passes through)",
        "win_startup": "Start automatically with Windows (opens at PC boot)",
        "tray_close": "Close button minimizes to tray (keeps running in background)",
        "mic_level": "Mic level (raw):",
        "out_level": "Clean voice level (output):",
        "vad": "Voice detected: ", "vad_yes": "Yes", "vad_no": "No",
        "donate": "Donate",
        "donate_title": "Support MuteNoise",
        "donate_text": "MuteNoise is free and open source. If it helps you, any donation is welcome — thank you!",
        "pay_mfs": "Pay With MFS (Bangladesh)",
        "pay_crypto": "Pay With Crypto (worldwide)",
        "donate_note": "Scan the QR to pay. Verification is manual only, never automatic.",
        "sponsors": "GitHub Sponsors",
        "close": "Close",
        "no_device": "No microphone found. Connect a mic and press Refresh.",
        "no_cable": "CABLE Input not found — install VB-CABLE and restart the PC (see setup.bat).",
        "win_on": "MuteNoise will open automatically at Windows startup.",
        "win_off": "Windows auto-start off.",
        "win_fail": "Could not set Windows startup (Windows only).",
        "check_update": "Check for updates",
        "dark_mode": "🌙 Dark", "light_mode": "☀ Light",
        "update_available": "Update v{v} available — Update now",
        "up_to_date": "You are on the latest version (v{v}).",
        "update_fail": "Could not check for updates. Check your internet and try again.",
        "update_title": "MuteNoise Update",
        "update_heading": "MuteNoise v{v} is available!",
        "update_current": "You are on v{v} now.",
        "whats_new": "What's new:",
        "update_notes_fallback": "Improvements and bug fixes in this version.",
        "update_now": "Update now",
        "skip_update": "Skip",
        "update_downloading": "Downloading update… {pct}%",
        "update_installing": "Downloaded! Installing — the app will reopen…",
        "update_download_fail": "Download failed. Check your internet and try again.",
        "noise_test": "🎙 Noise test",
        "test_title": "Noise test",
        "test_hint": "Record 5 seconds - talk normally, background noise is fine. Then listen to before vs cleaned and compare.",
        "test_record": "● Record 5 seconds",
        "test_recording": "Recording… {s}",
        "test_processing": "Cleaning…",
        "test_done": "Done! Listen to both and compare.",
        "test_play_before": "▶ Before (raw mic)",
        "test_play_after": "▶ After (MuteNoise)",
        "test_fail": "Recording failed. Check your mic is connected and try again.",
    },
}



THEMES = {
    "light": {"bg": "#f2f4f6", "panel": "#ffffff", "fg": "#14181d",
              "muted": "#5f6b76", "button": "#e4e9ed",
              "button_active": "#d3dce2", "canvas": "#e8f3ec",
              "wave": "#1a9e4b", "wave2": "#7fd6a4", "strand": "#e07b39",
              "green": "#157a39", "red": "#c0392b", "orange": "#a85b00",
              "border": "#c3ced6", "select_bg": "#cfe3d6",
              "select_fg": "#14181d", "disabled": "#8a959e"},
    "dark": {"bg": "#0f141a", "panel": "#1a222c", "fg": "#e8eef2",
             "muted": "#9fb0bd", "button": "#24303c",
             "button_active": "#2f3f4f", "canvas": "#122019",
             "wave": "#2ee06f", "wave2": "#8ff0b3", "strand": "#ff9a4d",
             "green": "#2ee06f", "red": "#ff7b72", "orange": "#ffb86b",
             "border": "#33424f", "select_bg": "#1f4d33",
             "select_fg": "#e8eef2", "disabled": "#647684"},
}


def clean_device_name(name):
    r"""Human-readable device name for display (raw name kept for matching).

    Bluetooth drivers report names like:
      Headset (@System32\drivers\bthhfenum.sys,#2;%1 Hands Audio%0 ;(BT SPEAKER))
    Show instead: Headset (Bluetooth Hands-Free)
    """
    raw = str(name or "").strip()
    if not raw:
        return raw
    low = raw.lower()
    if "bthhfenum" in low or "bt speaker" in low or "bthenum" in low:
        prefix = raw.split("(")[0].strip() or "Headset"
        return f"{prefix} (Bluetooth Hands-Free)"
    cleaned = re.sub(r"@[^()]*?\.sys[^()]*", "", raw)
    cleaned = re.sub(r"[%#]\d+", "", cleaned)
    cleaned = cleaned.replace(";", " ")
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ()-")
    # Re-close a dangling parenthesis left by truncation
    if cleaned.count("(") > cleaned.count(")"):
        cleaned += ")"
    return cleaned or raw


VIRTUAL_MARKERS = ("cable", "vb-audio", "virtual", "voicemeeter",
                   "steam streaming", "nvidia broadcast", "obs virtual")


def is_virtual_device(name):
    low = str(name or "").lower()
    return any(m in low for m in VIRTUAL_MARKERS)


def list_devices(kind):
    """[(index, name)] for input/output devices.

    Windows lists every device once per host API (MME, DirectSound,
    WASAPI, WDM-KS) with truncated names on MME, which is confusing and
    the non-WASAPI entries have worse latency/sample-rate behaviour.
    Prefer WASAPI devices when present; fall back to everything.
    """
    if sd is None:
        return []
    try:
        devices = sd.query_devices()
    except Exception:
        return []
    wasapi = set()
    try:
        for i, api in enumerate(sd.query_hostapis()):
            if "wasapi" in str(api.get("name", "")).lower():
                wasapi.add(i)
    except Exception:
        pass
    key = "max_input_channels" if kind == "in" else "max_output_channels"
    all_devs, wasapi_devs = [], []
    for i, d in enumerate(devices):
        try:
            if d[key] > 0:
                all_devs.append((i, str(d["name"])))
                if d.get("hostapi") in wasapi:
                    wasapi_devs.append((i, str(d["name"])))
        except Exception:
            continue
    if kind == "in":
        # Real microphones only: never show virtual/cable devices.
        all_devs = [(i, n) for i, n in all_devs
                    if not is_virtual_device(n)]
        wasapi_devs = [(i, n) for i, n in wasapi_devs
                       if not is_virtual_device(n)]
    if not wasapi_devs:
        return all_devs
    # WASAPI first, but keep devices that only exist on another host
    # API (some USB/Bluetooth drivers): a missing mic is worse than a
    # slightly longer list. Skip near-duplicates of WASAPI entries.
    merged = list(wasapi_devs)
    wasapi_names = [n.lower() for _i, n in wasapi_devs]
    for idx, name in all_devs:
        low = name.lower()
        if any(low in w or w in low for w in wasapi_names):
            continue
        merged.append((idx, name))
    return merged


def friendly_error(e, lang="en"):
    msg = str(e)
    low = msg.lower()
    if "winerror 193" in low or "not a valid win32" in low or \
            "64-bit" in low and "rnnoise" in low:
        return ("Python 32-bit, kintu rnnoise.dll 64-bit - tai cholche na.\n"
                "python.org theke 64-bit Python install kore setup.bat "
                "abar chalao.\n\nPython is 32-bit but rnnoise.dll is "
                "64-bit. Install 64-bit Python and run setup.bat again.")
    if "rnnoise" in low and ("not found" in low or "paoa jay nai" in low
                             or "load hoilo na" in low):
        return ("rnnoise.dll paoa jay nai / load hocche na.\n"
                "setup.bat chalao, tarpor abar try koro.\n\n"
                "rnnoise.dll not found or failed to load. Run setup.bat, "
                "then try again.")
    if "invalid device" in low or "device unavailable" in low or "-9996" in low:
        return ("Mic ba output device paoa jacche na. Airbuds connect ache kina "
                "check koro, Refresh chap dao, abar select koro.\n\n"
                "Device unavailable. Check the mic is connected, press "
                "Refresh and select again.")
    if "invalid sample rate" in low or "-9997" in low:
        return ("Device-er sample rate support hocche na. Windows Sound "
                "settings-e mic format 48000 Hz ba 44100 Hz kore dao.\n\n"
                "Unsupported sample rate. Set the mic format to 48000 Hz "
                "or 44100 Hz in Windows Sound settings.")
    if "cable" in low:
        return ("VB-CABLE paoa jacche na. setup.bat chaliye VB-CABLE install "
                "koro, PC restart dao.\n\nVB-CABLE not found. Run setup.bat, "
                "install VB-CABLE and restart the PC.")
    if "portaudio" in low or "no default" in low:
        return ("Windows audio device paoa jacche na. Mic/headphone connect "
                "kore Refresh chap dao.\n\nNo audio device found. Connect "
                "a mic/headphone and press Refresh.")
    if lang == "bn":
        return (f"সমস্যা হয়েছে:\n{msg}\n\n"
                "মাইক্রোফোন আবার বেছে নাও, তারপর আবার চেষ্টা করো।")
    return (f"Something went wrong:\n{msg}\n\n"
            "Select your microphone again, then try again.")


class App(tk.Tk):
    def __init__(self, background=False):
        super().__init__()
        self.title("MuteNoise - Mic Noise Suppression")
        self._window_icon = None
        self._set_window_icon()
        self.geometry("440x530")
        self.minsize(420, 510)
        self._status_q = queue.Queue()
        self._cmd_q = queue.Queue()
        self._background = background
        self.tray_icon = None
        self._tick_id = None
        self._closed = False
        self._message_win = None
        self.donate_win = None
        # Theme first, before any widget exists: no white flash and
        # even the missing-library screen follows dark/light.
        try:
            self.settings = load_settings()
        except Exception:
            self.settings = {}
        self.theme = self.settings.get("theme", "light")
        if self.theme not in THEMES:
            self.theme = "light"
        self._apply_option_defaults()
        try:
            self.config(bg=THEMES[self.theme]["bg"])
        except Exception:
            pass
        self._apply_titlebar(self)
        if _ENGINE_ERROR is not None:
            t = THEMES[self.theme]
            tk.Label(self, text="MuteNoise", bg=t["bg"], fg=t["fg"],
                     font=("Segoe UI", 18, "bold")).pack(pady=20)
            tk.Label(self, wraplength=420, justify="left", bg=t["bg"],
                     fg=t["red"], text=(
                "Library paoa jay nai. setup.bat chalao, tarpor abar try "
                "koro.\n\nMissing library - run setup.bat first.\n\n"
                f"Details: {_ENGINE_ERROR}")).pack(padx=20)
            return
        self.engine = LiveEngine(on_status=self._engine_status)
        self.running = False
        self.advanced_open = False
        # True after first Start (saved): relaunch auto-starts with the
        # same mic/output/strength, no selecting again. Stop clears it.
        self._autostart = bool(self.settings.get("autostart"))
        self.lang = self.settings.get("language", "en")
        if self.lang not in STRINGS:
            self.lang = "en"
        self._anim_phase = 0.0
        self._anim_id = None
        pad = {"padx": 14, "pady": 5}

        # ---- Simple view (default): just Start, status, strength ----
        # Mic (Hands-Free headset preferred) and output (CABLE Input)
        # are auto-detected in _refresh(); manual device choice, bypass
        # and meters live behind the Advanced toggle below.
        self.title_label = tk.Label(
            self, text="MuteNoise", font=("Segoe UI", 20, "bold"))
        self.title_label.pack(pady=(14, 0))
        self.subtitle_label = tk.Label(self, text="")
        self.subtitle_label.pack()
        self.version_label = tk.Label(
            self, text=f"v{APP_VERSION}",
            font=("Segoe UI", 8))
        self.version_label.pack()
        # Animated header: gentle sound-wave bars + a sweeping strand.
        # Redrawn ~16x/sec on a small canvas - negligible CPU, and the
        # bars grow with the live clean-voice level while running.
        self.wave_canvas = tk.Canvas(
            self, height=54, highlightthickness=0, bd=0)
        self.wave_canvas.pack(fill="x", padx=14, pady=(8, 2))
        # Hidden until a newer GitHub Release is found.
        self._update_info = None
        self._update_q = queue.Queue()
        self._update_dialog = None
        self._update_downloading = False
        self._pending_update_dialog = False
        self.update_btn = tk.Button(
            self, text="", font=("Segoe UI", 10, "bold"),
            bg="#1565c0", fg="white", activebackground="#0d47a1",
            activeforeground="white", command=self._open_update)

        self.start_btn = tk.Button(
            self, text="Start", width=18, height=2,
            font=("Segoe UI", 16, "bold"), bg="#1a9e4b", fg="white",
            activebackground="#157a39", activeforeground="white",
            command=self._start_stop)
        self.start_btn.pack(pady=(16, 6))

        self.status = tk.Label(self, text="",
                               wraplength=400, justify="center")
        self.status._mn_role = "muted"
        self.status.pack(padx=14, pady=4)
        self.device_info = tk.Label(self, text="",
                                    font=("Segoe UI", 9),
                                    wraplength=400, justify="center")
        self.device_info.pack(padx=14, pady=2)
        self.mic_label_w = tk.Label(self, text="")
        self.mic_label_w.pack(anchor="w", **pad)
        self.in_box = ttk.Combobox(self, state="readonly")
        self.in_box.pack(fill="x", **pad)
        self.in_box.bind("<<ComboboxSelected>>", self._on_mic_selected)

        self.strength_label = tk.Label(self, text="")
        self.strength_label.pack(anchor="w", **pad)
        self.strength_var = tk.DoubleVar(value=float(self.settings["strength"]))
        scale = tk.Scale(self, from_=0, to=100, orient="horizontal",
                         variable=self.strength_var,
                         command=lambda _v: self._apply(save=False))
        scale.pack(fill="x", **pad)
        # Save once when the slider is released, not on every tick.
        scale.bind("<ButtonRelease-1>", lambda _e: self._save())
        self.hint_label = tk.Label(self, text="")
        self.hint_label.pack(anchor="w", **pad)
        self.simple_meter = ttk.Progressbar(self, maximum=100)
        self.simple_meter.pack(fill="x", padx=14, pady=(2, 6))
        self._test_win = None
        self._test_before = None
        self._test_after = None
        self._test_recording = False
        self.test_btn = tk.Button(self, text="",
                                  command=self._open_noise_test)
        self.test_btn.pack(padx=14, pady=(0, 2))

        bottom = tk.Frame(self)
        bottom.pack(side="bottom", fill="x", padx=14, pady=10)
        self.donate_btn = tk.Button(
            bottom, text="", font=("Segoe UI", 11, "bold"),
            bg="#e91e63", fg="white", activebackground="#c2185b",
            activeforeground="white", command=self._open_donate)
        self.donate_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.check_update_btn = tk.Button(
            bottom, text="", command=lambda: self._check_update(manual=True))
        self.check_update_btn.pack(side="left", padx=(0, 6))
        self.theme_btn = tk.Button(bottom, text="", width=9,
                                   command=self._toggle_theme)
        self.theme_btn.pack(side="right", padx=(6, 0))
        self.lang_btn = tk.Button(bottom, text="", width=10,
                                  command=self._toggle_language)
        self.lang_btn.pack(side="right")

        self.advanced_btn = tk.Button(
            self, text="Advanced / Bistarito +", relief="flat",
            command=self._toggle_advanced)
        self.advanced_btn.pack(pady=(8, 4))

        # ---- Advanced view (hidden until toggled) ----
        adv = tk.Frame(self)
        self.advanced_frame = adv

        self.refresh_btn = tk.Button(adv, text="Refresh", command=self._refresh)
        self.refresh_btn.pack(pady=6)

        self.bypass_var = tk.BooleanVar(value=bool(self.settings["bypass"]))
        self.bypass_cb = tk.Checkbutton(
            adv, text="",
            variable=self.bypass_var,
            command=lambda: self._apply(save=True))
        self.bypass_cb.pack(anchor="w", **pad)

        self.win_startup_var = tk.BooleanVar(
            value=bool(self.settings.get("windows_startup")))
        self.win_cb = tk.Checkbutton(
            adv, text="",
            variable=self.win_startup_var,
            command=self._on_windows_startup_toggle)
        self.win_cb.pack(anchor="w", **pad)

        self.tray_var = tk.BooleanVar(
            value=bool(self.settings.get("minimize_to_tray", True)))
        self.tray_cb = tk.Checkbutton(
            adv, text="",
            variable=self.tray_var,
            command=lambda: self._save())
        self.tray_cb.pack(anchor="w", **pad)

        self.on_demand_var = tk.BooleanVar(
            value=bool(self.settings.get("mic_on_demand", True)))
        self.on_demand_cb = tk.Checkbutton(
            adv, text="",
            variable=self.on_demand_var,
            command=self._on_demand_toggle)
        self.on_demand_cb.pack(anchor="w", **pad)

        self.mic_level_label = tk.Label(adv, text="")
        self.mic_level_label.pack(anchor="w", **pad)
        self.in_meter = ttk.Progressbar(adv, maximum=100)
        self.in_meter.pack(fill="x", **pad)
        self.out_level_label = tk.Label(adv, text="")
        self.out_level_label.pack(anchor="w", **pad)
        self.out_meter = ttk.Progressbar(adv, maximum=100)
        self.out_meter.pack(fill="x", **pad)
        self.vad_label = tk.Label(adv, text="")
        self.vad_label._mn_role = "muted"
        self.vad_label.pack(anchor="w", **pad)

        self._apply_language()
        self._apply_theme()
        self._refresh()
        self._anim_id = self.after(60, self._animate)
        if sd is None:
            self.status.config(
                text="sounddevice library nai. setup.bat chalao. / "
                     "Missing library - run setup.bat.", fg=self._fg(self.status, "red"))
            self.start_btn.config(state="disabled")
        if self.win_startup_var.get():
            self._set_windows_startup(True)  # path bodle gele fix hoye jabe
        self._start_tray()
        self._tick_id = self.after(100, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._close)
        if self._background and self._autostart:
            # Windows boot after Start: hidden in tray, engine on.
            # If user pressed Stop, _autostart is False and boot
            # launch must NOT turn it back on.
            if self.tray_icon is not None:
                self.withdraw()
        if self._autostart and sd is not None:
            self.status.config(text=self.S("status_auto"), fg=self._fg(self.status, "muted"))
            self.after(300, self._auto_start)
        # Silent update check against GitHub Releases (background
        # thread; offline failure shows nothing).
        self.after(1500, lambda: self._check_update(manual=False))

    # ------------------------------------------------------------ updates
    def _check_update(self, manual=False):
        if check_update_status is None:
            if manual:
                self._show_message("MuteNoise", self.S("update_fail"))
            return

        def work():
            info, ok = check_update_status()
            try:
                self.after(0, lambda: self._update_result(info, manual, ok))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _update_result(self, info, manual, ok=True):
        if getattr(self, "_closed", False):
            return
        if info:
            self._update_info = info
            self.update_btn.config(
                text=self.S("update_available").format(v=info["version"]))
            self.update_btn.pack(pady=(6, 0), padx=14, fill="x",
                                 after=self.version_label)
            skipped = str(self.settings.get(
                "skipped_update_version") or "")
            # Startup: pop the Skip/Update dialog unless this exact
            # version was skipped before. Manual check always shows.
            if manual or info["version"] != skipped:
                if self._window_hidden():
                    # Background/tray launch: show on next open.
                    self._pending_update_dialog = True
                else:
                    self._show_update_dialog()
        elif manual:
            self._show_message(
                "MuteNoise",
                self.S("up_to_date").format(v=APP_VERSION) if ok
                else self.S("update_fail"))

    def _window_hidden(self):
        try:
            return not self.winfo_viewable()
        except Exception:
            return False

    def _open_update(self):
        # Banner click: in-app dialog, never the GitHub website.
        self._show_update_dialog()

    def _show_update_dialog(self):
        info = self._update_info
        if not info or getattr(self, "_closed", False):
            return
        if self._update_dialog is not None:
            try:
                self._update_dialog.lift()
                self._update_dialog.focus_force()
                return
            except Exception:
                self._update_dialog = None
        t = THEMES[self.theme]
        win = tk.Toplevel(self)
        self._update_dialog = win
        win.title(self.S("update_title"))
        win.geometry("400x430")
        win.minsize(360, 380)
        try:
            win.transient(self)
        except Exception:
            pass
        win.config(bg=t["bg"])
        win.protocol("WM_DELETE_WINDOW", self._skip_update)
        tk.Label(win, text="\u2b06 " + self.S("update_heading").format(
            v=info["version"]), font=("Segoe UI", 15, "bold"),
            bg=t["bg"], fg=t["fg"]).pack(pady=(16, 2), padx=16)
        tk.Label(win, text=self.S("update_current").format(
            v=APP_VERSION), bg=t["bg"], fg=t["muted"]).pack(padx=16)
        tk.Label(win, text=self.S("whats_new"), font=(
            "Segoe UI", 10, "bold"), bg=t["bg"], fg=t["fg"],
            anchor="w").pack(fill="x", padx=16, pady=(14, 4))
        notes_frame = tk.Frame(win, bg=t["bg"])
        notes_frame.pack(fill="both", expand=True, padx=16)
        notes = tk.Text(notes_frame, wrap="word", height=9,
                        font=("Segoe UI", 10), bg=t["panel"],
                        fg=t["fg"], relief="flat", padx=10, pady=8)
        notes.pack(side="left", fill="both", expand=True)
        try:
            bar = tk.Scrollbar(notes_frame, command=notes.yview)
            bar.pack(side="right", fill="y")
            notes.config(yscrollcommand=bar.set)
        except Exception:
            pass
        notes.insert("1.0", info.get("notes")
                     or self.S("update_notes_fallback"))
        notes.config(state="disabled")
        self._update_notes = notes
        self._update_progress = ttk.Progressbar(win, maximum=100)
        self._update_status = tk.Label(
            win, text="", bg=t["bg"], fg=t["muted"], wraplength=360,
            justify="center")
        self._update_status.pack(padx=16, pady=(8, 0))
        btns = tk.Frame(win, bg=t["bg"])
        btns.pack(fill="x", padx=16, pady=14)
        self._skip_btn = tk.Button(
            btns, text=self.S("skip_update"), width=12,
            bg=t["button"], fg=t["fg"],
            activebackground=t["button_active"],
            activeforeground=t["fg"], command=self._skip_update)
        self._skip_btn.pack(side="left")
        self._update_now_btn = tk.Button(
            btns, text=self.S("update_now"),
            font=("Segoe UI", 11, "bold"), bg="#1565c0", fg="white",
            activebackground="#0d47a1", activeforeground="white",
            command=self._start_update_download)
        self._update_now_btn.pack(side="right", expand=True,
                                  fill="x", padx=(10, 0))
        self._apply_theme()
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass

    def _close_update_dialog(self):
        win, self._update_dialog = self._update_dialog, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _skip_update(self):
        if self._update_downloading:
            return  # let the download finish; no half-state
        if self._update_info:
            # Remember: never nag again for this version (a newer
            # one will still pop up; manual check still shows it).
            self.settings["skipped_update_version"] = \
                self._update_info["version"]
            self._save()
            self.update_btn.pack_forget()
        self._close_update_dialog()

    def _start_update_download(self):
        if self._update_downloading or not self._update_info:
            return
        if download_update is None or launch_installer is None:
            self._update_status.config(
                text=self.S("update_download_fail"), fg=self._fg(self._update_status, "red"))
            return
        self._update_downloading = True
        self._skip_btn.config(state="disabled")
        self._update_now_btn.config(state="disabled")
        self._update_progress.pack(fill="x", padx=16, pady=(10, 0),
                                   before=self._update_status)
        self._update_progress["value"] = 0
        self._update_status.config(
            text=self.S("update_downloading").format(pct=0))
        info = dict(self._update_info)

        def work():
            try:
                path = download_update(
                    info,
                    progress_cb=lambda d, tot: self._update_q.put(
                        ("progress", d, tot)))
                self._update_q.put(("done", path))
            except Exception as exc:
                self._update_q.put(("error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _handle_update_queue(self):
        try:
            while True:
                item = self._update_q.get_nowait()
                kind = item[0]
                if kind == "progress" and self._update_dialog:
                    _k, done, total = item
                    pct = int(done * 100 / total) if total else 0
                    self._update_progress["value"] = pct
                    self._update_status.config(
                        text=self.S("update_downloading").format(
                            pct=pct))
                elif kind == "done":
                    self._update_downloaded(item[1])
                elif kind == "error":
                    self._update_downloading = False
                    if self._update_dialog:
                        self._update_status.config(
                            text=self.S("update_download_fail"),
                            fg=self._fg(self._update_status, "red"))
                        self._skip_btn.config(state="normal")
                        self._update_now_btn.config(state="normal")
        except queue.Empty:
            pass

    def _update_downloaded(self, path):
        if self._update_dialog:
            self._update_progress["value"] = 100
            self._update_status.config(
                text=self.S("update_installing"))
        try:
            launch_installer(path)
        except Exception:
            self._update_downloading = False
            if self._update_dialog:
                self._update_status.config(
                    text=self.S("update_download_fail"), fg=self._fg(self._update_status, "red"))
                self._skip_btn.config(state="normal")
                self._update_now_btn.config(state="normal")
            return
        # Installer runs silently and relaunches MuteNoise; exit now
        # (keeping autostart settings) so it can replace the exe.
        self.after(600, self._shutdown_for_update)

    def _shutdown_for_update(self):
        self._restore_default_mic()
        self._closed = True
        srv = getattr(self, "_instance_srv", None)
        if srv is not None:
            try:
                srv.close()
            except Exception:
                pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        for attr in ("_anim_id", "_tick_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        try:
            self._save()  # autostart/windows-startup kept as-is
        except Exception:
            pass
        try:
            self.engine.stop()
        except Exception:
            pass
        self.destroy()


    def _embedded_logo(self, size=None):
        if Image is None or not LOGO_PNG_B64:
            return None
        try:
            img = Image.open(io.BytesIO(base64.b64decode(LOGO_PNG_B64)))
            img = img.convert("RGBA")
            return img.resize(size) if size else img
        except Exception:
            return None

    def _set_window_icon(self):
        # Real MuteNoise logo in title bar / taskbar (embedded, so it
        # works in the exe too - no logo file needed).
        try:
            if ImageTk is None:
                return
            img = self._embedded_logo((64, 64))
            if img is None:
                return
            self._window_icon = ImageTk.PhotoImage(img)
            self.iconphoto(True, self._window_icon)
        except Exception:
            pass

    # ------------------------------------------------------------ language
    def S(self, key):
        return STRINGS[self.lang][key]

    def _apply_language(self):
        self.subtitle_label.config(text=self.S("subtitle"))
        self.start_btn.config(
            text=self.S("stop") if self.running else self.S("start"))
        if not self.running and getattr(
                self.status, "_mn_role", "muted") == "muted":
            # Don't wipe a red/green status message on language or
            # theme toggle; _apply_theme recolours it by role.
            self.status.config(text=self.S("status_off"),
                               fg=self._fg(self.status, "muted"))
        self.strength_label.config(text=self.S("strength"))
        self.hint_label.config(text=self.S("strength_hint"))
        self.advanced_btn.config(
            text=self.S("advanced") + (" -" if self.advanced_open else " +"))
        self.mic_label_w.config(text=self.S("mic_label"))
        self.refresh_btn.config(text=self.S("refresh"))
        self.bypass_cb.config(text=self.S("bypass"))
        self.win_cb.config(text=self.S("win_startup"))
        self.tray_cb.config(text=self.S("tray_close"))
        self.on_demand_cb.config(text=self.S("mic_on_demand"))
        self.mic_level_label.config(text=self.S("mic_level"))
        self.out_level_label.config(text=self.S("out_level"))
        self.vad_label.config(text=self.S("vad") + "-", fg=self._fg(self.vad_label, "muted"))
        self.donate_btn.config(text=self.S("donate"))
        self.test_btn.config(text=self.S("noise_test"))
        self.check_update_btn.config(text=self.S("check_update"))
        if self._update_info:
            self.update_btn.config(text=self.S("update_available").format(
                v=self._update_info["version"]))
        self.lang_btn.config(text="English" if self.lang == "bn" else "বাংলা")
        self.theme_btn.config(
            text=self.S("light_mode" if self.theme == "dark"
                        else "dark_mode"))

    def _toggle_language(self):
        self.lang = "en" if self.lang == "bn" else "bn"
        self._apply_language()
        self._save()

    # ------------------------------------------------------------ theme
    def _toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self._apply_language()
        self._apply_theme()
        self._save()

    @staticmethod
    def _all_widgets(widget):
        yield widget
        children = []
        try:
            children = widget.winfo_children()
        except Exception:
            pass
        for child in children:
            yield from App._all_widgets(child)

    # ------------------------------------------------------------ theme
    def _c(self, role):
        return THEMES[getattr(self, "theme", "light")][role]

    def _fg(self, widget, role):
        """Semantic colour (muted/green/red/orange) that survives a
        theme toggle: remember the role on the widget, return the
        current theme's colour for it."""
        try:
            widget._mn_role = role
        except Exception:
            pass
        return self._c(role)

    def _apply_option_defaults(self):
        """Tk option database: every widget created from now on
        (dialogs, combobox popdown list) starts themed, so nothing
        flashes or stays white in dark mode."""
        t = THEMES[getattr(self, "theme", "light")]
        opts = {
            "*background": t["bg"], "*foreground": t["fg"],
            "*activeBackground": t["button_active"],
            "*activeForeground": t["fg"],
            "*selectBackground": t["select_bg"],
            "*selectForeground": t["select_fg"],
            "*disabledForeground": t["disabled"],
            "*highlightBackground": t["bg"],
            "*highlightColor": t["border"],
            "*insertBackground": t["fg"],
            "*troughColor": t["button"],
            # Mic dropdown popdown list (a Listbox inside ttk)
            "*TCombobox*Listbox.background": t["panel"],
            "*TCombobox*Listbox.foreground": t["fg"],
            "*TCombobox*Listbox.selectBackground": t["select_bg"],
            "*TCombobox*Listbox.selectForeground": t["select_fg"],
            "*TCombobox*Listbox.highlightThickness": "0",
            "*TCombobox*Listbox.borderWidth": "0",
        }
        for pattern, value in opts.items():
            try:
                self.option_add(pattern, value)
            except Exception:
                pass

    def _apply_titlebar(self, win):
        """Dark Windows title bar in dark mode (DWM immersive dark),
        light again in light mode. Best-effort, Windows 10/11."""
        try:
            import ctypes
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            if not hwnd:
                hwnd = win.winfo_id()
            value = ctypes.c_int(
                1 if getattr(self, "theme", "light") == "dark" else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value),
                        ctypes.sizeof(value)) == 0:
                    break
        except Exception:
            pass

    def _show_message(self, title, text, error=False):
        """Themed replacement for native messagebox (which stays
        white in dark mode)."""
        self._message_text = text
        try:
            old = getattr(self, "_message_win", None)
            if old is not None:
                old.destroy()
        except Exception:
            pass
        try:
            win = tk.Toplevel(self)
        except Exception:
            try:
                (messagebox.showerror if error
                 else messagebox.showinfo)(title, text)
            except Exception:
                pass
            return
        self._message_win = win
        win.title(title)
        win.geometry("400x240")
        win.minsize(340, 200)
        try:
            win.transient(self)
        except Exception:
            pass
        tk.Label(win, text=title, font=("Segoe UI", 14, "bold")).pack(
            pady=(16, 6), padx=16)
        msg = tk.Label(win, text=text, wraplength=360, justify="center")
        msg._mn_role = "red" if error else "fg"
        msg.pack(padx=16, pady=4, fill="both", expand=True)
        self._message_label = msg

        def close():
            self._message_win = None
            try:
                win.destroy()
            except Exception:
                pass

        self._message_ok_btn = tk.Button(
            win, text=self.S("close") if hasattr(self, "lang") else "OK",
            width=14, font=("Segoe UI", 11, "bold"),
            bg="#c0392b" if error else "#1565c0", fg="white",
            activebackground="#96281b" if error else "#0d47a1",
            activeforeground="white", command=close)
        self._message_ok_btn.pack(pady=14)
        win.protocol("WM_DELETE_WINDOW", close)
        self._apply_theme()
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass

    def _apply_theme(self):
        """Recolour EVERY widget for light/dark: main window, all
        open dialogs, dropdown popdown, scrollbars, meters, slider,
        checkboxes, disabled states and title bars. No white patches.
        Accent buttons (Start/Donate/Update/Record/OK) keep colour."""
        t = THEMES[self.theme]
        self._apply_option_defaults()
        keep = {id(getattr(self, name, None)) for name in
                ("start_btn", "donate_btn", "update_btn",
                 "_update_now_btn", "_test_record_btn",
                 "_message_ok_btn")}
        muted = {id(getattr(self, name, None)) for name in
                 ("subtitle_label", "version_label", "device_info",
                  "hint_label", "vad_label", "advanced_btn",
                  "_donate_note")}
        roots = [self]
        for name in ("donate_win", "_update_dialog", "_test_win",
                     "_message_win"):
            win = getattr(self, name, None)
            if win is not None and win not in roots:
                roots.append(win)
        for root in roots:
            try:
                root.config(bg=t["bg"])
            except Exception:
                pass
            self._apply_titlebar(root)
            for w in self._all_widgets(root):
                if w is root:
                    continue
                try:
                    if id(w) in keep:
                        # Accent colour stays; kill white raised
                        # edges / focus ring / pale disabled text.
                        w.config(relief="flat", bd=0,
                                 highlightthickness=0,
                                 disabledforeground="#cfd8dc")
                    elif isinstance(w, tk.Text):
                        w.config(bg=t["panel"], fg=t["fg"],
                                 insertbackground=t["fg"],
                                 selectbackground=t["select_bg"],
                                 selectforeground=t["select_fg"],
                                 inactiveselectbackground=t["select_bg"],
                                 highlightthickness=0, bd=0,
                                 relief="flat")
                    elif isinstance(w, tk.Scrollbar):
                        w.config(bg=t["button"], troughcolor=t["panel"],
                                 activebackground=t["button_active"],
                                 highlightthickness=0, bd=0,
                                 relief="flat", elementborderwidth=0)
                    elif isinstance(w, tk.Canvas):
                        w.config(bg=t["canvas"], highlightthickness=0,
                                 bd=0)
                    elif isinstance(w, tk.Checkbutton):
                        role = getattr(w, "_mn_role", None)
                        w.config(bg=t["bg"],
                                 fg=t[role] if role in t else t["fg"],
                                 activebackground=t["bg"],
                                 activeforeground=t["fg"],
                                 selectcolor=t["panel"],
                                 disabledforeground=t["disabled"],
                                 highlightthickness=0, bd=0,
                                 relief="flat")
                    elif isinstance(w, tk.Button):
                        w.config(bg=t["button"], fg=t["fg"],
                                 activebackground=t["button_active"],
                                 activeforeground=t["fg"],
                                 disabledforeground=t["disabled"],
                                 highlightthickness=0, bd=0,
                                 relief="flat")
                    elif isinstance(w, tk.Scale):
                        w.config(bg=t["bg"], fg=t["fg"],
                                 troughcolor=t["button"],
                                 activebackground=t["wave"],
                                 disabledforeground=t["disabled"],
                                 highlightthickness=0, bd=0,
                                 relief="flat", sliderrelief="flat")
                    elif isinstance(w, (tk.Frame, tk.Label)):
                        role = getattr(w, "_mn_role", None)
                        if role not in t:
                            role = "muted" if id(w) in muted else "fg"
                        w.config(bg=t["bg"], fg=t[role],
                                 highlightthickness=0, bd=0)
                except Exception:
                    pass
        # ttk widgets: mic dropdown (+popdown), meters, scrollbars.
        try:
            style = ttk.Style(self)
            style.theme_use("clam")
            style.configure(".", background=t["bg"],
                            foreground=t["fg"],
                            fieldbackground=t["panel"],
                            bordercolor=t["border"],
                            lightcolor=t["border"],
                            darkcolor=t["border"],
                            troughcolor=t["button"],
                            selectbackground=t["select_bg"],
                            selectforeground=t["select_fg"],
                            insertcolor=t["fg"])
            style.configure("TFrame", background=t["bg"])
            style.configure("TLabel", background=t["bg"],
                            foreground=t["fg"])
            style.configure("TButton", background=t["button"],
                            foreground=t["fg"],
                            bordercolor=t["border"],
                            lightcolor=t["border"],
                            darkcolor=t["border"],
                            focuscolor=t["border"])
            style.map("TButton",
                      background=[("active", t["button_active"]),
                                  ("pressed", t["button_active"]),
                                  ("disabled", t["button"])],
                      foreground=[("disabled", t["disabled"])])
            style.configure("TCheckbutton", background=t["bg"],
                            foreground=t["fg"],
                            indicatorbackground=t["panel"],
                            indicatorforeground=t["wave"],
                            bordercolor=t["border"],
                            focuscolor=t["border"])
            style.map("TCheckbutton",
                      background=[("active", t["bg"])],
                      foreground=[("disabled", t["disabled"])],
                      indicatorbackground=[("selected", t["panel"]),
                                           ("disabled", t["button"])])
            style.configure("TCombobox", fieldbackground=t["panel"],
                            background=t["button"], foreground=t["fg"],
                            arrowcolor=t["fg"],
                            bordercolor=t["border"],
                            lightcolor=t["border"],
                            darkcolor=t["border"],
                            insertcolor=t["fg"],
                            selectbackground=t["select_bg"],
                            selectforeground=t["select_fg"])
            style.map("TCombobox",
                      fieldbackground=[("readonly", t["panel"]),
                                       ("disabled", t["button"])],
                      background=[("readonly", t["button"]),
                                  ("active", t["button_active"]),
                                  ("disabled", t["button"])],
                      foreground=[("readonly", t["fg"]),
                                  ("disabled", t["disabled"])],
                      arrowcolor=[("disabled", t["disabled"])],
                      selectbackground=[("readonly", t["select_bg"])],
                      selectforeground=[("readonly", t["select_fg"])])
            style.configure("TProgressbar", background=t["wave"],
                            troughcolor=t["button"],
                            bordercolor=t["border"],
                            lightcolor=t["wave"], darkcolor=t["wave"],
                            borderwidth=0)
            style.configure("TScrollbar", background=t["button"],
                            troughcolor=t["panel"],
                            arrowcolor=t["fg"],
                            bordercolor=t["border"],
                            lightcolor=t["border"],
                            darkcolor=t["border"])
            style.map("TScrollbar",
                      background=[("active", t["button_active"]),
                                  ("pressed", t["button_active"]),
                                  ("disabled", t["button"])],
                      arrowcolor=[("disabled", t["disabled"])])
            style.configure("Horizontal.TScale", background=t["bg"],
                            troughcolor=t["button"],
                            bordercolor=t["border"],
                            lightcolor=t["border"],
                            darkcolor=t["border"])
            self._ttk_style = style
        except Exception:
            pass

    # ------------------------------------------------------------ animation
    def _animate(self):
        """Header wave animation: bars breathe gently when idle and
        dance with the clean-voice level while running. Small canvas,
        ~16 fps, a few dozen shapes - no measurable lag."""
        if self._closed:
            return
        try:
            self._draw_wave()
        except Exception:
            pass
        self._anim_id = self.after(60, self._animate)

    def _draw_wave(self):
        c = self.wave_canvas
        t = THEMES[self.theme]
        try:
            width = c.winfo_width()
        except Exception:
            width = 0
        if not width or width < 50:
            width = 412
        height = 54
        mid = height / 2
        self._anim_phase += 0.18
        level = 0.0
        if self.running:
            try:
                level = min(1.0, float(self.engine.out_level) * 3.0)
            except Exception:
                level = 0.0
        c.delete("all")
        bars = 36
        gap = width / bars
        for i in range(bars):
            x = gap * (i + 0.5)
            wave = (math.sin(self._anim_phase + i * 0.55) * 0.5
                    + math.sin(self._anim_phase * 0.6 + i * 0.23) * 0.5)
            amp = 3 + abs(wave) * (5 + level * 18)
            colour = t["wave"] if i % 3 else t["wave2"]
            c.create_line(x, mid - amp, x, mid + amp,
                          fill=colour, width=3, capstyle="round")
        # Sweeping orange strand across the bars, like the reel.
        points = []
        for i in range(25):
            x = width * i / 24
            y = mid + math.sin(self._anim_phase * 0.8 + i * 0.45) * 10
            points.extend([x, y])
        c.create_line(*points, fill=t["strand"], width=2, smooth=True)
        if self.running:
            # Pulsing dot = live.
            r = 4 + 2 * abs(math.sin(self._anim_phase))
            c.create_oval(width - 18 - r, 8 - r / 2, width - 18 + r,
                          8 + r / 2, fill=t["wave"], outline="")

    # ------------------------------------------------------------ donate
    @staticmethod
    def _asset_path(name):
        for cand in (os.path.join(os.path.dirname(
                os.path.abspath(__file__)), name),
                os.path.join(getattr(sys, "_MEIPASS", ""), name)):
            if cand and os.path.exists(cand):
                return cand
        return None

    def _open_donate(self):
        win = tk.Toplevel(self)
        self.donate_win = win
        win.title(self.S("donate_title"))
        win.geometry("380x560")
        tk.Label(win, text=self.S("donate_title"),
                 font=("Segoe UI", 15, "bold")).pack(pady=(12, 4))
        tk.Label(win, text=self.S("donate_text"), wraplength=340,
                 justify="center").pack(padx=14)
        row = tk.Frame(win)
        row.pack(pady=10)
        self.donate_qr_label = tk.Label(win, text="", padx=10, pady=10)
        self._donate_img = None

        def show(kind):
            path = self._asset_path(DONATE[kind])
            self._donate_kind = kind
            if Image is not None and ImageTk is not None:
                try:
                    b64 = DONATE_B64.get(kind)
                    if b64:  # real embedded QR - always available in exe
                        img = Image.open(io.BytesIO(base64.b64decode(b64)))
                    elif path:
                        img = Image.open(path)
                    else:
                        raise FileNotFoundError(kind)
                    w, h = img.size
                    img = img.resize((300, max(1, int(h * 300 / w))))
                    self._donate_img = ImageTk.PhotoImage(img)
                    self.donate_qr_label.config(
                        image=self._donate_img, text="")
                    return
                except Exception:
                    pass
            self.donate_qr_label.config(image="", text=path or kind)

        mfs_btn = tk.Button(row, text=self.S("pay_mfs"),
                            command=lambda: show("mfs_qr"))
        mfs_btn.pack(side="left", padx=4)
        crypto_btn = tk.Button(row, text=self.S("pay_crypto"),
                               command=lambda: show("crypto_qr"))
        crypto_btn.pack(side="left", padx=4)
        self.donate_mfs_btn, self.donate_crypto_btn = mfs_btn, crypto_btn
        self.donate_qr_label.pack(padx=14)
        self._donate_note = tk.Label(
            win, text=self.S("donate_note"),
            wraplength=340, justify="center")
        self._donate_note._mn_role = "muted"
        self._donate_note.pack(padx=14, pady=8)
        tk.Button(win, text=self.S("sponsors"),
                  command=lambda: webbrowser.open(
                      DONATE["sponsors_url"])).pack(pady=2)
        tk.Button(win, text=self.S("close"),
                  command=win.destroy).pack(pady=6)
        self._apply_theme()
        show("mfs_qr")

    # ------------------------------------------------------------ devices
    # ------------------------------------------------------------ noise test
    def _open_noise_test(self):
        """Record 5s from the selected mic, play raw vs cleaned."""
        if sd is None or process_recording is None:
            self._show_message("MuteNoise", self.S("test_fail"))
            return
        if self._test_win is not None:
            try:
                self._test_win.lift()
                return
            except Exception:
                self._test_win = None
        win = tk.Toplevel(self)
        self._test_win = win
        win.title(self.S("test_title"))
        win.geometry("400x300")
        win.resizable(False, False)
        tk.Label(win, text=self.S("test_title"),
                 font=("Segoe UI", 15, "bold")).pack(pady=(14, 4))
        tk.Label(win, text=self.S("test_hint"), wraplength=360,
                 justify="center").pack(padx=16, pady=4)
        self._test_status = tk.Label(win, text="",
                                     wraplength=360, justify="center")
        self._test_status._mn_role = "muted"
        self._test_status.pack(padx=16, pady=6)
        self._test_record_btn = tk.Button(
            win, text=self.S("test_record"),
            font=("Segoe UI", 11, "bold"), bg="#c0392b", fg="white",
            activebackground="#96281b", activeforeground="white",
            command=self._start_noise_test)
        self._test_record_btn.pack(pady=6)
        row = tk.Frame(win)
        row.pack(pady=6)
        self._test_before_btn = tk.Button(
            row, text=self.S("test_play_before"), state="disabled",
            command=lambda: self._play_test(self._test_before))
        self._test_before_btn.pack(side="left", padx=4)
        self._test_after_btn = tk.Button(
            row, text=self.S("test_play_after"), state="disabled",
            command=lambda: self._play_test(self._test_after))
        self._test_after_btn.pack(side="left", padx=4)
        tk.Button(win, text=self.S("close"),
                  command=self._close_noise_test).pack(pady=10)
        win.protocol("WM_DELETE_WINDOW", self._close_noise_test)
        self._apply_theme()

    def _close_noise_test(self):
        try:
            sd.stop()
        except Exception:
            pass
        win, self._test_win = self._test_win, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _start_noise_test(self):
        if self._test_recording:
            return
        try:
            (in_dev, _in_name), _out = self._selected()
        except Exception:
            self._test_status.config(text=self.S("test_fail"), fg=self._fg(self._test_status, "red"))
            return
        self._test_recording = True
        self._test_record_btn.config(state="disabled")
        self._test_before_btn.config(state="disabled")
        self._test_after_btn.config(state="disabled")
        strength = self.strength_var.get() / 100.0
        for left in (5, 4, 3, 2, 1):
            self.after((5 - left) * 1000, lambda s=left:
                       self._test_status.config(
                           text=self.S("test_recording").format(s=s),
                           fg=self._fg(self._test_status, "red")))

        def work():
            try:
                sr = 48000
                try:
                    info = sd.query_devices(in_dev)
                    sr = int(info.get("default_samplerate") or 48000)
                    if not 8000 <= sr <= 192000:
                        sr = 48000
                except Exception:
                    pass
                rec = sd.rec(int(5 * sr), samplerate=sr, channels=1,
                             device=in_dev, dtype="float32")
                sd.wait()
                x = rec.reshape(-1)
                denoiser = RNNoise(strength=strength) \
                    if RNNoise is not None else None
                try:
                    before, after = process_recording(
                        x, sr, strength=strength, denoiser=denoiser)
                finally:
                    if denoiser is not None:
                        denoiser.close()
                self.after(0, lambda: self._noise_test_done(before, after))
            except Exception:
                self.after(0, self._noise_test_failed)

        threading.Thread(target=work, daemon=True).start()

    def _noise_test_done(self, before, after):
        self._test_recording = False
        self._test_before, self._test_after = before, after
        if self._test_win is None:
            return
        self._test_status.config(text=self.S("test_done"), fg=self._fg(self._test_status, "green"))
        self._test_record_btn.config(state="normal")
        self._test_before_btn.config(state="normal")
        self._test_after_btn.config(state="normal")

    def _noise_test_failed(self):
        self._test_recording = False
        if self._test_win is None:
            return
        self._test_status.config(text=self.S("test_fail"), fg=self._fg(self._test_status, "red"))
        self._test_record_btn.config(state="normal")

    def _play_test(self, audio):
        if audio is None or sd is None:
            return
        # Play on speakers/headphones, never into CABLE Input.
        out_dev = None
        for idx, name in getattr(self, "out_devs", []):
            if not is_virtual_device(name):
                out_dev = idx
                break

        def work():
            try:
                sd.stop()
                sd.play(audio, 48000, device=out_dev)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _toggle_advanced(self):
        self.advanced_open = not self.advanced_open
        if self.advanced_open:
            self.advanced_frame.pack(fill="x")
            self.advanced_btn.config(text=self.S("advanced") + " -")
            self.geometry("480x820")
            self.minsize(440, 700)
        else:
            self.advanced_frame.pack_forget()
            self.advanced_btn.config(text=self.S("advanced") + " +")
            self.geometry("440x530")
            self.minsize(420, 510)

    @staticmethod
    def _auto_pos(devs, prefers, saved_name, avoid=None, saved_first=False,
                  force_prefers=False):
        """Position of the auto-detected device.

        Normally preferred devices (Hands-Free mic / CABLE Input) win
        over the saved choice so the simple view always starts right
        even if an old session saved e.g. Speakers as output. But once
        the user has pressed Start (autostart on), their last mic/output
        is remembered exactly - saved_first - so they never have to
        select again. Manual choice is possible in Advanced.
        """
        if saved_first:
            pos = match_device(devs, saved_name)
            if pos is not None and not (
                    avoid and avoid in devs[pos][1].lower()):
                # For output, a saved non-CABLE device (Speakers /
                # Headset from an early test) must not override
                # CABLE Input forever: call apps listen to CABLE
                # Output, so voice would never reach the call.
                if not force_prefers or not prefers or any(
                        pref in devs[pos][1].lower() for pref in prefers) \
                        or not any(pref in n.lower()
                                   for pref in prefers for _i, n in devs):
                    return pos
        for pref in prefers:
            for pos, (_i, name) in enumerate(devs):
                if pref in name.lower():
                    return pos
        pos = match_device(devs, saved_name)
        if pos is not None and not (avoid and avoid in devs[pos][1].lower()):
            return pos
        for pos, (_i, name) in enumerate(devs):
            if not (avoid and avoid in name.lower()):
                return pos
        return 0 if devs else None

    def _update_device_info(self):
        try:
            (_in_dev, in_name), (_out_dev, out_name) = self._selected()
        except Exception:
            self.device_info.config(text="")
            return
        self.device_info.config(
            text=f"{clean_device_name(in_name)}\n{self.S('virtual_mic')}")

    def _refresh(self):
        if self.running:
            return
        self.in_devs = list_devices("in")
        self.out_devs = list_devices("out")
        self.in_box["values"] = [clean_device_name(n) for _, n in self.in_devs]
        pos = self._auto_pos(
            self.in_devs,
            ("hands-free", "airpods", "airbuds", "headset"),
            self.settings["input_device_name"], avoid="cable",
            saved_first=self._autostart)
        if pos is not None:
            self.in_box.current(pos)
        self._update_device_info()
        if not self.in_devs or not self.out_devs:
            self.status.config(text=self.S("no_device"), fg=self._fg(self.status, "red"))
        elif not any("cable input" in n.lower() for _, n in self.out_devs):
            self.status.config(text=self.S("no_cable"), fg=self._fg(self.status, "red"))
        elif not self.running:
            self.status.config(text=self.S("status_off"), fg=self._fg(self.status, "muted"))

    def _selected(self):
        in_pos = self.in_box.current()
        if in_pos < 0 or in_pos >= len(self.in_devs):
            raise ValueError("Select a microphone first.")
        # Output is automatic: CABLE Input internally, never a UI choice.
        out = None
        for dev in getattr(self, "out_devs", []):
            if "cable input" in dev[1].lower():
                out = dev
                break
        if out is None:
            raise ValueError("CABLE Input not found - install VB-CABLE "
                             "and restart the PC.")
        return self.in_devs[in_pos], out

    def _on_mic_selected(self, _event=None):
        """Selecting a mic auto-starts processing (restart if running)."""
        self._update_device_info()
        if self.running:
            self.engine.stop()
            self.running = False
            self._start_stop()
        else:
            self._start_stop()

    # ------------------------------------------------------------ control
    def _apply(self, save=False):
        self.engine.set_strength(self.strength_var.get() / 100.0)
        self.engine.set_bypass(self.bypass_var.get())
        if save:
            self._save()

    def _save(self):
        try:
            (in_dev, in_name), (out_dev, out_name) = self._selected()
        except Exception:
            in_name = self.settings["input_device_name"]
            out_name = self.settings["output_device_name"]
        self.settings.update({
            "input_device_name": in_name,
            "output_device_name": out_name,
            "strength": int(self.strength_var.get()),
            "bypass": bool(self.bypass_var.get()),
            "autostart": bool(self._autostart),
            "windows_startup": bool(self.win_startup_var.get()),
            "startup_auto_enabled": bool(
                self.settings.get("startup_auto_enabled")),
            "minimize_to_tray": bool(self.tray_var.get()),
            "mic_on_demand": bool(self.on_demand_var.get()),
            "language": self.lang,
            "theme": self.theme,
            "previous_default_mic_ids": dict(
                self.settings.get("previous_default_mic_ids") or {}),
            "skipped_update_version": str(
                self.settings.get("skipped_update_version") or ""),
        })
        save_settings(self.settings)

    def _set_running_ui(self, running):
        self.running = running
        self.start_btn.config(
            text=self.S("stop") if running else self.S("start"),
            bg="#c0392b" if running else "#1a9e4b",
            activebackground="#96281b" if running else "#157a39")
        self.in_box.config(state="readonly")  # change mic anytime
        self.refresh_btn.config(state="disabled" if running else "normal")

    def _auto_start(self):
        if not self.running and not self._closed:
            self._start_stop(auto=True)

    @staticmethod
    def _startup_command():
        exe = sys.executable or "python"
        if getattr(sys, "frozen", False):
            return f'"{exe}" --background'
        # Prefer pythonw.exe so no console window opens at login.
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pythonw):
            exe = pythonw
        app_py = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "app.py")
        return f'"{exe}" "{app_py}" --background'

    def _set_windows_startup(self, enabled):
        """HKCU Run key: MuteNoise khulbe Windows login-e. Windows only."""
        try:
            import winreg
        except Exception:
            return False
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0, winreg.KEY_SET_VALUE)
            try:
                if enabled:
                    winreg.SetValueEx(key, "MuteNoise", 0, winreg.REG_SZ,
                                      self._startup_command())
                else:
                    try:
                        winreg.DeleteValue(key, "MuteNoise")
                    except FileNotFoundError:
                        pass
            finally:
                winreg.CloseKey(key)
            return True
        except Exception:
            return False

    def _on_windows_startup_toggle(self):
        enabled = bool(self.win_startup_var.get())
        if not self._set_windows_startup(enabled):
            self.win_startup_var.set(not enabled)
            self.status.config(
                text=self.S("win_fail"),
                fg=self._fg(self.status, "red"))
            return
        self._save()
        self.status.config(
            text=self.S("win_on") if enabled else self.S("win_off"),
            fg=self._fg(self.status, "muted"))

    def _turn_off_autostart(self):
        """Explicit Stop/Exit = OFF, including Windows boot autostart.
        Closing the window (X) does NOT call this - it minimizes to
        tray and keeps running. Next Start re-enables everything."""
        self._autostart = False
        try:
            self.settings["startup_auto_enabled"] = False
        except Exception:
            pass
        try:
            self.win_startup_var.set(False)
        except Exception:
            pass
        self._set_windows_startup(False)

    def _activate_default_mic(self):
        """Make Mute Noise Microphone the Windows default mic so
        every app uses the clean voice automatically. Best-effort:
        False means the user picks it manually in call apps."""
        if activate_default_mic is None:
            return False
        try:
            ok, previous = activate_default_mic(
                self.settings.get("previous_default_mic_ids") or {})
            self.settings["previous_default_mic_ids"] = previous
            return bool(ok)
        except Exception:
            return False

    def _restore_default_mic(self):
        if restore_default_mic is None:
            return
        try:
            if restore_default_mic(
                    self.settings.get("previous_default_mic_ids")):
                self.settings["previous_default_mic_ids"] = {}
        except Exception:
            pass

    def _on_demand_toggle(self):
        self._save()
        if self.running:
            # Restart so the new mode applies immediately.
            self.engine.stop()
            self.running = False
            self._start_stop()

    def _start_stop(self, auto=False):
        if self.running:
            self.engine.stop()
            self._restore_default_mic()
            restore_virtual_mic_name(self.settings.get("virtual_mic_original"))
            self._turn_off_autostart()
            self._save()
            self._set_running_ui(False)
            self.status.config(text=self.S("status_stopped"), fg=self._fg(self.status, "muted"))
            self.vad_label.config(text=self.S("vad") + "-", fg=self._fg(self.vad_label, "muted"))
            return
        try:
            (in_dev, in_name), (out_dev, out_name) = self._selected()
            self.engine.start(
                in_dev, out_dev,
                strength=self.strength_var.get() / 100.0,
                bypass=self.bypass_var.get(),
                in_name=in_name, out_name=out_name,
                on_demand=bool(self.on_demand_var.get()))
        except Exception as e:
            if auto:
                self.status.config(text=self.S("auto_fail"), fg=self._fg(self.status, "red"))
            else:
                self._show_message("MuteNoise - Problem",
                                   friendly_error(e, self.lang),
                                   error=True)
            return
        self._autostart = True
        original = rename_virtual_mic()
        default_ok = self._activate_default_mic()
        if original and not self.settings.get("virtual_mic_original"):
            self.settings["virtual_mic_original"] = original
        # First Start ever: turn on Windows auto-start too, so next
        # PC boot MuteNoise runs hidden in tray, engine on, no window
        # and no re-selecting. Only once - if the user later unchecks
        # it in Advanced, that choice is respected.
        if not self.settings.get("startup_auto_enabled"):
            self.settings["startup_auto_enabled"] = True
            if self._set_windows_startup(True):
                self.win_startup_var.set(True)
        self._save()
        self._set_running_ui(True)
        self._default_ok = default_ok
        self._shown_waiting = bool(self.engine.mic_waiting)
        self.status.config(
            text=self.S("status_waiting" if self._shown_waiting else
                        "status_running" if default_ok
                        else "status_running_manual"), fg=self._fg(self.status, "green"))

    def _engine_status(self, msg, ok=True):
        # Called from the watchdog thread. Tkinter is NOT thread-safe, so
        # never touch widgets (or even after()) from here - queue it and
        # let _tick apply it on the GUI thread.
        self._status_q.put((msg, ok))

    # ------------------------------------------------------------ tray
    def _tray_image(self):
        img = self._embedded_logo((64, 64))
        if img is not None:
            return img
        for cand in (os.path.join(os.path.dirname(
                os.path.abspath(__file__)), "logo.png"),
                os.path.join(getattr(sys, "_MEIPASS", ""), "logo.png")):
            try:
                if cand and os.path.exists(cand):
                    return Image.open(cand).convert("RGBA").resize((64, 64))
            except Exception:
                pass
        img = Image.new("RGBA", (64, 64), (16, 24, 40, 255))
        d = ImageDraw.Draw(img)
        d.ellipse((8, 8, 56, 56), fill=(26, 158, 75, 255))
        d.rectangle((28, 18, 36, 38), fill=(255, 255, 255, 255))
        d.arc((20, 26, 44, 50), start=0, end=180,
              fill=(255, 255, 255, 255), width=3)
        return img

    def _start_tray(self):
        if pystray is None:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem("Open MuteNoise",
                                 lambda *_a: self._cmd_q.put("open"),
                                 default=True),
                pystray.MenuItem(
                    lambda _item: "Stop" if self.running else "Start",
                    lambda *_a: self._cmd_q.put("start_stop")),
                pystray.MenuItem("Exit",
                                 lambda *_a: self._cmd_q.put("exit")))
            self.tray_icon = pystray.Icon(
                "MuteNoise", self._tray_image(), "MuteNoise", menu)
            threading.Thread(target=self.tray_icon.run,
                             daemon=True).start()
        except Exception:
            self.tray_icon = None

    def _show_window(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass
        if getattr(self, "_pending_update_dialog", False):
            self._pending_update_dialog = False
            self.after(400, self._show_update_dialog)

    def _handle_cmd(self, cmd):
        if cmd == "open":
            self._show_window()
        elif cmd == "start_stop":
            self._start_stop()
        elif cmd == "exit":
            self._exit_app()

    def _tick(self):
        if self._closed:
            return
        self._handle_update_queue()
        try:
            while True:
                self._handle_cmd(self._cmd_q.get_nowait())
                if self._closed:
                    return
        except queue.Empty:
            pass
        try:
            while True:
                msg, ok = self._status_q.get_nowait()
                self.status.config(text=msg,
                                   fg=self._fg(self.status, "green") if ok else "orange")
        except queue.Empty:
            pass
        self.in_meter["value"] = min(100, self.engine.in_level * 300)
        try:
            self.simple_meter["value"] = min(
                100, self.engine.out_level * 300)
        except Exception:
            pass
        self.out_meter["value"] = min(100, self.engine.out_level * 300)
        if self.running:
            waiting = bool(self.engine.mic_waiting)
            if waiting != getattr(self, "_shown_waiting", False):
                self._shown_waiting = waiting
                self.status.config(
                    text=self.S("status_waiting" if waiting else
                                "status_running"
                                if getattr(self, "_default_ok", True)
                                else "status_running_manual"),
                    fg=self._fg(self.status, "green"))
            vad = self.engine.vad
            self.vad_label.config(
                text=self.S("vad") + (self.S("vad_yes") if vad > 0.5
                                      else self.S("vad_no")),
                fg=self._fg(self.vad_label, "green") if vad > 0.5 else "gray")
        self._tick_id = self.after(100, self._tick)

    def _start_instance_server(self):
        """Listen for second launches and bring window to front."""
        import socket
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", INSTANCE_PORT))
            srv.listen(2)
        except OSError:
            return False
        self._instance_srv = srv

        def serve():
            while not self._closed:
                try:
                    conn, _addr = srv.accept()
                except OSError:
                    return
                with conn:
                    try:
                        data = conn.recv(64)
                    except OSError:
                        data = b""
                if data:
                    self._cmd_q.put("open")
        threading.Thread(target=serve, daemon=True).start()
        return True

    def _close(self):
        # X button: hide to tray, keep running in background.
        if (self.running and self.tray_icon is not None
                and self.tray_var.get() and not self._closed):
            self._save()
            self.withdraw()
            return
        self._exit_app()

    def _exit_app(self):
        # Exit is an explicit OFF (unlike X = minimize to tray):
        # no background run, no Windows boot autostart, file unlocked
        # so the old app can be deleted/uninstalled.
        self._restore_default_mic()
        restore_virtual_mic_name(
            getattr(self, "settings", {}).get("virtual_mic_original"))
        self._turn_off_autostart()
        self._closed = True
        srv = getattr(self, "_instance_srv", None)
        if srv is not None:
            try:
                srv.close()
            except Exception:
                pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        if getattr(self, "_anim_id", None) is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None
        if self._tick_id is not None:
            try:
                self.after_cancel(self._tick_id)
            except Exception:
                pass
        if _ENGINE_ERROR is None:
            try:
                self._save()
            except Exception:
                pass
            self.engine.stop()
        self.destroy()



# ------------------------------------------------ virtual mic naming
# VB-CABLE's capture endpoint is "CABLE Output". Windows Sound settings
# rename writes the endpoint name to MMDevices\Audio\Capture\{guid}\
# Properties value {a45c254e-df1c-4efd-8020-67d146a850e0},2 . Writing
# HKLM usually needs admin, so this is best-effort: if it fails, call
# apps still show "CABLE Output" and the app says
# "Mute Noise Microphone (CABLE Output)". Original name is restored
# on Stop/Exit when we changed it.
_MM_CAPTURE = (r"SOFTWARE\Microsoft\Windows\CurrentVersion"
               r"\MMDevices\Audio\Capture")
_ENDPOINT_NAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
VIRTUAL_MIC_NAME = "Mute Noise Microphone"


def _find_cable_endpoint(winreg):
    root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _MM_CAPTURE)
    try:
        i = 0
        while True:
            try:
                guid = winreg.EnumKey(root, i)
            except OSError:
                return None, None
            i += 1
            try:
                props = winreg.OpenKey(
                    root, guid + r"\Properties", 0,
                    winreg.KEY_READ | winreg.KEY_SET_VALUE)
            except OSError:
                continue
            try:
                for value_name in (_ENDPOINT_NAME,
                                   "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"):
                    try:
                        val, _t = winreg.QueryValueEx(props, value_name)
                    except OSError:
                        continue
                    if "cable output" in str(val).lower() or \
                            VIRTUAL_MIC_NAME.lower() in str(val).lower():
                        return props, str(val)
                winreg.CloseKey(props)
            except Exception:
                try:
                    winreg.CloseKey(props)
                except Exception:
                    pass
    finally:
        winreg.CloseKey(root)


def rename_virtual_mic():
    """Best-effort rename CABLE Output -> Mute Noise Microphone.
    Returns original name if changed/already ours, else None."""
    try:
        import winreg
    except Exception:
        return None
    try:
        props, current = _find_cable_endpoint(winreg)
        if props is None:
            return None
        try:
            if current != VIRTUAL_MIC_NAME:
                winreg.SetValueEx(props, _ENDPOINT_NAME, 0,
                                  winreg.REG_SZ, VIRTUAL_MIC_NAME)
            return current
        finally:
            winreg.CloseKey(props)
    except Exception:
        return None


def restore_virtual_mic_name(original):
    if not original or original == VIRTUAL_MIC_NAME:
        return False
    try:
        import winreg
        props, current = _find_cable_endpoint(winreg)
        if props is None:
            return False
        try:
            winreg.SetValueEx(props, _ENDPOINT_NAME, 0,
                              winreg.REG_SZ, original)
            return True
        finally:
            winreg.CloseKey(props)
    except Exception:
        return False


# ------------------------------------------------ single instance
INSTANCE_PORT = 49321


def notify_existing_instance():
    """Second launch: tell the running app to show its window."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT),
                                      timeout=1) as sock:
            sock.sendall(b"open")
        return True
    except OSError:
        return False

def _write_error_log(exc):
    """pythonw/exe-te console nai, tai crash log file-e likho.

    Returns the log path, or None if writing failed everywhere.
    """
    import traceback
    text = "".join(traceback.format_exception(
        type(exc), exc, exc.__traceback__))
    candidates = []
    appdata = os.environ.get("APPDATA")
    if appdata:  # never litter Downloads/Desktop next to the exe
        candidates.append(os.path.join(
            appdata, "MuteNoise", "mutenoise-error.log"))
    try:
        base = (os.path.dirname(sys.executable)
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__)))
        candidates.append(os.path.join(base, "mutenoise-error.log"))
    except Exception:
        pass
    for path in candidates:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
            return path
        except Exception:
            continue
    return None


_MUTEX_HANDLE = None


def acquire_single_instance():
    """Windows named mutex: second launch exits instead of stacking
    tray icons / locking the exe so the old app cannot be deleted.
    Returns True if this is the only instance (or non-Windows)."""
    global _MUTEX_HANDLE
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        _MUTEX_HANDLE = kernel32.CreateMutexW(
            None, False, "MuteNoiseSingleInstance")
        return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def _main():
    if notify_existing_instance():
        return  # running app brings its window to front
    try:
        app = App(background="--background" in sys.argv)
        app._start_instance_server()
        app.mainloop()
    except Exception as exc:  # no console under pythonw: log + dialog
        log_path = _write_error_log(exc)
        try:
            root = tk.Tk()
            theme = "light"
            try:
                theme = load_settings().get("theme", "light")
            except Exception:
                pass
            t = THEMES.get(theme, THEMES["light"])
            root.title("MuteNoise")
            root.geometry("400x220")
            root.config(bg=t["bg"])
            tk.Label(root, text="MuteNoise", bg=t["bg"], fg=t["fg"],
                     font=("Segoe UI", 14, "bold")).pack(pady=(16, 6))
            tk.Label(root, bg=t["bg"], fg=t["red"], wraplength=360,
                     justify="center", text=(
                         "MuteNoise could not start. Please run "
                         "setup.bat again."
                         + (f"\n\nError log: {log_path}"
                            if log_path else ""))).pack(
                                padx=16, fill="both", expand=True)
            tk.Button(root, text="OK", width=14, relief="flat", bd=0,
                      highlightthickness=0, bg="#c0392b", fg="white",
                      activebackground="#96281b",
                      activeforeground="white",
                      command=root.destroy).pack(pady=14)
            root.mainloop()
        except Exception:
            pass
        raise SystemExit(1)


if __name__ == "__main__":
    _main()
