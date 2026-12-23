"""Headless GUI tests for MuteNoise app.py.

Real tkinter needs a display, so we mock tkinter + sounddevice and then
construct the real App. This catches the class of bug the user hit on
Windows (e.g. pack(pady=10, **pad) duplicate keyword) before shipping.

Run: python test_app_gui.py   (or pytest)
"""
import os
import sys
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- mocks
class FakeVar:
    def __init__(self, value=None):
        self._v = value

    def get(self):
        return self._v

    def set(self, v):
        self._v = v


class FakeWidget:
    def __init__(self, master=None, **kw):
        self.master = master
        self.children = []
        if master is not None and hasattr(master, "children"):
            master.children.append(self)
        self.kw = dict(kw)
        self.pack_kw = None
        self.packed = False
        self._current = -1
        self._items = {}

    def pack(self, **kw):
        # Duplicate keywords via **dict raise TypeError at the call site
        # before reaching here, exactly like real tkinter pack().
        self.pack_kw = kw
        self.packed = True

    def pack_forget(self):
        self.packed = False

    def config(self, **kw):
        self.kw.update(kw)

    configure = config

    def bind(self, event, cb):
        self.kw.setdefault("_binds", {})[event] = cb

    def __setitem__(self, k, v):
        self._items[k] = v
        self.kw[k] = v

    def __getitem__(self, k):
        return self._items.get(k)

    def winfo_children(self):
        return list(self.children)

    def option_add(self, pattern, value):
        self.kw.setdefault("_options", {})[pattern] = value

    def winfo_id(self):
        return 12345

    def update_idletasks(self):
        pass

    def winfo_width(self):
        return 412

    def insert(self, index, text):
        self.kw["inserted"] = text

    def yview(self, *a):
        pass

    def set(self, *a):
        pass

    def transient(self, master=None):
        self.kw["transient"] = master

    def winfo_viewable(self):
        return not self.kw.get("withdrawn", False)

    def current(self, pos=None):
        if pos is None:
            return self._current
        self._current = pos


