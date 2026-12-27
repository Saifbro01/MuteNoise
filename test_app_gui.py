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

    def delete(self, *a):
        self.kw["inserted"] = "" 

    def yview(self, *a):
        pass

    def set(self, *a):
        pass

    def transient(self, master=None):
        self.kw["transient"] = master

    def winfo_viewable(self):
        return not self.kw.get("withdrawn", False) \
            and not self.kw.get("iconified", False)

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def iconify(self):
        self.kw["iconified"] = True

    def state(self):
        return "iconic" if self.kw.get("iconified") else "normal"

    def current(self, pos=None):
        if pos is None:
            return self._current
        self._current = pos


class FakeCanvas(FakeWidget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.shapes = []
        self.coords_map = {}
        self.item_kw = {}

    def delete(self, *a):
        self.shapes = []
        self.coords_map = {}

    def create_line(self, *a, **kw):
        self.shapes.append(("line", a, kw))
        return len(self.shapes)

    def create_oval(self, *a, **kw):
        self.shapes.append(("oval", a, kw))
        return len(self.shapes)

    def coords(self, item, *a):
        if a:
            self.coords_map[item] = a
        return self.coords_map.get(item, ())

    def itemconfig(self, item, **kw):
        self.item_kw.setdefault(item, {}).update(kw)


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
        self.kw["iconified"] = False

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
            self.menu_updated = False

        def update_menu(self):
            self.menu_updated = True

    pystray.MenuItem, pystray.Menu, pystray.Icon = (
        FakeMenuItem, FakeMenu, FakeIcon)
    sys.modules["pystray"] = pystray

    pil = types.ModuleType("PIL")
    image_mod = types.ModuleType("PIL.Image")
    draw_mod = types.ModuleType("PIL.ImageDraw")

    class FakeImage:
        def __init__(self, size=(600, 700)):
            self.size = size
            self.pasted = []

        def convert(self, mode):
            return FakeImage(self.size)

        def resize(self, size):
            return FakeImage(size)

        def paste(self, img, box):
            self.pasted.append((img.size, box))

    image_mod.open = lambda path: FakeImage()
    image_mod.new = lambda mode, size, color=None: FakeImage(size)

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
    sd.default = types.SimpleNamespace(device=[1, 4])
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
        "windows_startup_opt_out": False, "startup_auto_enabled": False,
        "minimize_to_tray": True, "language": "en", "theme": "light"})
    _settings.update(over)
    a = app_mod.App()
    a.engine = FakeEngine()
    return a


def _fire_mic(a):
    """Fire the pending mic-selection debounce callback."""
    cb = a._after[a._mic_debounce_id]
    cb()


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
    assert not a.running  # debounced, not instant
    _fire_mic(a)
    assert a.running and "Realtek" in a.engine.started[4]
    assert "CABLE Input" in a.engine.started[5]
    # Changing mic while running restarts with new mic
    a.in_box.current(0)
    a._on_mic_selected()
    _fire_mic(a)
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
    assert a.status.kw["fg"] == app_mod.THEMES["light"]["orange"]
    assert a.status._mn_role == "orange"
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
    assert len(a.wave_canvas.shapes) == 42  # 40 bars + strand + dot
    first = dict(a.wave_canvas.coords_map)
    a._draw_wave()
    # Items are REUSED (no new shapes), only moved.
    assert len(a.wave_canvas.shapes) == 42
    assert first != a.wave_canvas.coords_map  # phase moved
    # Running shows the pulsing live dot; idle hides it (same item)
    dot = a._wave_items[2]
    assert a.wave_canvas.item_kw[dot]["state"] == "hidden"
    a.running = True
    a.engine.out_level = 0.3
    a._draw_wave()
    assert a.wave_canvas.item_kw[dot]["state"] == "normal"
    assert len(a.wave_canvas.shapes) == 42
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
    app_mod.launch_installer = lambda path, background=False: launched.append(path)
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
                # QR label white bg is the scanner quiet zone - required.
                if w is a.donate_qr_label and key == "bg" and val == "white":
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
    a._set_status(text="err", role="red")
    assert a.status.kw["fg"] == dark["red"]
    a._toggle_theme()
    assert a.status.kw["fg"] == app_mod.THEMES["light"]["red"]
    assert a.kw["_options"]["*TCombobox*Listbox.background"] == \
        app_mod.THEMES["light"]["panel"]
    a._toggle_theme()
    assert a.status.kw["fg"] == dark["red"]
    assert a.donate_win.kw["bg"] == dark["bg"]
    assert a._message_win.kw["bg"] == dark["bg"]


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
        # recording runs in a thread; results arrive via queue + tick
        import time as _t
        for _ in range(100):
            a._tick()
            if not a._test_recording and a._test_after is not None:
                break
            _t.sleep(0.05)
        assert a._test_before is not None and a._test_after is not None
        assert len(a._test_before) == len(a._test_after) > 0
        assert recorded["frames"] == 5 * recorded["sr"]
        a._play_test(a._test_before, "before")
        assert "Stop" in a._test_before_btn.kw["text"]
        a._play_test(a._test_after, "after")  # switches, stops before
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


