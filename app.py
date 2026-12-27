"""MuteNoise - live mic noise suppression for any Windows PC.

Mic -> RNNoise (AI) -> VB-CABLE Input (virtual mic), shown to
call apps as "Mute Noise Microphone". Run: python app.py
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
    APP_VERSION = "2.1.0"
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
        "preset_natural": "স্বাভাবিক", "preset_balanced": "মাঝারি",
        "preset_strong": "শক্তিশালী",
        "clean_level": "পরিষ্কার ভয়েসের মাত্রা",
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
        "vb_credit": "ভার্চুয়াল মাইক ড্রাইভার VB-CABLE তৈরি করেছে VB-Audio (www.vb-cable.com)। এটি donationware — ভালো লাগলে VB-Audio-কে donation/license দিয়ে support করো।",
        "vb_support": "VB-Audio-কে support করো",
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
        "status_starting": "চালু হচ্ছে…",
        "bypass_on": "বাইপাস চালু — নয়েজ কমানো বন্ধ, আসল ভয়েস যাবে।",
        "bypass_off": "বাইপাস বন্ধ — নয়েজ কমানো চালু।",
        "save_fail": "সেটিংস সেভ হলো না। ডিস্কে জায়গা/অনুমতি চেক করো।",
        "tray_open": "MuteNoise খোলো", "tray_exit": "বের হও",
        "cancel": "বাতিল করো",
        "update_cancelled": "আপডেট ডাউনলোড বাতিল হয়েছে।",
        "test_stop_playback": "■ থামাও",
        "problem_title": "MuteNoise - সমস্যা",
        "no_sounddevice": "sounddevice লাইব্রেরি নেই। setup.bat চালাও।",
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
        "preset_natural": "Natural", "preset_balanced": "Balanced",
        "preset_strong": "Strong",
        "clean_level": "Clean voice level",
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
        "vb_credit": "Virtual mic driver VB-CABLE is developed by VB-Audio (www.vb-cable.com). It is donationware - if it helps you, please support VB-Audio with a donation or licence.",
        "vb_support": "Support VB-Audio",
        "close": "Close",
        "no_device": "No microphone found. Connect a mic and press Refresh.",
        "no_cable": "CABLE Input not found - restart the PC once after installing MuteNoise (VB-CABLE is included in the installer).",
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
        "status_starting": "Starting…",
        "bypass_on": "Bypass on - suppression off, raw voice passes through.",
        "bypass_off": "Bypass off - suppression on.",
        "save_fail": "Could not save settings. Check disk space/permissions.",
        "tray_open": "Open MuteNoise", "tray_exit": "Exit",
        "cancel": "Cancel",
        "update_cancelled": "Update download cancelled.",
        "test_stop_playback": "■ Stop playback",
        "problem_title": "MuteNoise - Problem",
        "no_sounddevice": "Missing sounddevice library - run setup.bat.",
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
    """User-facing error in ONLY the selected language."""
    msg = str(e)
    low = msg.lower()
    bn = lang == "bn"
    if "winerror 193" in low or "not a valid win32" in low or \
            ("64-bit" in low and "rnnoise" in low):
        return ("Python 32-bit, কিন্তু rnnoise.dll 64-bit — তাই চলছে না।\n"
                "python.org থেকে 64-bit Python ইনস্টল করে setup.bat আবার চালাও。"
                if bn else
                "Python is 32-bit but rnnoise.dll is 64-bit.\n"
                "Install 64-bit Python from python.org and run setup.bat again.")
    if "rnnoise" in low and ("not found" in low or "paoa jay nai" in low
                             or "load hoilo na" in low):
        return ("rnnoise.dll পাওয়া যায়নি / লোড হচ্ছে না।\n"
                "setup.bat চালাও, তারপর আবার চেষ্টা করো।" if bn else
                "rnnoise.dll not found or failed to load.\n"
                "Run setup.bat, then try again.")
    if "invalid device" in low or "device unavailable" in low or "-9996" in low:
        return ("মাইক বা আউটপুট ডিভাইস পাওয়া যাচ্ছে না। মাইক কানেক্ট আছে কিনা "
                "দেখো, হালনাগাদ চাপ দাও, আবার বেছে নাও।" if bn else
                "Device unavailable. Check the mic is connected, press "
                "Refresh and select again.")
    if "invalid sample rate" in low or "-9997" in low:
        return ("ডিভাইসের স্যাম্পল রেট সাপোর্ট হচ্ছে না। Windows Sound "
                "সেটিংসে মাইকের ফরম্যাট 48000 Hz বা 44100 Hz করে দাও।"
                if bn else
                "Unsupported sample rate. Set the mic format to 48000 Hz "
                "or 44100 Hz in Windows Sound settings.")
    if "cable" in low:
        return ("VB-CABLE পাওয়া যাচ্ছে না। setup.bat চালিয়ে VB-CABLE ইনস্টল "
                "করো, পিসি রিস্টার্ট দাও।" if bn else
                "VB-CABLE not found. Run setup.bat, install VB-CABLE and "
                "restart the PC.")
    if "portaudio" in low or "no default" in low:
        return ("Windows অডিও ডিভাইস পাওয়া যাচ্ছে না। মাইক/হেডফোন কানেক্ট "
                "করে হালনাগাদ চাপ দাও।" if bn else
                "No audio device found. Connect a mic/headphone and press "
                "Refresh.")
    if bn:
        return (f"সমস্যা হয়েছে:\n{msg}\n\n"
                "মাইক্রোফোন আবার বেছে নাও, তারপর আবার চেষ্টা করো।")
    return (f"Something went wrong:\n{msg}\n\n"
            "Select your microphone again, then try again.")


# ------------------------------------------------------------ settings/DPI
DEFAULT_SETTINGS = {
    "input_device_name": "", "output_device_name": "CABLE Input",
    "strength": 75, "bypass": False, "autostart": False,
    "windows_startup": False, "startup_auto_enabled": False,
    "minimize_to_tray": True, "mic_on_demand": True,
    "language": "en", "theme": "light", "virtual_mic_original": "",
    "previous_default_mic_ids": {}, "skipped_update_version": "",
    "settings_version": 3,
}


def merge_settings(saved):
    """Defaults merged under whatever load_settings returned.

    A partial/corrupt/hand-edited settings dict (missing keys, wrong
    types, not a dict at all) must never crash startup: every key the
    GUI touches is guaranteed present with a safe type afterwards.
    Unknown keys are kept (in memory) so newer fields survive."""
    data = dict(DEFAULT_SETTINGS)
    data["previous_default_mic_ids"] = {}
    if isinstance(saved, dict):
        data.update(saved)
    for key in ("input_device_name", "output_device_name",
                "virtual_mic_original", "skipped_update_version"):
        if not isinstance(data.get(key), str):
            data[key] = DEFAULT_SETTINGS[key]
    try:
        data["strength"] = max(0, min(100, int(float(data["strength"]))))
    except Exception:
        data["strength"] = DEFAULT_SETTINGS["strength"]
    for key in ("bypass", "autostart", "windows_startup",
                "startup_auto_enabled", "minimize_to_tray",
                "mic_on_demand"):
        if not isinstance(data.get(key), bool):
            data[key] = DEFAULT_SETTINGS[key]
    if data.get("language") not in STRINGS:
        data["language"] = "en"
    if data.get("theme") not in THEMES:
        data["theme"] = "light"
    if not isinstance(data.get("windows_startup_opt_out"), bool):
        data["windows_startup_opt_out"] = bool(
            data["startup_auto_enabled"] and not data["windows_startup"])
    prev = data.get("previous_default_mic_ids")
    data["previous_default_mic_ids"] = (
        {str(k): v for k, v in prev.items() if isinstance(v, str) and v}
        if isinstance(prev, dict) else {})
    return data


def enable_dpi_awareness():
    """Per-monitor DPI awareness on Windows, before any window exists,
    so text is sharp (not bitmap-stretched) at 125%/150% scaling.
    Best-effort: older Windows / non-Windows just skips."""
    try:
        import ctypes
        try:
            # PROCESS_PER_MONITOR_DPI_AWARE = 2 (Win 8.1+)
            if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
                return True
        except Exception:
            pass
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except Exception:
        return False


class App(tk.Tk):
    def __init__(self, background=False):
        enable_dpi_awareness()  # before the window exists (Windows)
        super().__init__()
        self.title("MuteNoise - Mic Noise Suppression")
        self._window_icon = None
        self._set_window_icon()
        self._status_q = queue.Queue()
        self._cmd_q = queue.Queue()
        self._test_q = queue.Queue()
        self._background = background
        self.tray_icon = None
        self._tick_id = None
        self._anim_id = None
        self._scheduled_ids = set()      # every pending after() id, tracked
        self._closed = False
        self._message_win = None
        self._message_exc = None
        self.donate_win = None
        self._donate_kind = "mfs_qr"
        self._status_state = None    # (key|None, fmt, role, raw_text)
        self._start_busy = False
        self._mic_debounce_id = None
        self._update_checking = False
        self._update_check_manual = False
        self._update_cancelled = False
        self._update_generation = 0
        self._banner_shown = False
        self._save_warned = False
        self._test_generation = 0
        self._test_processing = False
        self._test_playing = None    # None | "before" | "after"
        self._test_play_token = 0
        self._test_status_state = None
        self._update_status_state = None
        self._wave_items = None
        self._win_w, self._win_h = 440, 650
        self._resize_window(440, 650)
        self.minsize(*self._clamp_size(420, 600))
        # Theme first, before any widget exists: no white flash and
        # even the missing-library screen follows dark/light.
        try:
            self.settings = merge_settings(load_settings())
        except Exception:
            self.settings = merge_settings(None)
        self.theme = self.settings["theme"]
        # Only a mic the user explicitly selected (or started with) is
        # persisted; auto-detected combobox values are not.
        self._explicit_mic_name = self.settings["input_device_name"]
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
        self.title_label.pack(pady=(10, 0))
        self.subtitle_label = tk.Label(
            self, text="", font=("Segoe UI", 10))
        self.subtitle_label.pack(pady=(1, 0))
        self.version_label = tk.Label(
            self, text=f"v{APP_VERSION}",
            font=("Segoe UI", 8))
        self.version_label.pack(pady=(1, 0))
        # Hero/status card: live wave, status, device line and the
        # one big Start/Stop button on a panel surface, so the
        # state of the app reads at a glance in both themes.
        self.hero_card = tk.Frame(self)
        self.hero_card._mn_surface = "panel"
        self.hero_card.pack(fill="x", padx=14, pady=(8, 4))
        # Animated header: gentle sound-wave bars + a sweeping strand.
        # Redrawn ~16x/sec on a small canvas - negligible CPU, and the
        # bars grow with the live clean-voice level while running.
        self.wave_canvas = tk.Canvas(
            self.hero_card, height=52, highlightthickness=0, bd=0)
        self.wave_canvas.pack(fill="x", padx=10, pady=(8, 0))
        # Hidden until a newer GitHub Release is found.
        self._update_info = None
        self._update_q = queue.Queue()
        self._update_dialog = None
        self._update_downloading = False
        self._pending_update_dialog = False
        self.update_btn = tk.Button(
            self, text="", font=("Segoe UI", 10, "bold"),
            bg="#1565c0", fg="white", activebackground="#0d47a1",
            activeforeground="white", relief="flat", bd=0,
            cursor="hand2", command=self._open_update)

        self.status = tk.Label(self.hero_card, text="",
                               font=("Segoe UI", 10),
                               wraplength=380, justify="center")
        self.status._mn_role = "muted"
        self.status._mn_surface = "panel"
        self.status.pack(padx=12, pady=(4, 0))
        self.device_info = tk.Label(self.hero_card, text="",
                                    font=("Segoe UI", 9),
                                    wraplength=380, justify="center")
        self.device_info._mn_surface = "panel"
        self.device_info.pack(padx=12, pady=(2, 0))
        self.start_btn = tk.Button(
            self.hero_card, text="Start", height=1,
            font=("Segoe UI", 16, "bold"), bg="#1a9e4b", fg="white",
            activebackground="#157a39", activeforeground="white",
            relief="flat", bd=0, cursor="hand2",
            command=self._start_stop)
        self.start_btn.pack(fill="x", padx=12, pady=(8, 10), ipady=7)

        self.mic_label_w = tk.Label(
            self, text="", font=("Segoe UI", 10, "bold"))
        self.mic_label_w.pack(anchor="w", padx=14, pady=(6, 2))
        self.in_box = ttk.Combobox(self, state="readonly")
        self.in_box.pack(fill="x", padx=14, pady=(0, 4))
        self.in_box.bind("<<ComboboxSelected>>", self._on_mic_selected)

        strength_row = tk.Frame(self)
        strength_row.pack(fill="x", padx=14, pady=(6, 0))
        self.strength_label = tk.Label(
            strength_row, text="", font=("Segoe UI", 10, "bold"))
        self.strength_label.pack(side="left")
        self.strength_value_label = tk.Label(
            strength_row, text="", font=("Segoe UI", 11, "bold"))
        self.strength_value_label._mn_role = "green"
        self.strength_value_label.pack(side="right")
        # One-tap presets: Natural keeps the most real voice,
        # Balanced is the default, Strong for very noisy rooms.
        # The slider below still allows any value in between.
        preset_row = tk.Frame(self)
        preset_row.pack(fill="x", padx=14, pady=(4, 0))
        self.preset_btns = []
        for value, key in ((55, "preset_natural"),
                           (75, "preset_balanced"),
                           (92, "preset_strong")):
            btn = tk.Button(
                preset_row, text="", font=("Segoe UI", 10, "bold"),
                relief="flat", bd=0, cursor="hand2",
                command=lambda v=value: self._set_preset(v))
            btn._mn_preset_key = key
            btn.pack(side="left", expand=True, fill="x", padx=3, ipady=3)
            self.preset_btns.append((value, btn))
        self.strength_var = tk.DoubleVar(value=float(self.settings["strength"]))
        scale = tk.Scale(self, from_=0, to=100, orient="horizontal",
                         variable=self.strength_var, showvalue=False,
                         command=lambda _v: self._apply(save=False))
        self.strength_scale = scale
        scale.pack(fill="x", padx=14, pady=(2, 0))
        # Save once when the slider is released, not on every tick.
        scale.bind("<ButtonRelease-1>", lambda _e: self._save())
        # Keyboard adjustment (arrows/Home/End/PageUp/PageDown) has no
        # button-release: apply + save on key release / focus out too.
        scale.bind("<KeyRelease>", lambda _e: self._apply(save=True))
        scale.bind("<FocusOut>", lambda _e: self._save())
        self.hint_label = tk.Label(
            self, text="", font=("Segoe UI", 9),
            wraplength=380, justify="left")
        self.hint_label.pack(anchor="w", padx=14, pady=(0, 2))
        self.clean_level_label = tk.Label(
            self, text="", font=("Segoe UI", 9))
        self.clean_level_label._mn_role = "muted"
        self.clean_level_label.pack(anchor="w", padx=14, pady=(2, 0))
        self.simple_meter = ttk.Progressbar(self, maximum=100)
        self.simple_meter.pack(fill="x", padx=14, pady=(2, 6))
        self._test_win = None
        self._test_before = None
        self._test_after = None
        self._test_recording = False
        # Noise test is the fastest way to hear the difference:
        # full-width accent button, impossible to miss.
        self.test_btn = tk.Button(
            self, text="", font=("Segoe UI", 11, "bold"),
            bg="#1565c0", fg="white", activebackground="#0d47a1",
            activeforeground="white", relief="flat", bd=0,
            cursor="hand2", command=self._open_noise_test)
        self.test_btn._mn_accent = True
        self.test_btn.pack(fill="x", padx=14, pady=(0, 2), ipady=4)

        bottom = tk.Frame(self)
        bottom.pack(side="bottom", fill="x", padx=14, pady=(4, 8))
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
        self.advanced_btn.pack(pady=(2, 2))

        # ---- Advanced view (hidden until toggled) ----
        adv = tk.Frame(self)
        self.advanced_frame = adv

        self.refresh_btn = tk.Button(adv, text="Refresh", command=self._refresh)
        self.refresh_btn.pack(pady=6)

        self.bypass_var = tk.BooleanVar(value=bool(self.settings["bypass"]))
        self.bypass_cb = tk.Checkbutton(
            adv, text="",
            variable=self.bypass_var,
            command=self._on_bypass_toggle)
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
        self._anim_id = self._schedule(60, self._animate)
        if sd is None:
            self._set_status("no_sounddevice", role="red")
            self.start_btn.config(state="disabled")
        if self.win_startup_var.get() and not self.settings.get(
                "windows_startup_opt_out"):
            self._set_windows_startup(True)  # path bodle gele fix hoye jabe
        self._start_tray()
        self._tick_id = self._schedule(100, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._close)
        if self._background and self._autostart:
            # Windows boot after Start: hidden in tray, engine on.
            # If user pressed Stop, _autostart is False and boot
            # launch must NOT turn it back on.
            if self.tray_icon is not None:
                self.withdraw()
            else:
                try:
                    self.iconify()  # tray fallback: taskbar only
                except Exception:
                    pass
        if self._autostart and sd is not None:
            self._set_status("status_auto", role="muted")
            self._schedule(300, self._auto_start)
        # Silent update check against GitHub Releases (background
        # thread; offline failure shows nothing).
        self._schedule(1500, lambda: self._check_update(manual=False))

    # ------------------------------------------------------------ helpers
    def _schedule(self, ms, cb):
        """Tracked after(): every pending id is remembered so exit /
        shutdown can cancel them all (no callbacks into a dead window,
        no leaked countdown/debounce timers)."""
        holder = {}

        def run():
            self._scheduled_ids.discard(holder.get("id"))
            if not self._closed:
                cb()
        run.__name__ = getattr(cb, "__name__", "after_cb")
        aid = self.after(ms, run)
        holder["id"] = aid
        self._scheduled_ids.add(aid)
        return aid

    def _cancel_scheduled(self, aid):
        if aid is None:
            return
        self._scheduled_ids.discard(aid)
        try:
            self.after_cancel(aid)
        except Exception:
            pass

    def _cancel_all_scheduled(self):
        for aid in list(getattr(self, "_scheduled_ids", ())):
            self._cancel_scheduled(aid)
        self._anim_id = self._tick_id = None
        self._mic_debounce_id = None

    def _set_status(self, key=None, role="muted", text=None, **fmt):
        """Set main status by string key (retranslatable on language
        toggle) or raw text (engine messages). Role is semantic so
        theme toggles recolour it correctly."""
        if key is not None:
            text = self.S(key).format(**fmt) if fmt else self.S(key)
            self._status_state = (key, fmt, role, None)
        else:
            self._status_state = (None, {}, role, text)
        try:
            self.status.config(text=text, fg=self._fg(self.status, role))
        except Exception:
            pass

    def _screen_size(self):
        try:
            return (int(self.winfo_screenwidth()),
                    int(self.winfo_screenheight()))
        except Exception:
            return (1920, 1080)

    def _clamp_size(self, w, h):
        """Never taller/wider than the screen (small laptop / scaled
        display): leave room for the taskbar/title bar."""
        sw, sh = self._screen_size()
        return (max(320, min(int(w), sw - 24)),
                max(300, min(int(h), sh - 72)))

    def _resize_window(self, w, h, win=None):
        w, h = self._clamp_size(w, h)
        target = win if win is not None else self
        try:
            target.geometry(f"{w}x{h}")
        except Exception:
            pass
        if win is None:
            self._win_w, self._win_h = w, h
        return w, h

    def _window_hidden(self):
        try:
            return not self.winfo_viewable()
        except Exception:
            return False

    # ------------------------------------------------------------ updates
    def _check_update(self, manual=False):
        if check_update_status is None:
            if manual:
                self._show_message("MuteNoise", self.S("update_fail"),
                               text_key="update_fail")
            return
        if self._update_checking:
            # In-flight guard: one check at a time. A manual click
            # during the silent startup check upgrades that check so
            # its result is still shown to the user.
            if manual:
                self._update_check_manual = True
            return
        self._update_checking = True
        self._update_check_manual = bool(manual)

        def work():
            # Worker thread: queue only, never after()/widgets.
            try:
                info, ok = check_update_status()
            except Exception:
                info, ok = None, False
            self._update_q.put(("check", info, ok))

        threading.Thread(target=work, daemon=True).start()

    def _update_result(self, info, manual, ok=True):
        if getattr(self, "_closed", False):
            return
        if info:
            self._update_info = info
            self.update_btn.config(
                text=self.S("update_available").format(v=info["version"]))
            if not self._banner_shown:
                self._banner_shown = True
                self.update_btn.pack(pady=(6, 0), padx=14, fill="x",
                                     after=self.version_label)
                # Grow the window for the banner instead of squeezing
                # the controls below it (clamped to screen height).
                self._resize_window(self._win_w, self._win_h + 48)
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

    def _open_update(self):
        # Banner click: in-app dialog, never the GitHub website.
        self._show_update_dialog()

    def _set_update_status(self, key, role="muted", **fmt):
        self._update_status_state = (key, fmt, role)
        if getattr(self, "_update_dialog", None) is not None:
            try:
                self._update_status.config(
                    text=self.S(key).format(**fmt) if fmt else self.S(key),
                    fg=self._fg(self._update_status, role))
            except Exception:
                pass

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
        self._resize_window(400, 430, win=win)
        win.minsize(*self._clamp_size(360, 380))
        try:
            win.transient(self)
        except Exception:
            pass
        win.config(bg=t["bg"])
        # X = Skip when idle, Cancel+close while downloading.
        win.protocol("WM_DELETE_WINDOW", self._skip_update)
        self._update_heading = tk.Label(
            win, text="\u2b06 " + self.S("update_heading").format(
                v=info["version"]), font=("Segoe UI", 15, "bold"),
            bg=t["bg"], fg=t["fg"])
        self._update_heading.pack(pady=(16, 2), padx=16)
        self._update_current = tk.Label(
            win, text=self.S("update_current").format(v=APP_VERSION),
            bg=t["bg"], fg=t["muted"])
        self._update_current._mn_role = "muted"
        self._update_current.pack(padx=16)
        self._update_whats = tk.Label(
            win, text=self.S("whats_new"),
            font=("Segoe UI", 10, "bold"), bg=t["bg"], fg=t["fg"],
            anchor="w")
        self._update_whats.pack(fill="x", padx=16, pady=(14, 4))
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
        self._update_status._mn_role = "muted"
        self._update_status.pack(padx=16, pady=(8, 0))
        btns = tk.Frame(win, bg=t["bg"])
        btns.pack(fill="x", padx=16, pady=14)
        self._skip_btn = tk.Button(
            btns, text=self.S("cancel" if self._update_downloading
                             else "skip_update"), width=12,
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
        if self._update_status_state:
            self._set_update_status(*self._update_status_state[:1],
                                    role=self._update_status_state[2],
                                    **self._update_status_state[1])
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

    def _cancel_update_download(self):
        """Cancel an in-flight download and close the dialog. The
        progress callback raises on its next chunk, so updater.py
        removes the .part file; a late done/error for this generation
        is ignored. Skip is NOT remembered - banner stays."""
        self._update_cancelled = True
        self._update_generation += 1
        self._update_downloading = False
        self._set_update_status("update_cancelled", role="orange")
        self._close_update_dialog()

    def _skip_update(self):
        if self._update_downloading:
            self._cancel_update_download()
            return
        if self._update_info:
            # Remember: never nag again for this version (a newer
            # one will still pop up; manual check still shows it).
            self.settings["skipped_update_version"] = \
                self._update_info["version"]
            self._save()
            if self._banner_shown:
                self._banner_shown = False
                self.update_btn.pack_forget()
                self._resize_window(self._win_w, self._win_h - 48)
        self._close_update_dialog()

    def _start_update_download(self):
        if self._update_downloading or not self._update_info:
            return
        if download_update is None or launch_installer is None:
            self._set_update_status("update_download_fail", role="red")
            return
        self._update_downloading = True
        self._update_cancelled = False
        self._update_generation += 1
        gen = self._update_generation
        # Skip becomes an enabled Cancel while downloading.
        self._skip_btn.config(state="normal", text=self.S("cancel"))
        self._update_now_btn.config(state="disabled")
        self._update_progress.pack(fill="x", padx=16, pady=(10, 0),
                                   before=self._update_status)
        self._update_progress["value"] = 0
        self._set_update_status("update_downloading", pct=0)
        info = dict(self._update_info)

        def progress(done, total):
            if self._update_cancelled or gen != self._update_generation:
                raise RuntimeError("update download cancelled")
            self._update_q.put(("progress", gen, done, total))

        def work():
            # Worker thread: queue only, never after()/widgets.
            try:
                path = download_update(info, progress_cb=progress)
                self._update_q.put(("done", gen, path))
            except Exception as exc:
                self._update_q.put(("error", gen, str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _handle_update_queue(self):
        """Drain the queue on the GUI thread. Progress events are
        coalesced: however many arrived, only the latest is painted
        once per tick."""
        latest_progress = None
        try:
            while True:
                item = self._update_q.get_nowait()
                kind = item[0]
                if kind == "check":
                    _k, info, ok = item
                    manual = self._update_check_manual
                    self._update_checking = False
                    self._update_check_manual = False
                    self._update_result(info, manual, ok)
                elif kind == "progress":
                    if item[1] == self._update_generation:
                        latest_progress = item  # coalesce, paint later
                elif kind == "done":
                    if item[1] == self._update_generation \
                            and not self._update_cancelled:
                        latest_progress = None
                        self._update_downloaded(item[2])
                elif kind == "error":
                    if item[1] != self._update_generation \
                            or self._update_cancelled:
                        continue
                    self._update_downloading = False
                    if self._update_dialog:
                        self._set_update_status(
                            "update_download_fail", role="red")
                        self._skip_btn.config(
                            state="normal", text=self.S("skip_update"))
                        self._update_now_btn.config(state="normal")
        except queue.Empty:
            pass
        if latest_progress is not None and self._update_dialog:
            _k, _gen, done, total = latest_progress
            pct = int(done * 100 / total) if total else 0
            self._update_progress["value"] = pct
            self._set_update_status("update_downloading", pct=pct)

    def _update_downloaded(self, path):
        if self._update_dialog:
            self._update_progress["value"] = 100
            self._set_update_status("update_installing")
        try:
            launch_installer(path, background=self.state() in ('withdrawn','iconic'))
        except Exception:
            self._update_downloading = False
            if self._update_dialog:
                self._set_update_status("update_download_fail", role="red")
                self._skip_btn.config(state="normal",
                                      text=self.S("skip_update"))
                self._update_now_btn.config(state="normal")
            return
        # Installer runs silently and relaunches MuteNoise; exit now
        # (keeping autostart settings) so it can replace the exe.
        self._schedule(600, self._shutdown_for_update)

    def _shutdown_for_update(self):
        self.running = False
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
        self._cancel_all_scheduled()
        try:
            self._save(warn=False)  # autostart/windows-startup kept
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
        """Retranslate EVERYTHING visible: main window, current status
        (by key), device line, tray menu and any open dialog."""
        self.subtitle_label.config(text=self.S("subtitle"))
        if getattr(self, "_start_busy", False):
            self.start_btn.config(text=self.S("status_starting"))
        else:
            self.start_btn.config(
                text=self.S("stop") if self.running else self.S("start"))
        state = getattr(self, "_status_state", None)
        if state and state[0] is not None:
            self._set_status(state[0], role=state[2], **state[1])
        elif not state and not self.running:
            self._set_status("status_off", role="muted")
        # raw engine status text is left as-is (not ours to translate)
        self.strength_label.config(text=self.S("strength"))
        for _value, btn in getattr(self, "preset_btns", []):
            btn.config(text=self.S(btn._mn_preset_key))
        self.clean_level_label.config(text=self.S("clean_level"))
        self._refresh_strength_ui()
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
        if self.running:
            vad = 0.0
            try:
                vad = float(self.engine.vad)
            except Exception:
                pass
            self.vad_label.config(
                text=self.S("vad") + (self.S("vad_yes") if vad > 0.5
                                      else self.S("vad_no")),
                fg=self._fg(self.vad_label,
                            "green" if vad > 0.5 else "muted"))
        else:
            self.vad_label.config(text=self.S("vad") + "-",
                                  fg=self._fg(self.vad_label, "muted"))
        self.donate_btn.config(text=self.S("donate"))
        self.test_btn.config(text=self.S("noise_test"))
        self.check_update_btn.config(text=self.S("check_update"))
        if getattr(self, "_update_info", None):
            self.update_btn.config(text=self.S("update_available").format(
                v=self._update_info["version"]))
        self.lang_btn.config(text="English" if self.lang == "bn" else "বাংলা")
        self.theme_btn.config(
            text=self.S("light_mode" if self.theme == "dark"
                        else "dark_mode"))
        try:
            self._update_device_info()
        except Exception:
            pass
        self._retranslate_dialogs()
        # Tray menu labels are callables reading S(); ask pystray to
        # repaint them in the new language.
        if getattr(self, "tray_icon", None) is not None:
            try:
                self.tray_icon.update_menu()
            except Exception:
                pass

    def _retranslate_dialogs(self):
        # Donate dialog
        if getattr(self, "donate_win", None) is not None:
            try:
                self.donate_win.title(self.S("donate_title"))
                self._donate_title_label.config(text=self.S("donate_title"))
                self._donate_text_label.config(text=self.S("donate_text"))
                self.donate_mfs_btn.config(text=self.S("pay_mfs"))
                self.donate_crypto_btn.config(text=self.S("pay_crypto"))
                self._donate_note.config(text=self.S("donate_note"))
                self._donate_sponsors_btn.config(text=self.S("sponsors"))
                self._donate_vb_label.config(text=self.S("vb_credit"))
                self._donate_vb_btn.config(text=self.S("vb_support"))
                self._donate_close_btn.config(text=self.S("close"))
            except Exception:
                pass
        # Update dialog
        if getattr(self, "_update_dialog", None) is not None \
                and getattr(self, "_update_info", None):
            try:
                info = self._update_info
                self._update_dialog.title(self.S("update_title"))
                self._update_heading.config(
                    text="\u2b06 " + self.S("update_heading").format(
                        v=info["version"]))
                self._update_current.config(
                    text=self.S("update_current").format(v=APP_VERSION))
                self._update_whats.config(text=self.S("whats_new"))
                self._skip_btn.config(text=self.S(
                    "cancel" if self._update_downloading
                    else "skip_update"))
                self._update_now_btn.config(text=self.S("update_now"))
                if not info.get("notes"):
                    self._update_notes.config(state="normal")
                    self._update_notes.delete("1.0", "end")
                    self._update_notes.insert(
                        "1.0", self.S("update_notes_fallback"))
                    self._update_notes.config(state="disabled")
                if self._update_status_state:
                    key, fmt, role = self._update_status_state
                    self._set_update_status(key, role=role, **fmt)
            except Exception:
                pass
        # Noise-test dialog
        if getattr(self, "_test_win", None) is not None:
            try:
                self._test_win.title(self.S("test_title"))
                self._test_title_label.config(text=self.S("test_title"))
                self._test_hint_label.config(text=self.S("test_hint"))
                self._test_record_btn.config(text=self.S("test_record"))
                self._test_close_btn.config(text=self.S("close"))
                self._refresh_test_play_buttons()
                if self._test_status_state:
                    key, fmt, role = self._test_status_state
                    self._set_test_status(key, role=role, **fmt)
            except Exception:
                pass
        # Message dialog (friendly errors re-localize from the exc)
        if getattr(self, "_message_win", None) is not None:
            try:
                if getattr(self, "_message_text_key", None):
                    self._message_text = self.S(self._message_text_key)
                    self._message_label.config(text=self._message_text)
                elif getattr(self, "_message_exc", None) is not None:
                    self._message_text = friendly_error(
                        self._message_exc, self.lang)
                    self._message_label.config(text=self._message_text)
                    self._message_win.title(self.S("problem_title"))
                    self._message_title_label.config(
                        text=self.S("problem_title"))
                self._message_ok_btn.config(text=self.S("close"))
            except Exception:
                pass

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

    def _show_message(self, title, text, error=False, exc=None,
                      text_key=None):
        """Themed replacement for native messagebox (which stays
        white in dark mode). With exc=, the text re-localizes when
        the language toggles while the dialog is open."""
        self._message_text = text
        self._message_exc = exc
        self._message_text_key = text_key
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
        self._resize_window(400, 240, win=win)
        win.minsize(*self._clamp_size(340, 200))
        try:
            win.transient(self)
        except Exception:
            pass
        self._message_title_label = tk.Label(
            win, text=title, font=("Segoe UI", 14, "bold"))
        self._message_title_label.pack(pady=(16, 6), padx=16)
        msg = tk.Label(win, text=text, wraplength=360, justify="center")
        msg._mn_role = "red" if error else "fg"
        msg.pack(padx=16, pady=4, fill="both", expand=True)
        self._message_label = msg

        def close():
            self._message_win = None
            self._message_exc = None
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
                 "_message_ok_btn", "donate_qr_label")}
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
                    if id(w) in keep or getattr(w, "_mn_accent", False):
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
                        surface = t["panel"] if getattr(
                            w, "_mn_surface", None) == "panel" else t["bg"]
                        w.config(bg=surface, fg=t[role],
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
        try:
            self._highlight_donate_buttons()
        except Exception:
            pass
        try:
            self._refresh_presets()
        except Exception:
            pass

    # ------------------------------------------------------------ animation
    def _animate(self):
        """Header wave animation: bars breathe gently when idle and
        dance with the clean-voice level while running. Paused while
        the window is hidden in the tray (no drawing at all, slower
        wake-up just to notice it coming back)."""
        if self._closed:
            return
        hidden = self._window_hidden()
        if not hidden:
            try:
                self._draw_wave()
            except Exception:
                pass
        self._anim_id = self._schedule(500 if hidden else 60, self._animate)

    def _draw_wave(self):
        """Reuse canvas items: bars/strand/dot are created once and
        then only moved/recoloured - no delete+recreate churn."""
        c = self.wave_canvas
        t = THEMES[self.theme]
        try:
            width = c.winfo_width()
        except Exception:
            width = 0
        if not width or width < 50:
            width = 412
        height = 52
        mid = height / 2
        self._anim_phase += 0.18
        level = 0.0
        if self.running:
            try:
                level = min(1.0, float(self.engine.out_level) * 3.0)
            except Exception:
                level = 0.0
        bars = 40
        if not self._wave_items:
            bar_ids = [c.create_line(0, mid, 0, mid, width=3,
                                     capstyle="round")
                       for _ in range(bars)]
            strand_id = c.create_line(0, mid, width, mid, width=2,
                                      smooth=True)
            dot_id = c.create_oval(0, 0, 0, 0, outline="")
            self._wave_items = (bar_ids, strand_id, dot_id)
        bar_ids, strand_id, dot_id = self._wave_items
        gap = width / bars
        for i, item in enumerate(bar_ids):
            x = gap * (i + 0.5)
            wave = (math.sin(self._anim_phase + i * 0.55) * 0.5
                    + math.sin(self._anim_phase * 0.6 + i * 0.23) * 0.5)
            amp = 3 + abs(wave) * (5 + level * 18)
            c.coords(item, x, mid - amp, x, mid + amp)
            c.itemconfig(item, fill=t["wave"] if i % 3 else t["wave2"])
        points = []
        for i in range(25):
            x = width * i / 24
            y = mid + math.sin(self._anim_phase * 0.8 + i * 0.45) * 10
            points.extend([x, y])
        c.coords(strand_id, *points)
        c.itemconfig(strand_id, fill=t["strand"])
        if self.running:
            r = 4 + 2 * abs(math.sin(self._anim_phase))
            c.coords(dot_id, width - 18 - r, 8 - r / 2,
                     width - 18 + r, 8 + r / 2)
            c.itemconfig(dot_id, fill=t["wave"], state="normal")
        else:
            c.itemconfig(dot_id, state="hidden")

    # ------------------------------------------------------------ donate
    @staticmethod
    def _asset_path(name):
        for cand in (os.path.join(os.path.dirname(
                os.path.abspath(__file__)), name),
                os.path.join(getattr(sys, "_MEIPASS", ""), name)):
            if cand and os.path.exists(cand):
                return cand
        return None

    def _highlight_donate_buttons(self):
        """Active QR choice is visibly highlighted (accent fill);
        the inactive one follows the theme."""
        if getattr(self, "donate_win", None) is None:
            return
        t = THEMES[self.theme]
        for btn, kind in ((getattr(self, "donate_mfs_btn", None), "mfs_qr"),
                          (getattr(self, "donate_crypto_btn", None),
                           "crypto_qr")):
            if btn is None:
                continue
            try:
                if getattr(self, "_donate_kind", "mfs_qr") == kind:
                    btn.config(bg="#e91e63", fg="white",
                               activebackground="#c2185b",
                               activeforeground="white", relief="flat",
                               bd=0, highlightthickness=0)
                else:
                    btn.config(bg=t["button"], fg=t["fg"],
                               activebackground=t["button_active"],
                               activeforeground=t["fg"], relief="flat",
                               bd=0, highlightthickness=0)
            except Exception:
                pass

    def _close_donate(self):
        win, self.donate_win = self.donate_win, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _open_donate(self):
        if getattr(self, "donate_win", None) is not None:
            # Singleton: second click brings the open dialog forward.
            try:
                self.donate_win.lift()
                self.donate_win.focus_force()
                return
            except Exception:
                self.donate_win = None
        win = tk.Toplevel(self)
        self.donate_win = win
        win.title(self.S("donate_title"))
        self._resize_window(380, 660, win=win)
        win.minsize(*self._clamp_size(340, 480))
        win.protocol("WM_DELETE_WINDOW", self._close_donate)
        self._donate_title_label = tk.Label(
            win, text=self.S("donate_title"),
            font=("Segoe UI", 15, "bold"))
        self._donate_title_label.pack(pady=(12, 4))
        self._donate_text_label = tk.Label(
            win, text=self.S("donate_text"), wraplength=340,
            justify="center")
        self._donate_text_label.pack(padx=14)
        row = tk.Frame(win)
        row.pack(pady=10)
        # White background + padding = QR quiet zone, scannable in
        # dark mode too (theme walk must not recolour this label).
        self.donate_qr_label = tk.Label(win, text="", padx=10, pady=10,
                                        bg="white")
        self._donate_img = None

        def show(kind):
            path = self._asset_path(DONATE[kind])
            self._donate_kind = kind
            self._highlight_donate_buttons()
            if Image is not None and ImageTk is not None:
                try:
                    b64 = DONATE_B64.get(kind)
                    if b64:  # real embedded QR - always available in exe
                        img = Image.open(io.BytesIO(base64.b64decode(b64)))
                    elif path:
                        img = Image.open(path)
                    else:
                        raise FileNotFoundError(kind)
                    img = img.convert("RGB")
                    w, h = img.size
                    img = img.resize((300, max(1, int(h * 300 / w))))
                    # Pad with white quiet-zone border for scanners.
                    pad = 18
                    canvas = Image.new(
                        "RGB", (img.size[0] + 2 * pad,
                                img.size[1] + 2 * pad), "white")
                    canvas.paste(img, (pad, pad))
                    self._donate_img = ImageTk.PhotoImage(canvas)
                    self._donate_canvas_size = canvas.size
                    self.donate_qr_label.config(
                        image=self._donate_img, text="", bg="white")
                    return
                except Exception:
                    pass
            self.donate_qr_label.config(image="", text=path or kind,
                                        bg="white")

        self._donate_show = show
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
        self._donate_sponsors_btn = tk.Button(
            win, text=self.S("sponsors"),
            command=lambda: webbrowser.open(DONATE["sponsors_url"]))
        self._donate_sponsors_btn.pack(pady=2)
        # VB-Audio credit (donationware condition for bundling
        # VB-CABLE in the installer - keep clearly visible).
        self._donate_vb_label = tk.Label(
            win, text=self.S("vb_credit"),
            wraplength=340, justify="center")
        self._donate_vb_label._mn_role = "muted"
        self._donate_vb_label.pack(padx=14, pady=(8, 2))
        self._donate_vb_btn = tk.Button(
            win, text=self.S("vb_support"),
            command=lambda: webbrowser.open("https://www.vb-cable.com/"))
        self._donate_vb_btn.pack(pady=2)
        self._donate_close_btn = tk.Button(
            win, text=self.S("close"), command=self._close_donate)
        self._donate_close_btn.pack(pady=6)
        self._apply_theme()
        show("mfs_qr")

    # ------------------------------------------------------------ devices
    # ------------------------------------------------------------ noise test
    def _set_test_status(self, key, role="muted", **fmt):
        self._test_status_state = (key, fmt, role)
        if getattr(self, "_test_win", None) is not None:
            try:
                self._test_status.config(
                    text=self.S(key).format(**fmt) if fmt else self.S(key),
                    fg=self._fg(self._test_status, role))
            except Exception:
                pass

    def _open_noise_test(self):
        """Record 5s from the selected mic, play raw vs cleaned.
        Works without VB-CABLE: only a real mic + speakers needed."""
        if sd is None or process_recording is None:
            self._show_message("MuteNoise", self.S("test_fail"),
                               text_key="test_fail")
            return
        if self._test_win is not None:
            try:
                self._test_win.lift()
                self._test_win.focus_force()
                return
            except Exception:
                self._test_win = None
        win = tk.Toplevel(self)
        self._test_win = win
        win.title(self.S("test_title"))
        self._resize_window(400, 300, win=win)
        win.resizable(False, False)
        self._test_title_label = tk.Label(
            win, text=self.S("test_title"),
            font=("Segoe UI", 15, "bold"))
        self._test_title_label.pack(pady=(14, 4))
        self._test_hint_label = tk.Label(
            win, text=self.S("test_hint"), wraplength=360,
            justify="center")
        self._test_hint_label.pack(padx=16, pady=4)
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
            command=lambda: self._play_test(self._test_before, "before"))
        self._test_before_btn.pack(side="left", padx=4)
        self._test_after_btn = tk.Button(
            row, text=self.S("test_play_after"), state="disabled",
            command=lambda: self._play_test(self._test_after, "after"))
        self._test_after_btn.pack(side="left", padx=4)
        self._test_close_btn = tk.Button(
            win, text=self.S("close"), command=self._close_noise_test)
        self._test_close_btn.pack(pady=10)
        win.protocol("WM_DELETE_WINDOW", self._close_noise_test)
        self._refresh_test_play_buttons()
        self._apply_theme()

    def _close_noise_test(self):
        # Invalidate any in-flight recording/playback generation so a
        # late worker result can never touch a reopened dialog.
        self._test_generation += 1
        self._test_recording = False
        self._test_processing = False
        self._stop_test_playback()
        win, self._test_win = self._test_win, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _selected_mic(self):
        """(index, name) of the chosen real mic only - no CABLE /
        output requirement (noise test works before VB-CABLE)."""
        in_pos = self.in_box.current()
        if in_pos < 0 or in_pos >= len(getattr(self, "in_devs", [])):
            raise ValueError("Select a microphone first.")
        return self.in_devs[in_pos]

    def _start_noise_test(self):
        if self._test_recording or self._test_processing:
            return
        try:
            in_dev, _in_name = self._selected_mic()
        except Exception:
            self._set_test_status("test_fail", role="red")
            return
        self._stop_test_playback()
        self._test_generation += 1
        gen = self._test_generation
        self._test_recording = True
        self._test_record_btn.config(state="disabled")
        self._test_before_btn.config(state="disabled")
        self._test_after_btn.config(state="disabled")
        strength = self.strength_var.get() / 100.0
        for left in (5, 4, 3, 2, 1):
            self._schedule((5 - left) * 1000,
                        lambda s=left, g=gen:
                        self._test_countdown(g, s))

        def work():
            # Worker thread: queue only, never after()/widgets.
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
                self._test_q.put(("processing", gen))
                denoiser = RNNoise(strength=strength) \
                    if RNNoise is not None else None
                try:
                    before, after = process_recording(
                        x, sr, strength=strength, denoiser=denoiser)
                finally:
                    if denoiser is not None:
                        denoiser.close()
                self._test_q.put(("done", gen, before, after))
            except Exception:
                self._test_q.put(("failed", gen))

        threading.Thread(target=work, daemon=True).start()

    def _test_countdown(self, gen, left):
        if gen != self._test_generation or self._test_win is None \
                or not self._test_recording:
            return
        self._set_test_status("test_recording", role="red", s=left)

    def _handle_test_queue(self):
        try:
            while True:
                item = self._test_q.get_nowait()
                kind, gen = item[0], item[1]
                if gen != self._test_generation:
                    continue  # stale recording (closed/restarted)
                if kind == "processing":
                    self._test_recording = False
                    self._test_processing = True
                    self._set_test_status("test_processing", role="orange")
                elif kind == "done":
                    self._noise_test_done(item[2], item[3])
                elif kind == "failed":
                    self._noise_test_failed()
        except queue.Empty:
            pass

    def _noise_test_done(self, before, after):
        self._test_recording = False
        self._test_processing = False
        self._test_before, self._test_after = before, after
        if self._test_win is None:
            return
        self._set_test_status("test_done", role="green")
        self._test_record_btn.config(state="normal")
        self._refresh_test_play_buttons()

    def _noise_test_failed(self):
        self._test_recording = False
        self._test_processing = False
        if self._test_win is None:
            return
        self._set_test_status("test_fail", role="red")
        self._test_record_btn.config(state="normal")
        self._refresh_test_play_buttons()

    def _default_output_device(self):
        """System default output for playback, unless that default is
        a virtual device (CABLE Input) - then first real output.
        Never play the test into the virtual mic."""
        outs = getattr(self, "out_devs", []) or list_devices("out")
        default_idx = None
        try:
            dev = sd.default.device
            default_idx = int(dev[1]) if isinstance(
                dev, (list, tuple)) else int(dev)
        except Exception:
            default_idx = None
        if default_idx is not None:
            for idx, name in outs:
                if idx == default_idx and not is_virtual_device(name):
                    return idx
        for idx, name in outs:
            if not is_virtual_device(name):
                return idx
        return None

    def _refresh_test_play_buttons(self):
        if getattr(self, "_test_win", None) is None:
            return
        busy = self._test_recording or self._test_processing
        for btn, which, key, audio in (
                (self._test_before_btn, "before", "test_play_before",
                 self._test_before),
                (self._test_after_btn, "after", "test_play_after",
                 self._test_after)):
            try:
                btn.config(
                    text=self.S("test_stop_playback")
                    if self._test_playing == which else self.S(key),
                    state="disabled" if busy or audio is None
                    else "normal")
            except Exception:
                pass

    def _stop_test_playback(self):
        self._test_play_token += 1
        was = self._test_playing
        self._test_playing = None
        if was is not None and sd is not None:
            try:
                sd.stop()
            except Exception:
                pass
        self._refresh_test_play_buttons()

    def _play_test(self, audio, which=None):
        """Playback controller: press again (or the other button, or
        Record/Close) to stop. Only one clip plays at a time."""
        if audio is None or sd is None:
            return
        if which is not None and self._test_playing == which:
            self._stop_test_playback()
            return
        self._stop_test_playback()
        out_dev = self._default_output_device()
        self._test_playing = which
        self._test_play_token += 1
        token = self._test_play_token
        self._refresh_test_play_buttons()
        # Auto-reset the Stop label when the 5s clip ends.
        self._schedule(5300, lambda: self._test_playback_ended(token))

        def work():
            try:
                sd.stop()
                sd.play(audio, 48000, device=out_dev)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _test_playback_ended(self, token):
        if token == self._test_play_token:
            self._test_playing = None
            self._refresh_test_play_buttons()

    def _toggle_advanced(self):
        self.advanced_open = not self.advanced_open
        banner = 48 if getattr(self, "_banner_shown", False) else 0
        if self.advanced_open:
            self.advanced_frame.pack(fill="x")
            self.advanced_btn.config(text=self.S("advanced") + " -")
            self._resize_window(480, 930 + banner)
            self.minsize(*self._clamp_size(440, 700))
        else:
            self.advanced_frame.pack_forget()
            self.advanced_btn.config(text=self.S("advanced") + " +")
            self._resize_window(440, 650 + banner)
            self.minsize(*self._clamp_size(420, 600))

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
            _in_dev, in_name = self._selected_mic()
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
            self._set_status("no_device", role="red")
        elif not any("cable input" in n.lower() for _, n in self.out_devs):
            self._set_status("no_cable", role="red")
        elif not self.running:
            self._set_status("status_off", role="muted")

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
        """Selecting a mic auto-starts processing (restart if running),
        debounced: rapid combobox changes collapse into one restart
        with the final mic. This is an explicit selection, so it is
        the one case where the mic name is persisted."""
        try:
            _dev, name = self._selected_mic()
            self._explicit_mic_name = name
        except Exception:
            pass
        self._update_device_info()
        self._save()
        if self._mic_debounce_id is not None:
            self._cancel_scheduled(self._mic_debounce_id)
        self._mic_debounce_id = self._schedule(
            300, self._apply_mic_selection)

    def _apply_mic_selection(self):
        self._mic_debounce_id = None
        if self._closed or self._start_busy:
            return
        self._restart_engine()

    def _restart_engine(self):
        if self.running:
            try:
                self.engine.stop()
            except Exception:
                pass
            self.running = False
            self._start_stop(restart=True)
        else:
            self._start_stop()

    # ------------------------------------------------------------ control
    def _apply(self, save=False):
        self.engine.set_strength(self.strength_var.get() / 100.0)
        self.engine.set_bypass(self.bypass_var.get())
        self._refresh_strength_ui()
        if save:
            self._save()

    def _set_preset(self, value):
        """One-tap strength preset (Natural/Balanced/Strong)."""
        self.strength_var.set(float(value))
        self._apply(save=True)

    def _refresh_strength_ui(self):
        try:
            value = int(round(float(self.strength_var.get())))
        except Exception:
            value = 75
        try:
            self.strength_value_label.config(text=f"{value}%")
        except Exception:
            pass
        self._refresh_presets()

    def _refresh_presets(self):
        """Highlight the preset nearest the current strength (when
        close to it); inactive presets follow the theme."""
        t = THEMES[getattr(self, "theme", "light")]
        try:
            value = float(self.strength_var.get())
        except Exception:
            value = 75.0
        for preset, btn in getattr(self, "preset_btns", []):
            try:
                if abs(value - preset) <= 7:
                    btn._mn_accent = True
                    btn.config(bg="#1a9e4b", fg="white",
                               activebackground="#157a39",
                               activeforeground="white",
                               relief="flat", bd=0,
                               highlightthickness=0)
                else:
                    btn._mn_accent = False
                    btn.config(bg=t["button"], fg=t["fg"],
                               activebackground=t["button_active"],
                               activeforeground=t["fg"],
                               relief="flat", bd=0,
                               highlightthickness=0)
            except Exception:
                pass

    def _on_bypass_toggle(self):
        self._apply(save=True)
        # Visible feedback: bypass means raw voice, no suppression.
        if self.bypass_var.get():
            self._set_status("bypass_on", role="orange")
        else:
            self._set_status("bypass_off",
                             role="green" if self.running else "muted")

    def _save(self, warn=True):
        """Persist settings. The mic name written is the explicitly
        selected one - auto-detected combobox values from _refresh
        are never silently persisted. Returns True on success; on
        failure warns (once until a save succeeds again)."""
        try:
            _in, (_out_dev, out_name) = self._selected()
        except Exception:
            out_name = self.settings.get("output_device_name",
                                         "CABLE Input")
        self.settings.update({
            "input_device_name": getattr(self, "_explicit_mic_name", "")
            or "",
            "output_device_name": out_name,
            "strength": int(self.strength_var.get()),
            "bypass": bool(self.bypass_var.get()),
            "autostart": bool(self._autostart),
            "windows_startup": bool(self.win_startup_var.get()),
            "startup_auto_enabled": bool(
                self.settings.get("startup_auto_enabled")),
            "windows_startup_opt_out": bool(
                self.settings.get("windows_startup_opt_out")),
            "minimize_to_tray": bool(self.tray_var.get()),
            "mic_on_demand": bool(self.on_demand_var.get()),
            "language": self.lang,
            "theme": self.theme,
            "virtual_mic_original": str(
                self.settings.get("virtual_mic_original") or ""),
            "previous_default_mic_ids": dict(
                self.settings.get("previous_default_mic_ids") or {}),
            "skipped_update_version": str(
                self.settings.get("skipped_update_version") or ""),
        })
        try:
            ok = save_settings(self.settings)
        except Exception:
            ok = False
        if ok:
            self._save_warned = False
            return True
        if warn and not self._save_warned and not self._closed:
            self._save_warned = True
            self._set_status("save_fail", role="orange")
        return False

    def _set_running_ui(self, running):
        self.running = running
        self.start_btn.config(
            state="disabled" if self._start_busy else "normal",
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
            self._set_status("win_fail", role="red")
            return
        # An explicit uncheck is an opt-out: Start must never silently
        # re-enable Windows startup behind the user's back.
        self.settings["windows_startup_opt_out"] = not enabled
        self.settings["startup_auto_enabled"] = True
        saved = self._save()
        self._set_status("win_on" if enabled else "win_off",
                         role="muted")
        if not saved:
            self._set_status("save_fail", role="orange")

    def _turn_off_autostart(self):
        """Explicit Stop/Exit = OFF, including Windows boot autostart.
        Closing the window (X) does NOT call this - it minimizes to
        tray and keeps running. Next Start re-enables everything."""
        self._autostart = False
        try:
            # Keep the opt-out marker across Stop: startup_auto_enabled
            # stays True so the next Start does not re-enable a Windows
            # startup the user explicitly unchecked.
            if not self.settings.get("windows_startup_opt_out"):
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
            self._restart_engine()  # new mode applies immediately

    def _start_stop(self, auto=False, restart=False):
        if self._start_busy or self._closed:
            return
        if self.running:
            # Explicit Stop = fully OFF (autostart + Windows startup).
            self._start_busy = True
            self.start_btn.config(state="disabled")
            try:
                self.engine.stop()
            except Exception:
                pass
            finally:
                self._start_busy = False
            self._restore_default_mic()
            restore_virtual_mic_name(self.settings.get("virtual_mic_original"))
            self._turn_off_autostart()
            saved = self._save()
            self._set_running_ui(False)
            self._set_status("status_stopped", role="muted")
            if not saved:
                self._set_status("save_fail", role="orange")
            self.vad_label.config(text=self.S("vad") + "-",
                                  fg=self._fg(self.vad_label, "muted"))
            return
        # Busy state: Start disabled + "Starting…" painted before the
        # (possibly slow) device open, so double-clicks can't stack.
        self._start_busy = True
        self.start_btn.config(state="disabled",
                              text=self.S("status_starting"))
        self._set_status("status_starting", role="muted")
        try:
            self.update_idletasks()
        except Exception:
            pass
        try:
            (in_dev, in_name), (out_dev, out_name) = self._selected()
            self.engine.start(
                in_dev, out_dev,
                strength=self.strength_var.get() / 100.0,
                bypass=self.bypass_var.get(),
                in_name=in_name, out_name=out_name,
                on_demand=bool(self.on_demand_var.get()))
        except Exception as e:
            self._start_busy = False
            # Full cleanup of any partial start. On a restart failure
            # the old session is gone too: restore the real default
            # mic / virtual name and clear autostart, exactly like
            # Stop, instead of leaving Windows pointing at a dead
            # virtual mic with a "Stop" button.
            try:
                self.engine.stop()
            except Exception:
                pass
            if restart:
                self._restore_default_mic()
                restore_virtual_mic_name(
                    self.settings.get("virtual_mic_original"))
                self._turn_off_autostart()
                self._save(warn=False)
            self._set_running_ui(False)
            if auto:
                self._set_status("auto_fail", role="red")
            else:
                self._set_status("auto_fail", role="red")
                self._show_message(self.S("problem_title"),
                                   friendly_error(e, self.lang),
                                   error=True, exc=e)
            return
        self._start_busy = False
        self._autostart = True
        if not auto:
            # Pressing Start / selecting a mic is explicit: remember
            # this mic. Auto-start never rewrites the saved mic.
            self._explicit_mic_name = in_name
        original = rename_virtual_mic()
        default_ok = self._activate_default_mic()
        if original and not self.settings.get("virtual_mic_original"):
            self.settings["virtual_mic_original"] = original
        # First Start ever: turn on Windows auto-start too, so next
        # PC boot MuteNoise runs hidden in tray, engine on, no window
        # and no re-selecting. Only once, and never if the user has
        # explicitly opted out of Windows startup.
        if not self.settings.get("startup_auto_enabled") \
                and not self.settings.get("windows_startup_opt_out"):
            self.settings["startup_auto_enabled"] = True
            if self._set_windows_startup(True):
                self.win_startup_var.set(True)
        saved = self._save()
        self._set_running_ui(True)
        self._default_ok = default_ok
        self._shown_waiting = bool(self.engine.mic_waiting)
        self._set_status(
            "status_waiting" if self._shown_waiting else
            "status_running" if default_ok
            else "status_running_manual", role="green")
        if not saved:
            self._set_status("save_fail", role="orange")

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
            # Callable labels: tray menu follows language + running
            # state without rebuilding the icon.
            menu = pystray.Menu(
                pystray.MenuItem(lambda _i: self.S("tray_open"),
                                 lambda *_a: self._cmd_q.put("open"),
                                 default=True),
                pystray.MenuItem(
                    lambda _i: self.S("stop") if self.running
                    else self.S("start"),
                    lambda *_a: self._cmd_q.put("start_stop")),
                pystray.MenuItem(lambda _i: self.S("tray_exit"),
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
            self._schedule(400, self._show_update_dialog)

    def _handle_cmd(self, cmd):
        if cmd == "open":
            self._show_window()
        elif cmd == "start_stop":
            self._start_stop()
        elif cmd == "exit":
            self._exit_app()

    def _tick(self):
        """GUI-thread pump for every worker queue. try/finally: the
        next tick is always scheduled (unless closed), even if a
        handler raises - one bad message must not freeze the UI."""
        if self._closed:
            return
        try:
            try:
                self._handle_update_queue()
            except Exception:
                pass
            try:
                self._handle_test_queue()
            except Exception:
                pass
            try:
                while True:
                    self._handle_cmd(self._cmd_q.get_nowait())
                    if self._closed:
                        return
            except queue.Empty:
                pass
            except Exception:
                pass
            try:
                while True:
                    msg, ok = self._status_q.get_nowait()
                    self._set_status(
                        text=msg, role="green" if ok else "orange")
            except queue.Empty:
                pass
            except Exception:
                pass
            if self._window_hidden():
                return  # meters/VAD paused while hidden in tray
            try:
                self.in_meter["value"] = min(
                    100, self.engine.in_level * 300)
                self.simple_meter["value"] = min(
                    100, self.engine.out_level * 300)
                self.out_meter["value"] = min(
                    100, self.engine.out_level * 300)
            except Exception:
                pass
            if self.running:
                try:
                    waiting = bool(self.engine.mic_waiting)
                    if waiting != getattr(self, "_shown_waiting", False):
                        self._shown_waiting = waiting
                        self._set_status(
                            "status_waiting" if waiting else
                            "status_running"
                            if getattr(self, "_default_ok", True)
                            else "status_running_manual", role="green")
                    vad = self.engine.vad
                    self.vad_label.config(
                        text=self.S("vad") + (
                            self.S("vad_yes") if vad > 0.5
                            else self.S("vad_no")),
                        fg=self._fg(self.vad_label,
                                    "green" if vad > 0.5 else "muted"))
                except Exception:
                    pass
        finally:
            if not self._closed:
                self._tick_id = self._schedule(100, self._tick)

    def _start_instance_server(self):
        """Listen for second launches and bring window to front.
        No SO_REUSEADDR (a second bind must fail, not share the port)
        and accept() times out so the thread notices shutdown."""
        import socket
        srv = None
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", INSTANCE_PORT))
            srv.listen(2)
            srv.settimeout(0.5)
        except OSError:
            if srv is not None:
                try:
                    srv.close()
                except Exception:
                    pass
            return False
        self._instance_srv = srv

        def serve():
            while not self._closed:
                try:
                    conn, _addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                with conn:
                    try:
                        conn.settimeout(1)
                        data = conn.recv(64)
                    except OSError:
                        data = b""
                if data:
                    self._cmd_q.put("open")
        threading.Thread(target=serve, daemon=True).start()
        return True

    def _close(self):
        """X button: NEVER clears autostart - only Stop / tray Exit
        do that. With tray: hide there. Tray unavailable: fall back
        to minimizing to the taskbar (still running, still
        autostart). Tray-close unchecked: close the app but keep
        autostart/Windows-startup settings exactly as they were."""
        if self._closed:
            return
        if self.tray_var.get():
            self._save(warn=False)
            if self.tray_icon is not None:
                self.withdraw()
            else:
                try:
                    self.iconify()
                except Exception:
                    self.withdraw()
            return
        self._shutdown(clear_autostart=False)

    def _shutdown(self, clear_autostart):
        self.running = False
        self._restore_default_mic()
        restore_virtual_mic_name(
            getattr(self, "settings", {}).get("virtual_mic_original"))
        if clear_autostart:
            self._turn_off_autostart()
        self._closed = True
        self._cancel_all_scheduled()
        srv = getattr(self, "_instance_srv", None)
        if srv is not None:
            try:
                srv.close()
            except Exception:
                pass
            self._instance_srv = None
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        if _ENGINE_ERROR is None:
            try:
                self._save(warn=False)
            except Exception:
                pass
            try:
                self.engine.stop()
            except Exception:
                pass
        self.destroy()

    def _exit_app(self):
        # Tray Exit is an explicit OFF (unlike X): no background run,
        # no Windows boot autostart, file unlocked so the old app can
        # be deleted/uninstalled.
        self._shutdown(clear_autostart=True)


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
    enable_dpi_awareness()
    if not acquire_single_instance():
        # Another MuteNoise is already running: ask it to show its
        # window and exit instead of stacking a second tray icon.
        notify_existing_instance()
        return
    if notify_existing_instance():
        return  # older instance (no mutex) brings its window front
    try:
        app = App(background="--background" in sys.argv)
        if not app._start_instance_server():
            # Port held by another instance: hand over and exit.
            notify_existing_instance()
            app._shutdown(clear_autostart=False)
            return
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
