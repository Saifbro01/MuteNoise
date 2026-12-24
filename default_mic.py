"""Set Mute Noise Microphone as the Windows default recording device.

The virtual mic itself is VB-CABLE's capture endpoint ("CABLE Output",
best-effort renamed to "Mute Noise Microphone" by app.py). While
MuteNoise runs we make that endpoint the default capture device for
all three Windows roles (Console / Multimedia / Communications) via
the undocumented-but-stable IPolicyConfig COM interface - the same
mechanism Windows Sound settings and tools like SoundSwitch use.
That way every app that uses the system default mic automatically
gets the noise-suppressed voice, with no per-app selection.

The previous defaults are remembered and restored on Stop/Exit.
No admin rights are needed for SetDefaultEndpoint (unlike renaming
the endpoint in HKLM). Everything here is best-effort: any failure
returns False/empty and the app keeps working - the user can still
pick "Mute Noise Microphone (CABLE Output)" manually in call apps.

Note: an app that has its own explicit mic selection (not "Default")
keeps that selection; Windows cannot override per-app choices.
"""
import sys
import threading

VIRTUAL_MIC_NAME = "Mute Noise Microphone"
ROLES = (0, 1, 2)  # eConsole, eMultimedia, eCommunications
_E_CAPTURE = 1

_MM_CAPTURE = (r"SOFTWARE\Microsoft\Windows\CurrentVersion"
               r"\MMDevices\Audio\Capture")
# Endpoint property value names that may carry the device name:
# ,2 = device description, ,14 = friendly name, ,6 = interface name.
_NAME_VALUES = (
    "{a45c254e-df1c-4efd-8020-67d146a850e0},2",
    "{a45c254e-df1c-4efd-8020-67d146a850e0},14",
    "{b3f8fa53-0004-438e-9003-51a46e139bfc},6",
)


def is_virtual_mic_name(name):
    low = str(name or "").lower()
    if "cable input" in low:
        return False
    return "cable output" in low or VIRTUAL_MIC_NAME.lower() in low


def endpoint_id(guid):
    """MMDevices capture GUID -> WASAPI endpoint ID."""
    guid = str(guid).strip()
    if not guid.startswith("{"):
        guid = "{" + guid + "}"
    return "{0.0.1.00000000}." + guid


def find_virtual_mic_endpoint_id(winreg_module=None):
    """Endpoint ID of the active CABLE Output / Mute Noise capture
    endpoint from the registry, or None."""
    if winreg_module is None:
        try:
            import winreg as winreg_module
        except Exception:
            return None
    winreg = winreg_module
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _MM_CAPTURE)
    except Exception:
        return None
    try:
        i = 0
        while True:
            try:
                guid = winreg.EnumKey(root, i)
            except OSError:
                return None
            i += 1
            try:
                key = winreg.OpenKey(root, guid)
            except OSError:
                continue
            try:
                try:
                    state, _t = winreg.QueryValueEx(key, "DeviceState")
                    if int(state) != 1:  # not active
                        continue
                except Exception:
                    pass  # no state recorded: still consider it
                try:
                    props = winreg.OpenKey(key, "Properties")
                except OSError:
                    continue
                try:
                    for value_name in _NAME_VALUES:
                        try:
                            val, _t = winreg.QueryValueEx(
                                props, value_name)
                        except OSError:
                            continue
                        if is_virtual_mic_name(val):
                            return endpoint_id(guid)
                finally:
                    winreg.CloseKey(props)
            finally:
                winreg.CloseKey(key)
    except Exception:
        return None
    finally:
        winreg.CloseKey(root)


# ------------------------------------------------------------- COM layer
# IMMDeviceEnumerator / IPolicyConfig via ctypes. Windows only; on
# other platforms these return empty/False so tests can import us.

_CLSID_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_CLSID_POLICY_CONFIG = "{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}"
_IID_POLICY_CONFIG = "{F8679F50-850A-41CF-9C72-430F290290C8}"


def _guid(text):
    import ctypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_ulong),
                    ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort),
                    ("Data4", ctypes.c_ubyte * 8)]

    parts = text.strip("{}").split("-")
    guid = GUID()
    guid.Data1 = int(parts[0], 16)
    guid.Data2 = int(parts[1], 16)
    guid.Data3 = int(parts[2], 16)
    tail = bytes.fromhex(parts[3] + parts[4])
    for i, byte in enumerate(tail):
        guid.Data4[i] = byte
    return guid


_com_local = threading.local()