# ---------------------------------------------------------------- new fixes
def test_worker_threads_use_queues_and_update_check_guard():
    import time as _t
    # No worker may call after(): the only self.after( in app.py is
    # inside the GUI-thread _schedule helper.
    src = open(os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "app.py"), encoding="utf-8").read()
    assert src.count("self.after(") == 1
    a = _make_app()
    calls = []
    gate = threading.Event()
    orig = app_mod.check_update_status
    def slow_check():
        calls.append(1)
        gate.wait(5)
        return ({"version": "9.9.9", "notes": "x",
                 "download_url": "https://x.test/s.exe"}, True)
    app_mod.check_update_status = slow_check
    try:
        a._check_update(manual=False)
        a._check_update(manual=False)   # in-flight: no second thread
        a._check_update(manual=True)    # upgrades to manual
        _t.sleep(0.1)
        assert len(calls) == 1 and a._update_checking
        assert a._update_info is None   # nothing applied off-thread
        gate.set()
        for _ in range(100):
            a._tick()
            if a._update_dialog is not None:
                break
            _t.sleep(0.02)
        assert not a._update_checking
        assert a._update_dialog is not None  # manual result shown
    finally:
        gate.set()
        app_mod.check_update_status = orig


def test_single_instance_mutex_called_and_server_timeout():
    src = open(os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "app.py"), encoding="utf-8").read()
    assert "setsockopt" not in src and "SO_REUSEADDR" not in src.replace(
        "No SO_REUSEADDR", "")
    assert "srv.settimeout(0.5)" in src
    assert "acquire_single_instance()" in src.split("def _main")[1]
    notified = []
    orig_acq = app_mod.acquire_single_instance
    orig_notify = app_mod.notify_existing_instance
    orig_app = app_mod.App
    app_mod.acquire_single_instance = lambda: False
    app_mod.notify_existing_instance = lambda: notified.append(1) or True
    app_mod.App = lambda **kw: (_ for _ in ()).throw(
        AssertionError("second instance must not build a window"))
    try:
        app_mod._main()  # mutex held elsewhere: notify + exit
        assert notified == [1]
    finally:
        app_mod.acquire_single_instance = orig_acq
        app_mod.notify_existing_instance = orig_notify
        app_mod.App = orig_app
    # Real instance server: second launch reaches the command queue.
    import socket as _sock
    probe = _sock.socket(); probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]; probe.close()
    orig_port = app_mod.INSTANCE_PORT
    app_mod.INSTANCE_PORT = port
    a = _make_app()
    try:
        assert a._start_instance_server() is True
        assert app_mod.notify_existing_instance() is True
        import time as _t
        for _ in range(50):
            a._tick()
            if a.kw.get("lifted"):
                break
            _t.sleep(0.02)
        assert a.kw.get("lifted")  # "open" command handled
    finally:
        a._exit_app()
        app_mod.INSTANCE_PORT = orig_port


def test_tick_finally_reschedules_and_hidden_pauses_meters():
    a = _make_app()
    a._handle_update_queue = lambda: (_ for _ in ()).throw(
        RuntimeError("boom"))
    before = set(a._after)
    a._tick()  # must not raise, must reschedule
    assert set(a._after) - before, "tick not rescheduled after error"
    del a._handle_update_queue
    # Hidden: meters/animation paused, queues still drained.
    a.withdraw()
    a.in_meter["value"] = 7
    a.engine.in_level = 1.0
    phase = a._anim_phase
    a._tick()
    a._animate()
    assert a.in_meter["value"] == 7
    assert a._anim_phase == phase
    a._cmd_q.put("open")
    a._tick()
    assert a.kw.get("withdrawn") is False