class FakeCanvas(FakeWidget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.shapes = []

    def delete(self, *a):
        self.shapes = []

    def create_line(self, *a, **kw):
        self.shapes.append(("line", a, kw))
        return len(self.shapes)

    def create_oval(self, *a, **kw):
        self.shapes.append(("oval", a, kw))
        return len(self.shapes)


class FakeTk(FakeWidget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self._after = {}
        self._after_seq = 0
        self.destroyed = False
        self.protocol_handlers = {}

    def title(self, t):
        self.kw["title"] = t

    def iconphoto(self, default, image):
        self.kw["iconphoto"] = image

    def geometry(self, g):
        self.kw["geometry"] = g

    def minsize(self, w, h):
        self.kw["minsize"] = (w, h)

    def resizable(self, w, h):
        self.kw["resizable"] = (w, h)

    def lift(self):
        self.kw["lifted"] = True

    def after(self, ms, cb):
        self._after_seq += 1
        self._after[self._after_seq] = cb
        return self._after_seq

    def after_cancel(self, aid):
        self._after.pop(aid, None)

    def protocol(self, name, cb):
        self.protocol_handlers[name] = cb

    def destroy(self):
        self.destroyed = True

    def withdraw(self):
        self.kw["withdrawn"] = True

    def deiconify(self):
        self.kw["withdrawn"] = False

    def lift(self):
        self.kw["lifted"] = True

    def focus_force(self):
        self.kw["focused"] = True

    def mainloop(self):
        pass


def _install_mocks():
    tk = types.ModuleType("tkinter")
    tk.Tk = FakeTk
    tk.Toplevel = FakeTk
    for name in ("Label", "Button", "Frame", "Checkbutton", "Scale",
                 "Text", "Scrollbar"):
        setattr(tk, name, type(name, (FakeWidget,), {}))
    tk.Canvas = FakeCanvas
    tk.BooleanVar = FakeVar
    tk.DoubleVar = FakeVar
    messagebox = types.ModuleType("tkinter.messagebox")
    messagebox.errors = []
    messagebox.showerror = lambda t, m: messagebox.errors.append((t, m))
    messagebox.showinfo = lambda t, m: messagebox.errors.append((t, m))
    ttk = types.ModuleType("tkinter.ttk")
    ttk.Combobox = FakeWidget
    ttk.Progressbar = FakeWidget
    ttk.Scrollbar = FakeWidget

    class FakeStyle:
        def __init__(self, master=None):
            self.configured = {}

        def theme_use(self, name):
            self.theme = name

        def configure(self, name, **kw):
            self.configured[name] = kw

        def map(self, name, **kw):
            self.configured[name + ":map"] = kw

    ttk.Style = FakeStyle
    tk.messagebox = messagebox
    tk.ttk = ttk
    sys.modules["tkinter"] = tk
    sys.modules["tkinter.messagebox"] = messagebox
    sys.modules["tkinter.ttk"] = ttk

    # Fake pystray + PIL so tray code runs headless
    pystray = types.ModuleType("pystray")

    class FakeMenuItem:
        def __init__(self, text, action, default=False):
            self.text, self.action, self.default = text, action, default

    class FakeMenu:
        def __init__(self, *items):
            self.items = items

    class FakeIcon:
        instances = []

        def __init__(self, name, image, title, menu):
            self.name, self.image = name, image
            self.title, self.menu = title, menu
            self.ran = False
            self.stopped = False
            FakeIcon.instances.append(self)

        def run(self):
            self.ran = True

        def stop(self):
            self.stopped = True

    pystray.MenuItem, pystray.Menu, pystray.Icon = (
        FakeMenuItem, FakeMenu, FakeIcon)
    sys.modules["pystray"] = pystray

    pil = types.ModuleType("PIL")
    image_mod = types.ModuleType("PIL.Image")
    draw_mod = types.ModuleType("PIL.ImageDraw")

    class FakeImage:
        size = (600, 700)

        def convert(self, mode):
            return self

        def resize(self, size):
            self.resized = size
            return self

    image_mod.open = lambda path: FakeImage()
    image_mod.new = lambda *a, **k: FakeImage()

    class FakeDraw:
        def ellipse(self, *a, **k):
            pass

        def rectangle(self, *a, **k):
            pass

        def arc(self, *a, **k):
            pass

    draw_mod.Draw = lambda img: FakeDraw()
    imagetk_mod = types.ModuleType("PIL.ImageTk")

    class FakePhotoImage:
        def __init__(self, image):
            self.image = image

    imagetk_mod.PhotoImage = FakePhotoImage
    pil.Image, pil.ImageDraw, pil.ImageTk = image_mod, draw_mod, imagetk_mod
    sys.modules["PIL.ImageTk"] = imagetk_mod
    sys.modules["PIL"] = pil
    sys.modules["PIL.Image"] = image_mod
    sys.modules["PIL.ImageDraw"] = draw_mod

    sd = types.ModuleType("sounddevice")
    # Windows-style duplicate listing: same devices on MME (0) and WASAPI (1)
    sd._devices = [
        {"name": "Microphone (Realtek)", "max_input_channels": 2,
         "max_output_channels": 0, "hostapi": 0, "default_samplerate": 44100},
        {"name": "Headset (Airbuds Hands-Free)", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 1, "default_samplerate": 16000},
        {"name": "Microphone (Realtek)", "max_input_channels": 2,
         "max_output_channels": 0, "hostapi": 1, "default_samplerate": 48000},
        {"name": "CABLE Output (VB-Audio Virtual Cable)",
         "max_input_channels": 2, "max_output_channels": 0,
         "hostapi": 1, "default_samplerate": 48000},
        {"name": "Speakers (Realtek)", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 1, "default_samplerate": 48000},
        {"name": "CABLE Input (VB-Audio Virtual Cable)",
         "max_input_channels": 0, "max_output_channels": 2,
         "hostapi": 1, "default_samplerate": 48000},
        {"name": "CABLE Input (VB-Audio Virtual",  # MME truncated name
         "max_input_channels": 0, "max_output_channels": 2,
         "hostapi": 0, "default_samplerate": 44100},
    ]
    sd.query_devices = lambda index=None: (
        sd._devices[index] if index is not None else list(sd._devices))
    sd.query_hostapis = lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}]
    sys.modules["sounddevice"] = sd
    return tk, sd


_tk, _sd = _install_mocks()
sys.modules.pop("app", None)
import app as app_mod  # noqa: E402

_saved = []
_settings = {
    "input_device_name": "", "output_device_name": "CABLE Input",
    "strength": 90, "bypass": False,
    "autostart": False, "windows_startup": False,
    "minimize_to_tray": True, "language": "en", "theme": "light"}
app_mod.load_settings = lambda: dict(_settings)
app_mod.save_settings = lambda data: _saved.append(dict(data)) or True


class FakeEngine:
    def __init__(self):
        self.in_level = 0.2
        self.out_level = 0.1
        self.vad = 0.9
        self.in_sr = 16000
        self.out_sr = 48000
        self.started = None
        self.stopped = False
        self.strength = None
        self.bypass = None
        self.mic_waiting = False
        self.on_demand = None

    def start(self, in_dev, out_dev, strength=1.0, bypass=False,
              in_name="", out_name="", on_demand=False):
        self.started = (in_dev, out_dev, strength, bypass, in_name, out_name)
        self.on_demand = on_demand

    def stop(self):
        self.stopped = True

    def set_strength(self, v):
        self.strength = v

    def set_bypass(self, v):
        self.bypass = v


def _make_app(**over):
    _settings.update({
        "input_device_name": "", "output_device_name": "CABLE Input",
        "strength": 90, "bypass": False,
        "autostart": False, "windows_startup": False,
        "minimize_to_tray": True, "language": "en", "theme": "light"})
    _settings.update(over)
    a = app_mod.App()
    a.engine = FakeEngine()
    return a


