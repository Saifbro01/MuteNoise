"""Tests for default_mic (Windows default capture device switching).

COM/registry are faked; the real IPolicyConfig call only runs on
Windows and is verified live on the user's laptop.
"""
import default_mic
from default_mic import (activate_default_mic, endpoint_id,
                         find_virtual_mic_endpoint_id, is_virtual_mic_name,
                         restore_default_mic)

GUID = "{11111111-2222-3333-4444-555555555555}"
VIRTUAL_ID = endpoint_id(GUID)
REAL_ID = endpoint_id("{aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}")


def test_is_virtual_mic_name():
    assert is_virtual_mic_name("CABLE Output (VB-Audio Virtual Cable)")
    assert is_virtual_mic_name("Mute Noise Microphone")
    assert not is_virtual_mic_name("CABLE Input (VB-Audio Virtual Cable)")
    assert not is_virtual_mic_name("Headset Microphone")
    assert not is_virtual_mic_name("")
    assert not is_virtual_mic_name(None)


def test_endpoint_id():
    assert endpoint_id(GUID) == "{0.0.1.00000000}." + GUID
    assert endpoint_id(GUID.strip("{}")) == "{0.0.1.00000000}." + GUID


class FakeKey:
    def __init__(self, values=None, subkeys=None):
        self.values = values or {}
        self.subkeys = subkeys or {}


class FakeWinreg:
    HKEY_LOCAL_MACHINE = object()

    def __init__(self, root):
        self.root = root

    def OpenKey(self, parent, name, *a):
        if parent is self.HKEY_LOCAL_MACHINE:
            return self.root
        node = parent
        for part in str(name).split("\\"):
            if part not in node.subkeys:
                raise OSError("missing")
            node = node.subkeys[part]
        return node

    def EnumKey(self, key, index):
        names = list(key.subkeys)
        if index >= len(names):
            raise OSError("end")
        return names[index]

    def QueryValueEx(self, key, name):
        if name not in key.values:
            raise OSError("missing")
        return key.values[name], 1

    def CloseKey(self, key):
        pass


def _registry(devices):
    """devices: {guid: (state, {value_name: text})}"""
    subkeys = {}
    for guid, (state, props) in devices.items():
        subkeys[guid] = FakeKey(
            values={"DeviceState": state},
            subkeys={"Properties": FakeKey(values=props)})
    return FakeWinreg(FakeKey(subkeys=subkeys))


def test_find_virtual_mic_endpoint():
    name = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
    reg = _registry({
        "{aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}":
            (1, {name: "Headset Microphone"}),
        GUID: (1, {name: "CABLE Output (VB-Audio Virtual Cable)"}),
    })
    assert find_virtual_mic_endpoint_id(reg) == VIRTUAL_ID


def test_find_virtual_mic_renamed_and_inactive_skipped():
    name = "{a45c254e-df1c-4efd-8020-67d146a850e0},14"
    reg = _registry({
        GUID: (8, {name: "CABLE Output"}),  # disabled: skip
        "{99999999-8888-7777-6666-555555555555}":
            (1, {name: "Mute Noise Microphone"}),
    })
    assert find_virtual_mic_endpoint_id(reg) == endpoint_id(
        "{99999999-8888-7777-6666-555555555555}")


def test_find_virtual_mic_none():
    reg = _registry({GUID: (1, {})})
    assert find_virtual_mic_endpoint_id(reg) is None


_ORIGINALS = {}


def _patch(current, set_ok=True):
    calls = []
    for name in ("find_virtual_mic_endpoint_id",
                 "get_default_endpoint_ids", "set_default_endpoint"):
        _ORIGINALS.setdefault(name, getattr(default_mic, name))
    default_mic.find_virtual_mic_endpoint_id = lambda *a, **k: VIRTUAL_ID
    default_mic.get_default_endpoint_ids = lambda: dict(current)

    def fake_set(device_id, roles=default_mic.ROLES):
        calls.append((device_id, tuple(roles)))
        return set_ok

    default_mic.set_default_endpoint = fake_set
    return calls


def _unpatch():
    for name, fn in _ORIGINALS.items():
        setattr(default_mic, name, fn)


def test_activate_saves_previous_and_sets_virtual():
    calls = _patch({"0": REAL_ID, "1": REAL_ID, "2": REAL_ID})
    ok, previous = activate_default_mic()
    assert ok
    assert previous == {"0": REAL_ID, "1": REAL_ID, "2": REAL_ID}
    assert calls == [(VIRTUAL_ID, (0, 1, 2))]


def test_activate_already_virtual_keeps_old_previous():
    # Crash while running: virtual already default, saved previous
    # from before must survive so Stop restores the real mic.
    _patch({"0": VIRTUAL_ID, "1": VIRTUAL_ID,
                         "2": VIRTUAL_ID})
    ok, previous = activate_default_mic({"0": REAL_ID})
    assert ok
    assert previous == {"0": REAL_ID}


def test_activate_no_virtual_device():
    _ORIGINALS.setdefault(
        "find_virtual_mic_endpoint_id",
        default_mic.find_virtual_mic_endpoint_id)
    default_mic.find_virtual_mic_endpoint_id = lambda *a, **k: None
    ok, previous = activate_default_mic({"0": REAL_ID})
    assert not ok
    assert previous == {"0": REAL_ID}


def test_restore_sets_each_role():
    calls = _patch({})
    assert restore_default_mic({"0": REAL_ID, "2": REAL_ID})
    assert calls == [(REAL_ID, (0,)), (REAL_ID, (2,))]


def test_restore_nothing_saved():
    assert restore_default_mic(None)
    assert restore_default_mic({})


def test_restore_skips_virtual_itself():
    calls = _patch({})
    assert restore_default_mic({"1": VIRTUAL_ID})
    assert calls == []


def test_restore_failure_reported():
    _patch({}, set_ok=False)
    assert not restore_default_mic({"0": REAL_ID})


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            try:
                fn()
            finally:
                _unpatch()
            print("PASS", name)
    print("All default-mic tests passed.")