def test_after_ids_tracked_and_cancelled_on_exit():
    a = _make_app()
    fired = []
    aid = a._schedule(1000, lambda: fired.append(1))
    assert aid in a._scheduled_ids and aid in a._after
    a._exit_app()
    assert a._scheduled_ids == set()
    assert aid not in a._after and not fired
    assert a._anim_id is None and a._tick_id is None


def test_restart_failure_full_cleanup():
    a = _make_app()
    calls = []
    orig_act, orig_res = (app_mod.activate_default_mic,
                          app_mod.restore_default_mic)
    app_mod.activate_default_mic = lambda prev: (True, {"0": "real"})
    app_mod.restore_default_mic = lambda prev: calls.append(prev) or True
    try:
        a._set_windows_startup = lambda en: True
        a._start_stop()
        assert a.running and a._autostart
        def boom(*args, **kw):
            raise RuntimeError("Device unavailable -9996")
        a.engine.start = boom
        a.in_box.current(1)
        a._on_mic_selected()
        _fire_mic(a)  # restart fails
        assert not a.running
        assert a.start_btn.kw["text"] == "Start"
        assert a.start_btn.kw["state"] == "normal"
        assert calls == [{"0": "real"}]       # default mic restored
        assert a._autostart is False          # like Stop
        assert _saved[-1]["autostart"] is False
        assert a._message_win is not None     # friendly error shown
    finally:
        app_mod.activate_default_mic = orig_act
        app_mod.restore_default_mic = orig_res


def test_x_never_clears_autostart_tray_fallback():
    # Tray-close unchecked: X closes app but keeps autostart.
    a = _make_app()
    a._set_windows_startup = lambda en: True
    a._start_stop()
    assert a.running and a.win_startup_var.get() is True
    a.tray_var.set(False)
    _saved.clear()
    a._close()
    assert a.destroyed and not a.running
    assert _saved[-1]["autostart"] is True       # X != Stop/Exit
    assert _saved[-1]["windows_startup"] is True
    # Tray unavailable: X falls back to taskbar minimize, keeps running.
    b = _make_app()
    b._set_windows_startup = lambda en: True
    b._start_stop()
    b.tray_icon = None
    b._close()
    assert not b.destroyed and b.running
    assert b.kw.get("iconified") is True
    assert b._autostart is True
    # Tray Exit is the explicit OFF.
    b.tray_icon = None
    _saved.clear()
    b._exit_app()
    assert b.destroyed and _saved[-1]["autostart"] is False


def test_windows_startup_opt_out_respected():
    a = _make_app()
    calls = []
    a._set_windows_startup = lambda en: calls.append(en) or True
    # Uncheck before ever starting: Start must not re-enable.
    a.win_startup_var.set(False)
    a._on_windows_startup_toggle()
    a._start_stop()
    assert a.running and calls == [False]
    assert a.win_startup_var.get() is False
    # Stop then Start: opt-out still respected.
    a._start_stop()
    a._start_stop()
    assert a.running and calls == [False, False]
    assert a.win_startup_var.get() is False


def test_start_busy_disables_button_and_shows_starting():
    a = _make_app()
    seen = {}
    orig_start = a.engine.start
    def capturing(*args, **kw):
        seen["state"] = a.start_btn.kw.get("state")
        seen["text"] = a.start_btn.kw.get("text")
        seen["status"] = a.status.kw.get("text")
        a._start_stop()  # double-click during busy: ignored
        return orig_start(*args, **kw)
    a.engine.start = capturing
    a._start_stop()
    assert seen == {"state": "disabled", "text": "Starting…",
                    "status": "Starting…"}, seen
    assert a.running and a.start_btn.kw["state"] == "normal"
    assert a.start_btn.kw["text"] == "Stop"


def test_mic_combobox_debounce_collapses_rapid_changes():
    a = _make_app()
    starts = []
    orig_start = a.engine.start
    a.engine.start = lambda *x, **k: (starts.append(k.get("in_name")),
                                      orig_start(*x, **k))[1]
    for pos in (1, 0, 1):
        a.in_box.current(pos)
        a._on_mic_selected()
    assert starts == []  # nothing until debounce fires
    _fire_mic(a)
    assert len(starts) == 1 and "Realtek" in starts[0]