# ---------------------------------------------------------------- tests
def test_app_constructs_and_selects_devices():
    a = _make_app()
    # WASAPI only: no MME duplicates / truncated names
    assert a.in_box["values"] == ["Headset (Airbuds Hands-Free)",
                                  "Microphone (Realtek)"], a.in_box["values"]
    # No output selector anywhere; virtual mics hidden from mic list
    assert not hasattr(a, "out_box")
    assert all("CABLE" not in v for v in a.in_box["values"])
    assert a.in_box["values"][a.in_box.current()].startswith("Headset")
    assert "CABLE Input" in a._selected()[1][1]  # automatic internally
    assert a.start_btn.kw["text"] == "Start"
    assert a.strength_var.get() == 90


def test_simple_view_default_advanced_hidden():
    a = _make_app()
    # Simple view: big Start, strength, status; advanced hidden
    assert a.advanced_open is False
    assert a.advanced_frame.packed is False
    assert a.start_btn.packed and a.start_btn.kw["text"] == "Start"
    assert a.start_btn.kw["font"][1] >= 16  # big button
    assert "Advanced" in a.advanced_btn.kw["text"]
    # Auto-detected devices shown as small text
    info = a.device_info.kw["text"]
    assert "Hands-Free" in info and "Mute Noise Microphone" in info, info
    # Toggle shows advanced (dropdowns/bypass/meters), toggle again hides
    a._toggle_advanced()
    assert a.advanced_open is True and a.advanced_frame.packed is True
    assert a.in_box.master is not a.advanced_frame  # mic select in simple view
    assert a.in_meter.master is a.advanced_frame
    a._toggle_advanced()
    assert a.advanced_open is False and a.advanced_frame.packed is False


def test_auto_select_prefers_handsfree_and_cable_over_saved():
    a = _make_app()
    # Old session saved Speakers/Realtek (user's screenshot case):
    # simple view must still auto-pick Hands-Free mic + CABLE Input.
    a.settings["input_device_name"] = "Microphone (Realtek)"
    a.settings["output_device_name"] = "Speakers (Realtek)"
    a._refresh()
    assert "Hands-Free" in a.in_box["values"][a.in_box.current()]
    assert "CABLE Input" in a._selected()[1][1]


def test_start_stop_cycle():
    a = _make_app()
    a._start_stop()
    assert a.running and a.engine.started is not None
    in_dev, out_dev, strength, bypass, in_name, out_name = a.engine.started
    assert "Hands-Free" in in_name and "CABLE Input" in out_name
    assert abs(strength - 0.9) < 1e-9 and bypass is False
    assert a.start_btn.kw["text"] == "Stop"
    assert a.in_box.kw["state"] == "readonly"  # mic changeable while running
    assert "Mute Noise Microphone" in a.status.kw["text"]
    a._start_stop()
    assert not a.running and a.engine.stopped
    assert a.start_btn.kw["text"] == "Start"
    assert a.in_box.kw["state"] == "readonly"


def test_start_sets_default_mic_stop_restores_it():
    a = _make_app()
    calls = []
    orig_act = app_mod.activate_default_mic
    orig_res = app_mod.restore_default_mic
    app_mod.activate_default_mic = lambda prev: (
        calls.append(("activate", prev)) or (True, {"0": "real-mic"}))
    app_mod.restore_default_mic = lambda prev: (
        calls.append(("restore", prev)) or True)
    try:
        _saved.clear()
        a._start_stop()
        assert a.running
        assert "default mic" in a.status.kw["text"]
        assert _saved[-1]["previous_default_mic_ids"] == {"0": "real-mic"}
        a._start_stop()  # Stop restores previous default
        assert calls == [("activate", {}),
                         ("restore", {"0": "real-mic"})], calls
        assert _saved[-1]["previous_default_mic_ids"] == {}
    finally:
        app_mod.activate_default_mic = orig_act
        app_mod.restore_default_mic = orig_res


def test_autostart_remembers_last_devices_and_starts():
    # Previously running with Realtek mic + Speakers output (early
    # test): mic is remembered, but output must switch to CABLE Input
    # or call apps never hear the voice (live bug 2026-12-21).
    a = _make_app(autostart=True,
                  input_device_name="Microphone (Realtek)",
                  output_device_name="Speakers (Realtek)", strength=70)
    assert a.in_box["values"][a.in_box.current()] == "Microphone (Realtek)"
    assert "CABLE Input" in a._selected()[1][1]
    assert a.strength_var.get() == 70
    # Auto-start scheduled via after(300, _auto_start); fire it.
    cbs = [cb for cb in a._after.values()
           if getattr(cb, "__name__", "") == "_auto_start"]
    assert cbs, "auto-start not scheduled"
    cbs[0]()
    assert a.running and a.engine.started is not None
    _i, _o, strength, _b, in_name, out_name = a.engine.started
    assert in_name == "Microphone (Realtek)"
    assert "CABLE Input" in out_name
    assert abs(strength - 0.7) < 1e-9


