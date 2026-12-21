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

    def current(self, pos=None):
        if pos is None:
            return self._current
        self._current = pos


class FakeTk(FakeWidget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self._after = {}
        self._after_seq = 0
        self.destroyed = False
        self.protocol_handlers = {}

    def title(self, t):
        self.kw["title"] = t

    def geometry(self, g):
        self.kw["geometry"] = g

    def minsize(self, w, h):
        self.kw["minsize"] = (w, h)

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

    def mainloop(self):
        pass


def _install_mocks():
    tk = types.ModuleType("tkinter")
    tk.Tk = FakeTk
    for name in ("Label", "Button", "Frame", "Checkbutton", "Scale"):
        setattr(tk, name, FakeWidget)
    tk.BooleanVar = FakeVar
    tk.DoubleVar = FakeVar
    messagebox = types.ModuleType("tkinter.messagebox")
    messagebox.errors = []
    messagebox.showerror = lambda t, m: messagebox.errors.append((t, m))
    ttk = types.ModuleType("tkinter.ttk")
    ttk.Combobox = FakeWidget
    ttk.Progressbar = FakeWidget
    tk.messagebox = messagebox
    tk.ttk = ttk
    sys.modules["tkinter"] = tk
    sys.modules["tkinter.messagebox"] = messagebox
    sys.modules["tkinter.ttk"] = ttk

    sd = types.ModuleType("sounddevice")
    # Windows-style duplicate listing: same devices on MME (0) and WASAPI (1)
    sd._devices = [
        {"name": "Microphone (Realtek)", "max_input_channels": 2,
         "max_output_channels": 0, "hostapi": 0, "default_samplerate": 44100},
        {"name": "Headset (Airbuds Hands-Free)", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 1, "default_samplerate": 16000},
        {"name": "Microphone (Realtek)", "max_input_channels": 2,
         "max_output_channels": 0, "hostapi": 1, "default_samplerate": 48000},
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
    "autostart": False, "windows_startup": False}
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

    def start(self, in_dev, out_dev, strength=1.0, bypass=False,
              in_name="", out_name=""):
        self.started = (in_dev, out_dev, strength, bypass, in_name, out_name)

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
        "autostart": False, "windows_startup": False})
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
    assert "CABLE Input (VB-Audio Virtual Cable)" in a.out_box["values"]
    assert all("Virtual" not in v or "Cable" in v
               for v in a.out_box["values"])
    # Hands-Free mic and CABLE Input auto-selected
    assert a.in_box["values"][a.in_box.current()].startswith("Headset")
    assert a.out_box["values"][a.out_box.current()].startswith("CABLE Input")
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
    assert "Hands-Free" in info and "CABLE Input" in info, info
    # Toggle shows advanced (dropdowns/bypass/meters), toggle again hides
    a._toggle_advanced()
    assert a.advanced_open is True and a.advanced_frame.packed is True
    assert a.in_box.master is a.advanced_frame
    assert a.out_box.master is a.advanced_frame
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
    assert "CABLE Input" in a.out_box["values"][a.out_box.current()]
    assert "CABLE Input" in a.device_info.kw["text"]


def test_start_stop_cycle():
    a = _make_app()
    a._start_stop()
    assert a.running and a.engine.started is not None
    in_dev, out_dev, strength, bypass, in_name, out_name = a.engine.started
    assert "Hands-Free" in in_name and "CABLE Input" in out_name
    assert abs(strength - 0.9) < 1e-9 and bypass is False
    assert a.start_btn.kw["text"] == "Stop"
    assert a.in_box.kw["state"] == "disabled"
    assert "CABLE Output" in a.status.kw["text"]
    a._start_stop()
    assert not a.running and a.engine.stopped
    assert a.start_btn.kw["text"] == "Start"
    assert a.in_box.kw["state"] == "readonly"


def test_autostart_remembers_last_devices_and_starts():
    # Previously running with manually chosen Realtek mic + Speakers:
    # relaunch must auto-start with exactly those, no selecting again.
    a = _make_app(autostart=True,
                  input_device_name="Microphone (Realtek)",
                  output_device_name="Speakers (Realtek)", strength=70)
    assert a.in_box["values"][a.in_box.current()] == "Microphone (Realtek)"
    assert a.out_box["values"][a.out_box.current()] == "Speakers (Realtek)"
    assert a.strength_var.get() == 70
    # Auto-start scheduled via after(300, _auto_start); fire it.
    cbs = [cb for cb in a._after.values()
           if getattr(cb, "__name__", "") == "_auto_start"]
    assert cbs, "auto-start not scheduled"
    cbs[0]()
    assert a.running and a.engine.started is not None
    _i, _o, strength, _b, in_name, out_name = a.engine.started
    assert in_name == "Microphone (Realtek)"
    assert out_name == "Speakers (Realtek)"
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


def test_start_failure_shows_friendly_error():
    a = _make_app()

    def boom(*args, **kw):
        raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")

    a.engine.start = boom
    app_mod.messagebox.errors.clear()
    a._start_stop()
    assert not a.running
    assert app_mod.messagebox.errors
    assert "48000" in app_mod.messagebox.errors[-1][1]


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
    assert "Hae" in a.vad_label.kw["text"]


def test_close_cancels_tick_and_stops_engine():
    a = _make_app()
    a._start_stop()
    tick_id = a._tick_id
    a._close()
    assert a.destroyed and a.engine.stopped
    assert tick_id not in a._after
    a._tick()  # must be a no-op after close, not raise


def test_list_devices_fallbacks():
    orig_q, orig_h = _sd.query_devices, _sd.query_hostapis
    try:
        _sd.query_hostapis = lambda: [{"name": "MME"}]  # no WASAPI
        devs = app_mod.list_devices("in")
        assert len(devs) == 3  # everything, duplicates included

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
        ("something totally new", "Hands-Free"),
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
    assert clean["strength"] == 100 and clean["bypass"] is False
    assert clean["autostart"] is False
    assert clean["windows_startup"] is False
    assert _clean_settings({"autostart": True})["autostart"] is True
    assert _clean_settings({"strength": 9999})["strength"] == 100
    assert _clean_settings({"strength": -5})["strength"] == 0
    assert _clean_settings("not a dict")["strength"] == 100
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                     delete=False) as f:
        f.write("{broken json")
        path = f.name
    try:
        assert load_settings(path=path)["strength"] == 100
    finally:
        os.remove(path)


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All GUI tests passed.")