def test_window_clamp_banner_grow_and_dpi():
    assert app_mod.enable_dpi_awareness() in (True, False)  # no crash
    a = _make_app()
    a.winfo_screenheight = lambda: 600
    a.winfo_screenwidth = lambda: 800
    w, h = a._resize_window(480, 820)
    assert h <= 600 - 72 and w <= 800 - 24
    a._toggle_advanced()
    assert int(a.kw["geometry"].split("x")[1]) <= 528
    a._toggle_advanced()
    # Update banner grows the window; Skip shrinks it back.
    b = _make_app()
    h0 = b._win_h
    b._update_result({"version": "9.9.9", "notes": "x",
                      "download_url": "https://x.test/s.exe"},
                     manual=False, ok=True)
    assert b._banner_shown and b._win_h == h0 + 48
    b._skip_update()
    assert not b._banner_shown and b._win_h == h0


def test_settings_defaults_merge_no_crash():
    m = app_mod.merge_settings
    assert m(None)["strength"] == 75 and m("junk")["language"] == "en"
    d = m({"strength": "bad", "bypass": "yes", "theme": "purple",
           "language": "xx", "input_device_name": 5,
           "previous_default_mic_ids": "no"})
    assert d["strength"] == 75 and d["bypass"] is False
    assert d["theme"] == "light" and d["language"] == "en"
    assert d["input_device_name"] == ""
    assert d["previous_default_mic_ids"] == {}
    assert m({"strength": 250})["strength"] == 100
    # Opt-out survives relaunch via the persisted marker pair.
    assert m({"startup_auto_enabled": True,
              "windows_startup": False})["windows_startup_opt_out"] is True
    assert m({"startup_auto_enabled": True,
              "windows_startup": True})["windows_startup_opt_out"] is False
    # Partial dict from load_settings still constructs the GUI.
    orig = app_mod.load_settings
    app_mod.load_settings = lambda: {"strength": 40}
    try:
        a = app_mod.App()
        assert a.strength_var.get() == 40 and a.lang == "en"
    finally:
        app_mod.load_settings = orig


def test_only_persist_mic_on_explicit_select():
    a = _make_app()  # auto-detected Hands-Free, nothing saved yet
    _saved.clear()
    a._toggle_language()
    a._toggle_theme()
    assert _saved[-1]["input_device_name"] == ""  # auto mic not saved
    a.in_box.current(1)
    a._on_mic_selected()  # explicit select persists
    assert "Realtek" in _saved[-1]["input_device_name"]
    _fire_mic(a)
    assert a.running
    assert "Realtek" in _saved[-1]["input_device_name"]


def test_save_failure_warns():
    a = _make_app()
    orig = app_mod.save_settings
    app_mod.save_settings = lambda data: False
    try:
        assert a._save() is False
        assert "Could not save" in a.status.kw["text"]
        assert a.status._mn_role == "orange"
    finally:
        app_mod.save_settings = orig
    assert a._save() is True and a._save_warned is False


def test_strength_keyboard_save_and_bypass_status():
    a = _make_app()
    binds = a.strength_scale.kw["_binds"]
    assert "<KeyRelease>" in binds and "<FocusOut>" in binds
    a.strength_var.set(55)
    _saved.clear()
    binds["<KeyRelease>"](None)
    assert _saved[-1]["strength"] == 55
    assert a.engine.strength == 0.55
    a.bypass_var.set(True)
    a._on_bypass_toggle()
    assert "Bypass on" in a.status.kw["text"]
    assert a.status._mn_role == "orange"
    a.bypass_var.set(False)
    a._on_bypass_toggle()
    assert "Bypass off" in a.status.kw["text"]


def test_language_retranslates_everything_and_friendly_error():
    a = _make_app()
    a._set_windows_startup = lambda en: True
    a._start_stop()
    a._open_donate()
    a._open_noise_test()
    a._update_result({"version": "9.9.9", "notes": "x",
                      "download_url": "https://x.test/s.exe"},
                     manual=True, ok=True)
    a._toggle_language()  # -> Bangla
    assert a.lang == "bn"
    assert "চলছে" in a.status.kw["text"] or "অপেক্ষা" in a.status.kw["text"]
    assert "ডিফল্ট মাইক" in a.device_info.kw["text"]
    assert a.donate_win.kw["title"] == a.S("donate_title")
    assert a.donate_mfs_btn.kw["text"] == a.S("pay_mfs")
    assert a._test_record_btn.kw["text"] == a.S("test_record")
    assert a._skip_btn.kw["text"] == "বাদ দাও"
    labels = [i.text(None) for i in a.tray_icon.menu.items]
    assert labels[0] == a.S("tray_open") and labels[2] == a.S("tray_exit")
    assert labels[1] == a.S("stop")  # running
    # friendly_error: one language only
    bn = app_mod.friendly_error(Exception("Device unavailable -9996"), "bn")
    assert "মাইক" in bn and "Refresh" not in bn
    en = app_mod.friendly_error(Exception("Device unavailable -9996"), "en")
    assert "Refresh" in en and "মাইক" not in en
    # Open error dialog re-localizes too.
    a._show_message(a.S("problem_title"), bn, error=True,
                    exc=Exception("Device unavailable -9996"))
    a._toggle_language()  # -> English
    assert "Refresh" in a._message_text
    assert a._message_ok_btn.kw["text"] == "Close"