def test_start_sets_autostart_stop_clears_it():
    a = _make_app()
    _saved.clear()
    a._start_stop()
    assert _saved[-1]["autostart"] is True
    assert "Hands-Free" in _saved[-1]["input_device_name"]
    assert "CABLE Input" in _saved[-1]["output_device_name"]
    a._start_stop()  # Stop
    assert _saved[-1]["autostart"] is False


def test_windows_startup_checkbox():
    a = _make_app()
    calls = []
    a._set_windows_startup = lambda en: calls.append(en) or True
    _saved.clear()
    a.win_startup_var.set(True)
    a._on_windows_startup_toggle()
    assert calls == [True]
    assert _saved[-1]["windows_startup"] is True
    # Registry failure reverts the checkbox
    a._set_windows_startup = lambda en: False
    a.win_startup_var.set(False)
    a._on_windows_startup_toggle()
    assert a.win_startup_var.get() is True


def test_language_toggle_bangla_english_remembered():
    a = _make_app()
    assert a.lang == "en"  # default English
    assert a.subtitle_label.kw["text"].startswith("Remove mic noise")
    assert a.lang_btn.kw["text"] == "বাংলা"
    _saved.clear()
    a._toggle_language()
    assert a.lang == "bn"
    assert "নয়েজ" in a.subtitle_label.kw["text"]
    assert a.lang_btn.kw["text"] == "English"
    assert _saved[-1]["language"] == "bn"
    a._toggle_language()
    assert a.lang == "en" and _saved[-1]["language"] == "en"


def test_mic_select_auto_starts():
    a = _make_app()
    assert not a.running
    a.in_box.current(1)  # Realtek mic
    a._on_mic_selected()
    assert a.running and "Realtek" in a.engine.started[4]
    assert "CABLE Input" in a.engine.started[5]
    # Changing mic while running restarts with new mic
    a.in_box.current(0)
    a._on_mic_selected()
    assert a.running and "Hands-Free" in a.engine.started[4]


def test_donate_dialog_mfs_and_crypto_qr():
    a = _make_app()
    a._open_donate()
    assert a.donate_win.kw["title"]  # dialog opened
    assert a._donate_kind == "mfs_qr"  # Bangladesh first
    assert a._donate_img is not None
    # Switch to crypto (worldwide)
    a.donate_crypto_btn.kw["command"]()
    assert a._donate_kind == "crypto_qr"
    assert a._donate_img is not None
    a.donate_mfs_btn.kw["command"]()
    assert a._donate_kind == "mfs_qr"
    # Real QRs embedded as base64 (exe has no QR files in repo)
    import base64
    for kind in ("mfs_qr", "crypto_qr"):
        raw = base64.b64decode(app_mod.DONATE_B64[kind])
        assert len(raw) > 10000 and raw[:2] == b"\xff\xd8", kind  # JPEG
    assert base64.b64decode(app_mod.LOGO_PNG_B64)[:8] == b"\x89PNG\r\n\x1a\n"
    assert a.kw.get("iconphoto") is not None  # window logo set
    assert app_mod.DONATE["sponsors_url"].startswith("https://github.com/")


def test_start_failure_shows_friendly_error():
    a = _make_app()

    def boom(*args, **kw):
        raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")

    a.engine.start = boom
    a._start_stop()
    assert not a.running
    assert a._message_win is not None  # themed dialog, not white native
    assert "48000" in a._message_text


def test_engine_status_from_thread_via_queue():
    a = _make_app()
    a._start_stop()
    t = threading.Thread(target=a._engine_status,
                         args=("Mic disconnect hoyeche", False))
    t.start(); t.join()
    # Not applied until GUI tick runs (thread-safety)
    assert "disconnect" not in a.status.kw["text"]
    a._tick()
    assert "disconnect" in a.status.kw["text"]
    assert a.status.kw["fg"] == "orange"
    assert "Yes" in a.vad_label.kw["text"]


def test_close_minimizes_to_tray_and_exit_stops():
    a = _make_app()
    assert a.tray_icon is not None  # tray icon created
    labels = [i.text(None) if callable(i.text) else i.text
              for i in a.tray_icon.menu.items]
    assert labels == ["Open MuteNoise", "Start", "Exit"], labels
    a._start_stop()
    assert a.running
    a._close()  # X button: hide to tray, keep running
    assert a.kw.get("withdrawn") is True
    assert not a.destroyed and not a.engine.stopped and a.running
    # Tray Open brings window back (via command queue + tick)
    a.tray_icon.menu.items[0].action()
    a._tick()
    assert a.kw.get("withdrawn") is False
    # Tray Start/Stop toggles engine
    a.tray_icon.menu.items[1].action()
    a._tick()
    assert not a.running and a.engine.stopped
    # Tray Exit really exits
    tick_id = a._tick_id
    a.tray_icon.menu.items[2].action()
    a._tick()
    assert a.destroyed
    assert tick_id not in a._after
    a._tick()  # must be a no-op after exit, not raise