def _ensure_com(ole32=None):
    """CoInitializeEx exactly once per thread.

    The demand probe polls from the watchdog thread every ~500ms;
    initialising COM on every poll leaked an init count each time
    (never balanced by CoUninitialize) and could flip the thread's
    apartment model. Once per thread is the correct contract; we
    deliberately never CoUninitialize because the watchdog/GUI
    threads use COM for the life of the process."""
    if getattr(_com_local, "initialised", False):
        return True
    if ole32 is None:
        try:
            import ctypes
            ole32 = ctypes.windll.ole32
        except Exception:
            return False
    try:
        # S_OK / S_FALSE (already initialised) are both fine;
        # RPC_E_CHANGED_MODE means the thread is already in a
        # different apartment - COM is usable either way.
        ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
    except Exception:
        return False
    _com_local.initialised = True
    return True


def _com_create(clsid, iid):
    """CoCreateInstance -> interface pointer (c_void_p) or None."""
    import ctypes
    ole32 = ctypes.windll.ole32
    _ensure_com(ole32)
    ptr = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(
        ctypes.byref(_guid(clsid)), None, 0x17,  # CLSCTX_ALL
        ctypes.byref(_guid(iid)), ctypes.byref(ptr))
    if hr != 0 or not ptr.value:
        return None
    return ptr


_proto_cache = {}


def _call(ptr, index, argtypes, *args):
    """Call vtable method `index` on a COM interface pointer.
    WINFUNCTYPE prototypes are cached: the demand poll calls this
    in a loop and rebuilding ctypes prototypes each time is waste."""
    import ctypes
    vtbl = ctypes.cast(
        ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    key = tuple(argtypes)
    proto = _proto_cache.get(key)
    if proto is None:
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                   *argtypes)
        _proto_cache[key] = proto
    return proto(vtbl[index])(ptr, *args)


def _release(ptr):
    if ptr:
        try:
            _call(ptr, 2, [])  # IUnknown::Release
        except Exception:
            pass


def get_default_endpoint_ids():
    """{role_str: endpoint_id} for current default capture devices."""
    if sys.platform != "win32":
        return {}
    try:
        import ctypes
        enumerator = _com_create(_CLSID_ENUMERATOR, _IID_ENUMERATOR)
        if enumerator is None:
            return {}
        result = {}
        try:
            for role in ROLES:
                device = ctypes.c_void_p()
                # IMMDeviceEnumerator::GetDefaultAudioEndpoint (idx 4)
                hr = _call(enumerator, 4,
                           [ctypes.c_int, ctypes.c_int,
                            ctypes.POINTER(ctypes.c_void_p)],
                           _E_CAPTURE, role, ctypes.byref(device))
                if hr != 0 or not device.value:
                    continue
                try:
                    text = ctypes.c_wchar_p()
                    # IMMDevice::GetId (idx 5)
                    hr = _call(device, 5,
                               [ctypes.POINTER(ctypes.c_wchar_p)],
                               ctypes.byref(text))
                    if hr == 0 and text.value:
                        result[str(role)] = text.value
                    if text.value:
                        ctypes.windll.ole32.CoTaskMemFree(text)
                finally:
                    _release(device)
        finally:
            _release(enumerator)
        return result
    except Exception:
        return {}


def set_default_endpoint(device_id, roles=ROLES):
    """IPolicyConfig::SetDefaultEndpoint for each role. True if all
    requested roles were set."""
    if sys.platform != "win32" or not device_id:
        return False
    try:
        import ctypes
        config = _com_create(_CLSID_POLICY_CONFIG, _IID_POLICY_CONFIG)
        if config is None:
            return False
        try:
            ok = True
            for role in roles:
                # IPolicyConfig::SetDefaultEndpoint (idx 13)
                hr = _call(config, 13,
                           [ctypes.c_wchar_p, ctypes.c_int],
                           str(device_id), role)
                ok = ok and hr == 0
            return ok
        finally:
            _release(config)
    except Exception:
        return False


# ------------------------------------------------------------ high level

def activate_default_mic(previous=None):
    """Make the virtual mic the Windows default capture device.

    Returns (ok, previous_defaults_dict). Previous defaults from an
    earlier run are kept when the virtual mic is already default
    (e.g. app crashed while running), so Stop can still restore the
    real mic the user had before MuteNoise.
    """
    virtual = find_virtual_mic_endpoint_id()
    previous = dict(previous or {})
    if not virtual:
        return False, previous
    for role, device_id in get_default_endpoint_ids().items():
        if device_id != virtual:
            previous[role] = device_id
    return set_default_endpoint(virtual), previous


def restore_default_mic(previous):
    """Restore saved previous defaults. True when nothing is left
    to restore (no saved defaults, or all restored)."""
    previous = dict(previous or {})
    if not previous:
        return True
    virtual = find_virtual_mic_endpoint_id()
    ok = True
    for role, device_id in previous.items():
        if not device_id or device_id == virtual:
            continue
        try:
            role_int = int(role)
        except (TypeError, ValueError):
            continue
        ok = set_default_endpoint(device_id, roles=(role_int,)) and ok
    return ok