def test_noise_test_without_cable_generation_processing_playback():
    import numpy as _np
    import time as _t
    a = _make_app()
    a.out_devs = [(i, n) for i, n in a.out_devs
                   if "cable" not in n.lower()]  # no VB-CABLE at all
    played, stops = [], []
    app_mod.sd.rec = lambda frames, samplerate=None, channels=1, \
        device=None, dtype=None: _np.zeros((frames, 1), _np.float32)
    app_mod.sd.wait = lambda: None
    app_mod.sd.stop = lambda: stops.append(1)
    app_mod.sd.play = lambda audio, sr, device=None: played.append(device)
    orig_rn, orig_proc = app_mod.RNNoise, app_mod.process_recording
    app_mod.RNNoise = None
    app_mod.process_recording = lambda x, sr, strength=1.0, denoiser=None: (
        x.astype(_np.float32), (x * 0.5).astype(_np.float32))
    orig_default = app_mod.sd.default.device
    try:
        a._open_noise_test()
        a._start_noise_test()  # works without CABLE
        gen = a._test_generation
        a._test_q.put(("processing", gen))
        a._handle_test_queue()
        assert a._test_processing
        assert "Cleaning" in a._test_status.kw["text"]
        # Stale generation result is ignored.
        a._test_q.put(("done", gen - 1, _np.zeros(3), _np.zeros(3)))
        a._handle_test_queue()
        assert a._test_before is None
        for _ in range(100):
            a._tick()
            if a._test_after is not None:
                break
            _t.sleep(0.02)
        assert a._test_after is not None and not a._test_processing
        # Default output is CABLE -> falls back to real speakers (4).
        app_mod.sd.default.device = [1, 5]
        assert a._default_output_device() == 4
        app_mod.sd.default.device = [1, 4]
        assert a._default_output_device() == 4  # system default kept
        # Playback controller: play -> Stop label -> press stops.
        a._play_test(a._test_before, "before")
        assert a._test_playing == "before"
        assert "Stop" in a._test_before_btn.kw["text"]
        a._play_test(a._test_before, "before")
        assert a._test_playing is None and stops
        assert "Before" in a._test_before_btn.kw["text"]
        # Close invalidates generation.
        a._close_noise_test()
        assert a._test_generation > gen
    finally:
        app_mod.RNNoise, app_mod.process_recording = orig_rn, orig_proc
        app_mod.sd.default.device = orig_default


def test_donate_singleton_highlight_white_padded_qr():
    a = _make_app(theme="dark")
    a._open_donate()
    win = a.donate_win
    a._open_donate()  # singleton: same window, lifted
    assert a.donate_win is win
    assert a.donate_mfs_btn.kw["bg"] == "#e91e63"      # active
    assert a.donate_crypto_btn.kw["bg"] != "#e91e63"   # inactive
    assert a.donate_qr_label.kw["bg"] == "white"       # quiet zone
    assert a._donate_canvas_size[0] == 336             # 300 + 2*18 pad
    assert a._donate_canvas_size[1] > 350
    a.donate_crypto_btn.kw["command"]()
    assert a.donate_crypto_btn.kw["bg"] == "#e91e63"
    assert a.donate_mfs_btn.kw["bg"] != "#e91e63"
    a._toggle_theme()  # highlight + white QR survive theme toggle
    assert a.donate_crypto_btn.kw["bg"] == "#e91e63"
    assert a.donate_qr_label.kw["bg"] == "white"
    a._close_donate()
    assert a.donate_win is None
    a._open_donate()
    assert a.donate_win is not None and a.donate_win is not win