def test_background_boot_hidden_and_autostarts():
    _settings.update({"autostart": True, "windows_startup": True})
    a = app_mod.App(background=True)
    a.engine = FakeEngine()
    assert a.kw.get("withdrawn") is True  # hidden in tray at boot
    cbs = [cb for cb in a._after.values()
           if getattr(cb, "__name__", "") == "_auto_start"]
    assert cbs, "boot auto-start not scheduled"
    cbs[0]()
    assert a.running and a.engine.started is not None


def test_background_after_stop_does_not_autostart():
    _settings.update({"autostart": False, "windows_startup": False,
                      "language": "en"})
    a = app_mod.App(background=True)
    a.engine = FakeEngine()
    assert not a.kw.get("withdrawn")
    assert not [cb for cb in a._after.values()
                if getattr(cb, "__name__", "") == "_auto_start"]


def test_list_devices_fallbacks():
    orig_q, orig_h = _sd.query_devices, _sd.query_hostapis
    try:
        _sd.query_hostapis = lambda: [{"name": "MME"}]  # no WASAPI
        devs = app_mod.list_devices("in")
        assert len(devs) == 3  # real mics only, virtual CABLE filtered

        def raise_err(index=None):
            raise RuntimeError("PortAudio error")

        _sd.query_devices = raise_err
        assert app_mod.list_devices("in") == []
    finally:
        _sd.query_devices, _sd.query_hostapis = orig_q, orig_h


def test_friendly_errors():
    cases = [
        ("[WinError 193] %1 is not a valid Win32 application", "64-bit"),
        ("rnnoise.dll paoa jay nai", "setup.bat"),
        ("Device unavailable [PaErrorCode -9996]", "Refresh"),
        ("Invalid sample rate [PaErrorCode -9997]", "48000"),
        ("something totally new", "Select your microphone"),
    ]
    for raw, needle in cases:
        assert needle in app_mod.friendly_error(Exception(raw)), raw


def test_corrupt_settings_never_crash():
    from engine import _clean_settings, load_settings
    import json
    import tempfile
    bad = {"input_device_name": 123, "output_device_name": None,
           "strength": "abc", "bypass": "yes",
           "autostart": "yes", "windows_startup": 1}
    clean = _clean_settings(bad)
    assert clean["input_device_name"] == ""
    assert clean["strength"] == 75 and clean["bypass"] is False
    assert clean["autostart"] is False
    assert clean["windows_startup"] is False
    assert _clean_settings({"autostart": True})["autostart"] is True
    assert _clean_settings({})["language"] == "en"
    assert _clean_settings({"language": "en"})["language"] == "en"
    assert _clean_settings({"language": "xx"})["language"] == "en"
    # clamped, then old robotic >=95 default migrates to 75
    assert _clean_settings({"strength": 9999})["strength"] == 75
    assert _clean_settings(
        {"strength": 100, "settings_version": 3})["strength"] == 100
    # old-version 0/negative migrates to 75 (stuck-slider fix)
    assert _clean_settings({"strength": -5})["strength"] == 75
    assert _clean_settings({"strength": 0, "settings_version": 3})["strength"] == 0
    assert _clean_settings("not a dict")["strength"] == 75
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                     delete=False) as f:
        f.write("{broken json")
        path = f.name
    try:
        assert load_settings(path=path)["strength"] == 75
    finally:
        os.remove(path)


def test_no_console_launchers_and_error_log():
    # run.bat must launch detached via pythonw/pyw, not block on a
    # console window ("MuteNoise khulchi..." CMD staying open).
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "run.bat"), encoding="utf-8") as f:
        bat = f.read()
    assert "pythonw" in bat and "pyw" in bat
    assert 'start "" %PYW% app.py' in bat
    assert "%PY% app.py" not in bat.replace("/min %PY% app.py", "")
    # Windows autostart command prefers pythonw.exe (no console at login)
    cmd = app_mod.App._startup_command()
    assert "--background" in cmd
    if os.path.exists(os.path.join(
            os.path.dirname(sys.executable), "pythonw.exe")):
        assert "pythonw.exe" in cmd
    # Crash under pythonw (no console) is written to a log file
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tmp
        try:
            try:
                raise RuntimeError("boom-test")
            except RuntimeError as exc:
                path = app_mod._write_error_log(exc)
        finally:
            if old is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old
        assert path and os.path.exists(path)
        with open(path, encoding="utf-8") as f:
            assert "boom-test" in f.read()
        os.remove(path)


