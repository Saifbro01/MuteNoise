"""MuteNoise — live mic noise suppression for any Windows PC.

Mic -> RNNoise (AI) -> VB-CABLE Input (virtual mic).
Zoom/Discord/Meet-e mic hishebe "CABLE Output" select korte hobe.
Run: python app.py   (age README poro / read README first)
"""
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - shown to user in GUI
    sd = None

from engine import LiveEngine, load_settings, match_device, save_settings


def list_devices(kind):
    if sd is None:
        return []
    out = []
    for i, d in enumerate(sd.query_devices()):
        ch = d["max_input_channels"] if kind == "in" else d["max_output_channels"]
        if ch > 0:
            out.append((i, d["name"]))
    return out


def friendly_error(e):
    msg = str(e)
    low = msg.lower()
    if "rnnoise" in low and ("not found" in low or "paoa jay nai" in low):
        return ("rnnoise.dll paoa jay nai.\nsetup.bat chalao, tarpor abar try koro.\n\n"
                "rnnoise.dll not found. Run setup.bat, then try again.")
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
    return (f"Problem hoise / Something went wrong:\n{msg}\n\n"
            "Tip: Airbuds 'Hands-Free' mic select koro, output-e "
            "'CABLE Input' dao, tarpor Start chap dao.")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MuteNoise — Mic Noise Suppression")
        self.geometry("480x520")
        self.minsize(440, 480)
        self.settings = load_settings()
        self.engine = LiveEngine(on_status=self._engine_status)
        self.running = False
        pad = {"padx": 14, "pady": 5}

        tk.Label(self, text="MuteNoise", font=("Segoe UI", 18, "bold")).pack(pady=(12, 0))
        tk.Label(self, text="Mic-er noise komao, clean voice pathao").pack()

        tk.Label(self, text="Microphone (tomar asol mic / your real mic):").pack(anchor="w", **pad)
        self.in_box = ttk.Combobox(self, state="readonly", width=56)
        self.in_box.pack(**pad)

        tk.Label(self, text="Output (CABLE Input select koro):").pack(anchor="w", **pad)
        self.out_box = ttk.Combobox(self, state="readonly", width=56)
        self.out_box.pack(**pad)

        row = tk.Frame(self)
        row.pack(pady=6)
        tk.Button(row, text="⟳ Refresh", command=self._refresh).pack(side="left", padx=6)
        self.start_btn = tk.Button(row, text="▶ Start", width=14,
                                   command=self._start_stop)
        self.start_btn.pack(side="left", padx=6)

        self.bypass_var = tk.BooleanVar(value=bool(self.settings["bypass"]))
        tk.Checkbutton(
            self, text="Bypass (noise suppression off, asol voice jabe)",
            variable=self.bypass_var, command=self._apply).pack(anchor="w", **pad)

        tk.Label(self, text="Noise komanor level / Suppression strength:").pack(anchor="w", **pad)
        self.strength_var = tk.DoubleVar(value=float(self.settings["strength"]))
        tk.Scale(self, from_=0, to=100, orient="horizontal",
                 variable=self.strength_var,
                 command=lambda _v: self._apply()).pack(fill="x", **pad)
        tk.Label(self, text="Voice robot-er moto shonale 70-80% kore dao.",
                 fg="gray").pack(anchor="w", **pad)

        tk.Label(self, text="Mic level (asol):").pack(anchor="w", **pad)
        self.in_meter = ttk.Progressbar(self, maximum=100)
        self.in_meter.pack(fill="x", **pad)
        tk.Label(self, text="Clean voice level (output):").pack(anchor="w", **pad)
        self.out_meter = ttk.Progressbar(self, maximum=100)
        self.out_meter.pack(fill="x", **pad)
        self.vad_label = tk.Label(self, text="Voice dhora porche: —", fg="gray")
        self.vad_label.pack(anchor="w", **pad)

        self.status = tk.Label(self, text="Bondho ache. Start chap dao.",
                               fg="gray", wraplength=440, justify="left")
        self.status.pack(pady=10, **pad)

        self._refresh()
        if sd is None:
            self.status.config(
                text="sounddevice library nai. setup.bat chalao. / "
                     "Missing library — run setup.bat.", fg="red")
            self.start_btn.config(state="disabled")
        self.after(100, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ------------------------------------------------------------ devices
    def _refresh(self):
        self.in_devs = list_devices("in")
        self.out_devs = list_devices("out")
        self.in_box["values"] = [n for _, n in self.in_devs]
        self.out_box["values"] = [n for _, n in self.out_devs]
        pos = match_device(self.in_devs, self.settings["input_device_name"],
                           prefer_substr="hands-free")
        if pos is None and self.in_devs:
            pos = 0
        if pos is not None:
            self.in_box.current(pos)
        pos = match_device(self.out_devs, self.settings["output_device_name"],
                           prefer_substr="CABLE Input")
        if pos is None and self.out_devs:
            pos = 0
        if pos is not None:
            self.out_box.current(pos)
        if self.out_devs and not any("cable input" in n.lower()
                                     for _, n in self.out_devs):
            self.status.config(
                text="CABLE Input paoa jay nai — VB-CABLE install kore PC "
                     "restart dao (setup.bat dekho).", fg="red")

    def _selected(self):
        in_pos, out_pos = self.in_box.current(), self.out_box.current()
        if in_pos < 0 or out_pos < 0:
            raise ValueError("Mic ar output select koro age. / "
                             "Select a mic and output first.")
        return self.in_devs[in_pos], self.out_devs[out_pos]

    # ------------------------------------------------------------ control
    def _apply(self):
        self.engine.set_strength(self.strength_var.get() / 100.0)
        self.engine.set_bypass(self.bypass_var.get())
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
        })
        save_settings(self.settings)

    def _start_stop(self):
        if self.running:
            self.engine.stop()
            self.running = False
            self.start_btn.config(text="▶ Start")
            self.status.config(text="Bondho ache.", fg="gray")
            return
        try:
            (in_dev, in_name), (out_dev, out_name) = self._selected()
            self.engine.start(
                in_dev, out_dev,
                strength=self.strength_var.get() / 100.0,
                bypass=self.bypass_var.get(),
                in_name=in_name, out_name=out_name)
        except Exception as e:
            messagebox.showerror("MuteNoise — Problem", friendly_error(e))
            return
        self._save()
        self.running = True
        self.start_btn.config(text="■ Stop")
        self.status.config(
            text=f"Cholche! Mic {self.engine.in_sr}Hz → clean → "
                 f"{self.engine.out_sr}Hz. Zoom/Discord-e mic hishebe "
                 "'CABLE Output' select koro.", fg="green")

    def _engine_status(self, msg, ok=True):
        # called from watchdog thread; marshal to GUI thread
        self.after(0, lambda: self.status.config(
            text=msg, fg="green" if ok else "orange"))

    def _tick(self):
        self.in_meter["value"] = min(100, self.engine.in_level * 300)
        self.out_meter["value"] = min(100, self.engine.out_level * 300)
        if self.running:
            vad = self.engine.vad
            self.vad_label.config(
                text="Voice dhora porche: " + ("হ্যাঁ / Yes" if vad > 0.5 else "না / No"),
                fg="green" if vad > 0.5 else "gray")
        self.after(100, self._tick)

    def _close(self):
        self._save()
        self.engine.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