def test_update_progress_coalesced_and_cancel_close():
    import time as _t
    a = _make_app()
    a._update_result({"version": "9.9.9", "notes": "x",
                      "download_url": "https://x.test/s.exe"},
                     manual=True, ok=True)
    # Coalesce: 50 progress events -> one paint, latest value.
    gen = a._update_generation
    for pct in range(1, 51):
        a._update_q.put(("progress", gen, pct, 100))
    paints = []
    orig_config = a._update_status.config
    a._update_status.config = lambda **kw: paints.append(kw)
    a._handle_update_queue()
    a._update_status.config = orig_config
    assert len(paints) == 1 and "50%" in paints[0]["text"]
    # Cancel during download: Skip becomes Cancel, dialog closes,
    # skip is NOT remembered, late worker error ignored.
    orig_dl = app_mod.download_update
    def slow_download(info, progress_cb=None):
        for i in range(1000):
            progress_cb(i, 1000)  # raises once cancelled
            _t.sleep(0.005)
        return "/tmp/never.exe"
    app_mod.download_update = slow_download
    try:
        _saved.clear()
        a._start_update_download()
        assert a._skip_btn.kw["text"] == "Cancel"
        assert a._skip_btn.kw["state"] == "normal"
        _t.sleep(0.05)
        a._skip_update()  # = Cancel while downloading
        assert a._update_dialog is None
        assert a._update_downloading is False
        assert a._banner_shown  # banner stays, skip not remembered
        assert all(s.get("skipped_update_version") != "9.9.9"
                   for s in _saved)
        _t.sleep(0.1)
        a._tick()  # stale cancelled-worker messages: no crash/dialog
        assert a._update_dialog is None
    finally:
        app_mod.download_update = orig_dl



def test_strength_presets_and_value_label():
    a = _make_app()
    assert [v for v, _b in a.preset_btns] == [55, 75, 92]
    assert [b.kw["text"] for _v, b in a.preset_btns] == [
        "Natural", "Balanced", "Strong"]
    a._set_preset(75)
    # Balanced highlighted, value label shows it.
    assert a.strength_value_label.kw["text"] == "75%"
    balanced = a.preset_btns[1][1]
    assert balanced.kw["bg"] == "#1a9e4b"
    a._set_preset(92)
    assert a.strength_var.get() == 92
    assert a.strength_value_label.kw["text"] == "92%"
    assert a.preset_btns[2][1].kw["bg"] == "#1a9e4b"
    assert balanced.kw["bg"] != "#1a9e4b"
    # Presets retranslate with the language toggle.
    a._toggle_language()
    assert a.preset_btns[0][1].kw["text"] != "Natural"
    a._toggle_language()
    assert a.preset_btns[0][1].kw["text"] == "Natural"


def test_hero_card_panel_surface_both_themes():
    a = _make_app(theme="dark")
    dark = app_mod.THEMES["dark"]
    assert a.hero_card.kw["bg"] == dark["panel"]
    assert a.status.kw["bg"] == dark["panel"]
    assert a.device_info.kw["bg"] == dark["panel"]
    assert a.start_btn.master is a.hero_card
    # Noise test stays a prominent accent in dark mode.
    assert a.test_btn.kw["bg"] == "#1565c0"
    a._toggle_theme()
    light = app_mod.THEMES["light"]
    assert a.hero_card.kw["bg"] == light["panel"]
    assert a.status.kw["bg"] == light["panel"]
    assert a.test_btn.kw["bg"] == "#1565c0"



def test_vbcable_bundle_credit_everywhere():
    # VB-Audio donationware condition: credit must stay clear in
    # installer, app and README, or bundling permission is at risk.
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    def read(name):
        with open(os.path.join(here, name), encoding="utf-8") as f:
            return f.read()
    credit = read("VB-CABLE-CREDIT.txt")
    for text in (credit, read("README.md")):
        assert "VB-Audio" in text
        assert "vb-cable.com" in text
        assert "donationware" in text.lower()
    iss = read("installer.iss")
    assert "InfoBeforeFile=VB-CABLE-CREDIT.txt" in iss
    assert 'Source: "vbcable\\*"' in iss
    assert "VBCABLE_Setup_x64.exe" in iss
    assert "'-h -i -H'" in iss  # VB-Audio silent install flags
    assert "runas" in iss  # driver install needs admin
    assert "restart" in iss.lower()
    fetch = read("fetch_vbcable.py")
    assert "download.vb-audio.com" in fetch
    assert "PACK_SHA256" in fetch
    # App credit strings in both languages.
    for lang in ("en", "bn"):
        assert "VB-Audio" in app_mod.STRINGS[lang]["vb_credit"]
        assert "vb-cable.com" in app_mod.STRINGS[lang]["vb_credit"]

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All GUI tests passed.")