def test_auto_pos_never_cable_mic_and_cable_output_wins():
    auto = app_mod.App._auto_pos
    mics = [(1, "CABLE Output (VB-Audio Virtual Cable)"),
            (2, "Headset (AirPods Pro 3 Hands-Free)")]
    pos = auto(mics, ("hands-free",), "CABLE Output (VB-Audio Virtual Cable)",
               avoid="cable", saved_first=True)
    assert "Hands-Free" in mics[pos][1]
    outs = [(3, "Headset (AirPods Pro 3 Hands-Free)"),
            (4, "CABLE Input (VB-Audio Virtual Cable)")]
    pos = auto(outs, ("cable input",), "Headset (AirPods Pro 3 Hands-Free)",
               saved_first=True, force_prefers=True)
    assert "CABLE Input" in outs[pos][1]




def test_clean_device_name_garbled_bluetooth():
    garbled = (r"Headset (@System32\drivers\bthhfenum.sys,#2;%1 "
               r"Hands Audio%0 ;(BT SPEAKER))")
    assert app_mod.clean_device_name(garbled) == \
        "Headset (Bluetooth Hands-Free)"
    assert app_mod.clean_device_name("CABLE Input (VB-Audio Virtual Cable)") \
        == "CABLE Input (VB-Audio Virtual Cable)"
    assert app_mod.clean_device_name("Microphone (Realtek)") == \
        "Microphone (Realtek)"
    assert app_mod.clean_device_name("") == ""


def test_settings_always_appdata():
    import engine as engine_mod
    old = os.environ.get("APPDATA")
    os.environ["APPDATA"] = "/tmp/fake-appdata"
    try:
        assert engine_mod.settings_path() == os.path.join(
            "/tmp/fake-appdata", "MuteNoise", "mutenoise-settings.json")
        assert engine_mod.save_settings({"strength": 55})
        assert engine_mod.load_settings()["strength"] == 55
    finally:
        if old is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = old




def test_first_start_enables_windows_autostart_once():
    a = _make_app()
    calls = []
    a._set_windows_startup = lambda en: calls.append(en) or True
    _saved.clear()
    a._start_stop()  # first Start ever
    assert calls == [True] and a.win_startup_var.get() is True
    assert _saved[-1]["windows_startup"] is True
    assert _saved[-1]["startup_auto_enabled"] is True
    assert _saved[-1]["autostart"] is True
    a._start_stop()  # Stop = explicit OFF incl. Windows autostart
    assert calls == [True, False]
    assert a.win_startup_var.get() is False
    assert _saved[-1]["autostart"] is False
    assert _saved[-1]["windows_startup"] is False
    a._start_stop()  # Start again re-enables background autostart
    assert calls == [True, False, True]




def test_close_x_not_off_stop_exit_off():
    a = _make_app()
    calls = []
    a._set_windows_startup = lambda en: calls.append(en) or True
    a._start_stop()
    assert a.running
    a._close()  # X: minimize to tray, still running, autostart kept
    assert a.running and a.kw.get("withdrawn") is True
    assert calls == [True]
    a._show_window()
    a._start_stop()  # Stop inside app: OFF
    assert not a.running and calls == [True, False]
    assert "background" in a.status.kw["text"]


def test_dark_mode_toggle_persists_and_recolours():
    a = _make_app()
    assert a.theme == "light"
    assert a.kw["bg"] == app_mod.THEMES["light"]["bg"]
    assert "Dark" in a.theme_btn.kw["text"]
    _saved.clear()
    a._toggle_theme()
    assert a.theme == "dark"
    assert a.kw["bg"] == app_mod.THEMES["dark"]["bg"]
    assert a.title_label.kw["fg"] == app_mod.THEMES["dark"]["fg"]
    assert a.wave_canvas.kw["bg"] == app_mod.THEMES["dark"]["canvas"]
    assert "Light" in a.theme_btn.kw["text"]
    assert _saved[-1]["theme"] == "dark"  # remembered for next launch
    # Accent buttons keep their colour in dark mode
    assert a.start_btn.kw["bg"] in ("#1a9e4b", "#c0392b")
    assert a.donate_btn.kw["bg"] == "#e91e63"
    a._toggle_theme()
    assert a.theme == "light" and _saved[-1]["theme"] == "light"
    # Saved dark choice is honoured on launch; Bangla label works
    b = _make_app(theme="dark", language="bn")
    assert b.theme == "dark"
    assert b.kw["bg"] == app_mod.THEMES["dark"]["bg"]
    assert "লাইট" in b.theme_btn.kw["text"]
    # Corrupt theme value falls back to light, never crashes
    c = _make_app(theme="purple")
    assert c.theme == "light"


def test_wave_animation_draws_and_moves():
    a = _make_app()
    a._draw_wave()
    first = list(a.wave_canvas.shapes)
    assert len(first) >= 37  # 36 bars + strand
    a._draw_wave()
    second = list(a.wave_canvas.shapes)
    assert first != second  # phase moved -> animation
    # Running adds the pulsing live dot and bigger bars
    a.running = True
    a.engine.out_level = 0.3
    a._draw_wave()
    assert any(kind == "oval" for kind, _a, _kw in a.wave_canvas.shapes)
    a.running = False
    # Animation loop reschedules itself and stops cleanly on exit
    a._animate()
    assert a._anim_id is not None
    a._exit_app()
    assert a._anim_id is None




