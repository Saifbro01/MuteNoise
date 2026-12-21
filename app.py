"""MuteNoise - live mic noise suppression for any Windows PC.

Mic -> RNNoise (AI) -> VB-CABLE Input (virtual mic).
Zoom/Discord/Meet-e mic hishebe "CABLE Output" select korte hobe.
Run: python app.py   (age README poro / read README first)
"""
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:  # tray optional: app still works without it
    pystray = None
    Image = ImageDraw = None

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - shown to user in GUI
    sd = None

try:
    from engine import LiveEngine, load_settings, match_device, save_settings
    _ENGINE_ERROR = None
except Exception as _e:  # e.g. numpy missing: show a dialog, not a traceback
    LiveEngine = load_settings = match_device = save_settings = None
    _ENGINE_ERROR = _e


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
    return wasapi_devs or all_devs


def friendly_error(e):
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
    return (f"Problem hoise / Something went wrong:\n{msg}\n\n"
            "Tip: Airbuds 'Hands-Free' mic select koro, output-e "
            "'CABLE Input' dao, tarpor Start chap dao.")


class App(tk.Tk):
    def __init__(self, background=False):
        super().__init__()
        self.title("MuteNoise - Mic Noise Suppression")
        self.geometry("440x420")
        self.minsize(420, 400)
        self._status_q = queue.Queue()
        self._cmd_q = queue.Queue()
        self._background = background
        self.tray_icon = None
        self._tick_id = None
        self._closed = False
        if _ENGINE_ERROR is not None:
            tk.Label(self, text="MuteNoise", font=("Segoe UI", 18, "bold")).pack(pady=20)
            tk.Label(self, wraplength=420, justify="left", fg="red", text=(
                "Library paoa jay nai. setup.bat chalao, tarpor abar try "
                "koro.\n\nMissing library - run setup.bat first.\n\n"
                f"Details: {_ENGINE_ERROR}")).pack(padx=20)
            return
        self.settings = load_settings()
        self.engine = LiveEngine(on_status=self._engine_status)
        self.running = False
        self.advanced_open = False
        # True after first Start (saved): relaunch auto-starts with the
        # same mic/output/strength, no selecting again. Stop clears it.
        self._autostart = bool(self.settings.get("autostart"))
        pad = {"padx": 14, "pady": 5}

        # ---- Simple view (default): just Start, status, strength ----
        # Mic (Hands-Free headset preferred) and output (CABLE Input)
        # are auto-detected in _refresh(); manual device choice, bypass
        # and meters live behind the Advanced toggle below.
        tk.Label(self, text="MuteNoise", font=("Segoe UI", 20, "bold")).pack(pady=(14, 0))
        tk.Label(self, text="Mic-er noise komao, clean voice pathao").pack()

        self.start_btn = tk.Button(
            self, text="Start", width=18, height=2,
            font=("Segoe UI", 16, "bold"), bg="#1a9e4b", fg="white",
            activebackground="#157a39", activeforeground="white",
            command=self._start_stop)
        self.start_btn.pack(pady=(16, 6))

        self.status = tk.Label(self, text="Bondho ache. Start chap dao.",
                               fg="gray", wraplength=400, justify="center")
        self.status.pack(padx=14, pady=4)
        self.device_info = tk.Label(self, text="", fg="gray",
                                    font=("Segoe UI", 9),
                                    wraplength=400, justify="center")
        self.device_info.pack(padx=14, pady=2)

        tk.Label(self, text="Noise komanor level / Suppression strength:").pack(anchor="w", **pad)
        self.strength_var = tk.DoubleVar(value=float(self.settings["strength"]))
        scale = tk.Scale(self, from_=0, to=100, orient="horizontal",
                         variable=self.strength_var,
                         command=lambda _v: self._apply(save=False))
        scale.pack(fill="x", **pad)
        # Save once when the slider is released, not on every tick.
        scale.bind("<ButtonRelease-1>", lambda _e: self._save())
        tk.Label(self, text="Voice robot-er moto shonale 70-80% kore dao.",
                 fg="gray").pack(anchor="w", **pad)

        self.advanced_btn = tk.Button(
            self, text="Advanced / Bistarito +", relief="flat", fg="gray",
            command=self._toggle_advanced)
        self.advanced_btn.pack(pady=(8, 4))

        # ---- Advanced view (hidden until toggled) ----
        adv = tk.Frame(self)
        self.advanced_frame = adv

        tk.Label(adv, text="Microphone (tomar asol mic / your real mic):").pack(anchor="w", **pad)
        self.in_box = ttk.Combobox(adv, state="readonly")
        self.in_box.pack(fill="x", **pad)
        self.in_box.bind("<<ComboboxSelected>>",
                         lambda _e: self._update_device_info())

        tk.Label(adv, text="Output (CABLE Input select koro):").pack(anchor="w", **pad)
        self.out_box = ttk.Combobox(adv, state="readonly")
        self.out_box.pack(fill="x", **pad)
        self.out_box.bind("<<ComboboxSelected>>",
                          lambda _e: self._update_device_info())

        self.refresh_btn = tk.Button(adv, text="Refresh", command=self._refresh)
        self.refresh_btn.pack(pady=6)

        self.bypass_var = tk.BooleanVar(value=bool(self.settings["bypass"]))
        tk.Checkbutton(
            adv, text="Bypass (noise suppression off, asol voice jabe)",
            variable=self.bypass_var,
            command=lambda: self._apply(save=True)).pack(anchor="w", **pad)

        self.win_startup_var = tk.BooleanVar(
            value=bool(self.settings.get("windows_startup")))
        tk.Checkbutton(
            adv,
            text="Windows start hole auto chalao (PC on hole MuteNoise khulbe)",
            variable=self.win_startup_var,
            command=self._on_windows_startup_toggle).pack(anchor="w", **pad)

        self.tray_var = tk.BooleanVar(
            value=bool(self.settings.get("minimize_to_tray", True)))
        tk.Checkbutton(
            adv,
            text="Close chaple tray-te lukabe (background-e cholte thakbe)",
            variable=self.tray_var,
            command=lambda: self._save()).pack(anchor="w", **pad)

        tk.Label(adv, text="Mic level (asol):").pack(anchor="w", **pad)
        self.in_meter = ttk.Progressbar(adv, maximum=100)
        self.in_meter.pack(fill="x", **pad)
        tk.Label(adv, text="Clean voice level (output):").pack(anchor="w", **pad)
        self.out_meter = ttk.Progressbar(adv, maximum=100)
        self.out_meter.pack(fill="x", **pad)
        self.vad_label = tk.Label(adv, text="Voice dhora porche: -", fg="gray")
        self.vad_label.pack(anchor="w", **pad)

        self._refresh()
        if sd is None:
            self.status.config(
                text="sounddevice library nai. setup.bat chalao. / "
                     "Missing library - run setup.bat.", fg="red")
            self.start_btn.config(state="disabled")
        if self.win_startup_var.get():
            self._set_windows_startup(True)  # path bodle gele fix hoye jabe
        self._start_tray()
        self._tick_id = self.after(100, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._close)
        if self._background:
            # Windows boot: hidden in tray, engine auto-starts.
            self._autostart = True
            if self.tray_icon is not None:
                self.withdraw()
        if self._autostart and sd is not None:
            self.status.config(text="Auto-start hocche...", fg="gray")
            self.after(300, self._auto_start)

    # ------------------------------------------------------------ devices
    def _toggle_advanced(self):
        self.advanced_open = not self.advanced_open
        if self.advanced_open:
            self.advanced_frame.pack(fill="x")
            self.advanced_btn.config(text="Advanced / Bistarito -")
            self.geometry("480x700")
            self.minsize(440, 640)
        else:
            self.advanced_frame.pack_forget()
            self.advanced_btn.config(text="Advanced / Bistarito +")
            self.geometry("440x420")
            self.minsize(420, 400)

    @staticmethod
    def _auto_pos(devs, prefers, saved_name, avoid=None, saved_first=False):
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
            if pos is not None:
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
            text=f"Mic: {in_name}\nOutput: {out_name}")

    def _refresh(self):
        if self.running:
            return
        self.in_devs = list_devices("in")
        self.out_devs = list_devices("out")
        self.in_box["values"] = [n for _, n in self.in_devs]
        self.out_box["values"] = [n for _, n in self.out_devs]
        pos = self._auto_pos(
            self.in_devs,
            ("hands-free", "airpods", "airbuds", "headset"),
            self.settings["input_device_name"], avoid="cable",
            saved_first=self._autostart)
        if pos is not None:
            self.in_box.current(pos)
        pos = self._auto_pos(
            self.out_devs, ("cable input",),
            self.settings["output_device_name"],
            saved_first=self._autostart)
        if pos is not None:
            self.out_box.current(pos)
        self._update_device_info()
        if not self.in_devs or not self.out_devs:
            self.status.config(
                text="Mic ba output device paoa jay nai. Device connect "
                     "kore Refresh chap dao.", fg="red")
        elif not any("cable input" in n.lower() for _, n in self.out_devs):
            self.status.config(
                text="CABLE Input paoa jay nai - VB-CABLE install kore PC "
                     "restart dao (setup.bat dekho).", fg="red")
        elif not self.running:
            self.status.config(text="Bondho ache. Start chap dao.", fg="gray")

    def _selected(self):
        in_pos, out_pos = self.in_box.current(), self.out_box.current()
        if in_pos < 0 or out_pos < 0 or in_pos >= len(self.in_devs) \
                or out_pos >= len(self.out_devs):
            raise ValueError("Mic ar output select koro age. / "
                             "Select a mic and output first.")
        return self.in_devs[in_pos], self.out_devs[out_pos]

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
            "minimize_to_tray": bool(self.tray_var.get()),
        })
        save_settings(self.settings)

    def _set_running_ui(self, running):
        self.running = running
        self.start_btn.config(
            text="Stop" if running else "Start",
            bg="#c0392b" if running else "#1a9e4b",
            activebackground="#96281b" if running else "#157a39")
        state = "disabled" if running else "readonly"
        self.in_box.config(state=state)
        self.out_box.config(state=state)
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
                text="Windows startup set hoilo na (Windows-ei kaj kore).",
                fg="red")
            return
        self._save()
        self.status.config(
            text=("Windows start hole MuteNoise auto khulbe."
                  if enabled else "Windows auto-start bondho."),
            fg="gray")

    def _start_stop(self, auto=False):
        if self.running:
            self.engine.stop()
            self._autostart = False
            self._save()
            self._set_running_ui(False)
            self.status.config(text="Bondho ache.", fg="gray")
            self.vad_label.config(text="Voice dhora porche: -", fg="gray")
            return
        try:
            (in_dev, in_name), (out_dev, out_name) = self._selected()
            self.engine.start(
                in_dev, out_dev,
                strength=self.strength_var.get() / 100.0,
                bypass=self.bypass_var.get(),
                in_name=in_name, out_name=out_name)
        except Exception as e:
            if auto:
                self.status.config(
                    text="Auto-start hoilo na. Mic connect kore Start "
                         "chap dao.", fg="red")
            else:
                messagebox.showerror("MuteNoise - Problem",
                                     friendly_error(e))
            return
        self._autostart = True
        self._save()
        self._set_running_ui(True)
        self.status.config(
            text=f"Cholche! Mic {self.engine.in_sr}Hz -> clean -> "
                 f"{self.engine.out_sr}Hz. Zoom/Discord-e mic hishebe "
                 "'CABLE Output' select koro.", fg="green")

    def _engine_status(self, msg, ok=True):
        # Called from the watchdog thread. Tkinter is NOT thread-safe, so
        # never touch widgets (or even after()) from here - queue it and
        # let _tick apply it on the GUI thread.
        self._status_q.put((msg, ok))

    # ------------------------------------------------------------ tray
    def _tray_image(self):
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
                                   fg="green" if ok else "orange")
        except queue.Empty:
            pass
        self.in_meter["value"] = min(100, self.engine.in_level * 300)
        self.out_meter["value"] = min(100, self.engine.out_level * 300)
        if self.running:
            vad = self.engine.vad
            self.vad_label.config(
                text="Voice dhora porche: " + ("Hae / Yes" if vad > 0.5 else "Na / No"),
                fg="green" if vad > 0.5 else "gray")
        self._tick_id = self.after(100, self._tick)

    def _close(self):
        # X button: hide to tray, keep running in background.
        if (self.tray_icon is not None and self.tray_var.get()
                and not self._closed):
            self._save()
            self.withdraw()
            return
        self._exit_app()

    def _exit_app(self):
        self._closed = True
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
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


if __name__ == "__main__":
    App(background="--background" in sys.argv).mainloop()