def test_update_dialog_skip_remembered_and_manual_reshows():
    a = _make_app(theme="dark")
    info = {"version": "9.9.9", "url": "https://example.test",
            "download_url": "https://example.test/MuteNoise-Setup.exe",
            "notes": "• Faster mic\n• Dark mode", "size": 123}
    _saved.clear()
    a._update_result(info, manual=False, ok=True)  # startup check
    assert a._update_dialog is not None  # Skip/Update dialog popped
    assert a._update_dialog.kw["bg"] == app_mod.THEMES["dark"]["bg"]
    assert "Faster mic" in a._update_notes.kw["inserted"]
    assert a._skip_btn.kw["text"] == "Skip"
    assert a._update_now_btn.kw["text"] == "Update now"
    a._skip_update()
    assert a._update_dialog is None
    assert _saved[-1]["skipped_update_version"] == "9.9.9"
    assert a.update_btn.packed is False  # banner hidden after Skip
    # Same version on next launch: no nagging dialog.
    a._update_result(info, manual=False, ok=True)
    assert a._update_dialog is None
    # Manual check still shows it; newer version also pops.
    a._update_result(info, manual=True, ok=True)
    assert a._update_dialog is not None
    a._skip_update()
    a._update_result(dict(info, version="9.9.10"), manual=False, ok=True)
    assert a._update_dialog is not None
    # Bangla labels
    b = _make_app(language="bn")
    b._update_result(info, manual=False, ok=True)
    assert b._skip_btn.kw["text"] == "বাদ দাও"
    assert "এখনই" in b._update_now_btn.kw["text"]


def test_update_downloads_in_app_and_installs_silently():
    import time
    a = _make_app()
    a._autostart = True
    launched = []
    old_dl, old_launch = app_mod.download_update, app_mod.launch_installer
    def fake_download(info, progress_cb=None):
        progress_cb(50, 100)
        progress_cb(100, 100)
        return "/tmp/MuteNoise-Setup.exe"
    app_mod.download_update = fake_download
    app_mod.launch_installer = lambda path: launched.append(path)
    try:
        info = {"version": "9.9.9", "notes": "x",
                "download_url": "https://example.test/s.exe", "size": 100}
        a._update_result(info, manual=False, ok=True)
        a._start_update_download()
        for _ in range(100):
            a._handle_update_queue()
            if launched:
                break
            time.sleep(0.02)
        assert launched == ["/tmp/MuteNoise-Setup.exe"]  # no GitHub visit
        assert a._update_progress["value"] == 100
        assert "Installing" in a._update_status.kw["text"]
        # Shutdown for update keeps autostart (unlike explicit Exit).
        _saved.clear()
        a._shutdown_for_update()
        assert a.destroyed and _saved[-1]["autostart"] is True
    finally:
        app_mod.download_update, app_mod.launch_installer = old_dl, old_launch


def test_update_download_failure_offers_retry():
    import time
    a = _make_app()
    old_dl = app_mod.download_update
    def boom(info, progress_cb=None):
        raise OSError("no internet")
    app_mod.download_update = boom
    try:
        a._update_result({"version": "9.9.9", "notes": "",
                          "download_url": "https://x.test/s.exe"},
                         manual=True, ok=True)
        # Empty notes -> fallback text shown
        assert "Improvements" in a._update_notes.kw["inserted"]
        a._start_update_download()
        for _ in range(100):
            a._handle_update_queue()
            if not a._update_downloading:
                break
            time.sleep(0.02)
        assert "Download failed" in a._update_status.kw["text"]
        assert a._update_now_btn.kw["state"] == "normal"  # retry possible
        assert a._skip_btn.kw["state"] == "normal"
    finally:
        app_mod.download_update = old_dl


def test_dark_mode_seamless_everywhere_no_white_patches():
    a = _make_app(theme="dark")
    dark = app_mod.THEMES["dark"]
    # Open every dialog in dark mode
    a._open_donate()
    a._open_noise_test()
    a._update_result({"version": "9.9.9", "notes": "x",
                      "download_url": "https://x.test/s.exe"},
                     manual=True, ok=True)
    a._show_message("MuteNoise", "hello", error=True)
    roots = [a, a.donate_win, a._test_win, a._update_dialog,
             a._message_win]
    assert all(r is not None for r in roots)
    for root in roots:
        assert root.kw["bg"] == dark["bg"], root.kw
        for w in a._all_widgets(root):
            for key in ("bg", "fg", "activebackground",
                        "activeforeground", "troughcolor",
                        "selectcolor", "insertbackground",
                        "selectbackground", "disabledforeground"):
                val = w.kw.get(key)
                # White text only on coloured accent buttons is fine;
                # white/gray/red/green surfaces or text elsewhere not.
                if val == "white" and key in ("fg", "activeforeground") \
                        and w.kw.get("bg") not in (None, dark["bg"],
                                                   dark["panel"],
                                                   dark["button"]):
                    continue
                assert val not in ("white", "#ffffff", "#fff", "gray",
                                   "red", "green", "orange",
                                   "SystemButtonFace",
                                   "SystemWindow"), (key, val, w.kw)
    # Dropdown popdown + ttk styles follow dark
    opts = a.kw["_options"]
    assert opts["*TCombobox*Listbox.background"] == dark["panel"]
    assert opts["*TCombobox*Listbox.foreground"] == dark["fg"]
    assert opts["*background"] == dark["bg"]
    style = a._ttk_style.configured
    assert style["TCombobox"]["fieldbackground"] == dark["panel"]
    assert style["TCombobox"]["foreground"] == dark["fg"]
    assert style["TProgressbar"]["troughcolor"] == dark["button"]
    assert style["TScrollbar"]["troughcolor"] == dark["panel"]
    assert style["."]["background"] == dark["bg"]
    # Scrollbar + notes text in update dialog themed
    bars = [w for w in a._all_widgets(a._update_dialog)
            if type(w).__name__ == "Scrollbar"]
    assert bars and bars[0].kw["troughcolor"] == dark["panel"]
    assert a._update_notes.kw["bg"] == dark["panel"]
    assert a._update_notes.kw["insertbackground"] == dark["fg"]
    # Accent record button keeps red (not overwritten by theme walk)
    assert a._test_record_btn.kw["bg"] == "#c0392b"
    assert a._test_record_btn.kw["relief"] == "flat"
    # Semantic status colour survives toggling both ways
    a.status.config(text="err", fg=a._fg(a.status, "red"))
    assert a.status.kw["fg"] == dark["red"]
    a._toggle_theme()
    assert a.status.kw["fg"] == app_mod.THEMES["light"]["red"]
    assert a.kw["_options"]["*TCombobox*Listbox.background"] == \
        app_mod.THEMES["light"]["panel"]
    a._toggle_theme()
    assert a.status.kw["fg"] == dark["red"]
    assert a.donate_win.kw["bg"] == dark["bg"]
    assert a._message_win.kw["bg"] == dark["bg"]


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All GUI tests passed.")


def test_mic_on_demand_default_on_waiting_status_and_toggle():
    a = _make_app()
    assert a.on_demand_var.get() is True  # default: mic only when needed
    a.engine.mic_waiting = True
    a._start_stop()
    assert a.running and a.engine.on_demand is True
    assert "Waiting" in a.status.kw["text"]
    # App starts using the virtual mic -> status flips to running.
    a.engine.mic_waiting = False
    a._tick()
    assert "Waiting" not in a.status.kw["text"]
    # Turning the setting off restarts with always-on capture.
    a.on_demand_var.set(False)
    a._on_demand_toggle()
    assert a.running and a.engine.on_demand is False
    assert _saved[-1]["mic_on_demand"] is False


def test_noise_test_record_play_before_after():
    import numpy as _np
    a = _make_app()
    assert "Noise test" in a.test_btn.kw["text"]
    played = []
    recorded = {}
    def fake_rec(frames, samplerate=None, channels=1, device=None,
                 dtype=None):
        recorded.update(frames=frames, sr=samplerate, device=device)
        t = _np.arange(frames) / samplerate
        return (_np.sin(2 * _np.pi * 220 * t) * 0.05).reshape(-1, 1) \
            .astype(_np.float32)
    app_mod.sd.rec = fake_rec
    app_mod.sd.wait = lambda: None
    app_mod.sd.stop = lambda: None
    app_mod.sd.play = lambda audio, sr, device=None: played.append(
        (len(audio), sr, device))
    class FakeRN:
        def __init__(self, strength=1.0):
            self.strength = strength
            self.last_vad = 0.9
        def process(self, x):
            return (x * 0.5).astype(_np.float32)
        def close(self):
            pass
    orig_rn = app_mod.RNNoise
    app_mod.RNNoise = FakeRN
    try:
        a._open_noise_test()
        assert a._test_win is not None
        a._start_noise_test()
        # recording runs in a thread; wait for done callback state
        import time as _t
        for _ in range(100):
            for cb in list(a._after.values()):
                cb()
            a._after.clear()
            if not a._test_recording and a._test_after is not None:
                break
            _t.sleep(0.05)
        assert a._test_before is not None and a._test_after is not None
        assert len(a._test_before) == len(a._test_after) > 0
        assert recorded["frames"] == 5 * recorded["sr"]
        a._play_test(a._test_before)
        a._play_test(a._test_after)
        for _ in range(100):
            if len(played) >= 2:
                break
            _t.sleep(0.05)
        assert len(played) == 2
        assert all(sr == 48000 for _n, sr, _d in played)
        # playback must not go into CABLE Input (virtual)
        cable = [i for i, n in a.out_devs if "cable" in n.lower()]
        assert all(d not in cable for _n, _sr, d in played)
        a._close_noise_test()
        assert a._test_win is None
    finally:
        app_mod.RNNoise = orig_rn
