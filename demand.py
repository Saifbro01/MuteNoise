"""On-demand microphone: only capture the real mic when needed.

While MuteNoise runs it normally keeps the real microphone open
continuously, so Windows shows the taskbar "microphone in use" icon
all the time - even when no call app is listening. Users rightly
read that as "my mic is always on".

Fix: watch the virtual mic endpoint (CABLE Output / "Mute Noise
Microphone") for audio sessions from other apps. When another app
has an *active* capture session on it, the real mic must run. When
no app does, the engine closes the real-mic stream (the Windows mic
icon disappears) and reopens it as soon as demand appears.

Detection uses WASAPI session enumeration via ctypes COM
(IAudioSessionManager2 on the capture endpoint), the same data
Windows Sound settings shows per-app. No admin rights needed.

Everything is best-effort: if detection is unavailable (not
Windows, endpoint missing, COM failure) the probe returns None and
the engine falls back to always-on capture, exactly as before.
"""
import os
import sys
import threading
import time

# AudioSessionState values from audiopolicy.h
SESSION_INACTIVE = 0
SESSION_ACTIVE = 1
SESSION_EXPIRED = 2


def sessions_in_use(sessions, own_pid=None):
    """Pure decision: sessions = iterable of (state, pid, is_system).

    True when some other app has an active session. Our own process
    and the system-sounds session never count as demand."""
    if own_pid is None:
        own_pid = os.getpid()
    for state, pid, is_system in sessions:
        if state != SESSION_ACTIVE or is_system:
            continue
        if pid and pid == own_pid:
            continue
        return True
    return False


class DemandGate:
    """Hysteresis around the raw probe so brief session gaps
    (app switching, mute toggles) don't flap the mic open/closed.

    update(demand, now) -> True when capture should run.
    demand: True / False / None (unknown -> always capture)."""

    def __init__(self, idle_grace_s=12.0, unknown_grace_s=5.0):
        # 12s idle grace (was 3s): call apps flip their capture
        # session inactive briefly (mute toggles, device switch,
        # between calls); closing the real mic after only 3s and
        # reopening it chopped the voice repeatedly. The mic icon
        # staying ~12s after a call is the cheaper price.
        self.idle_grace_s = float(idle_grace_s)
        self.unknown_grace_s = float(unknown_grace_s)
        self.active = True        # capture running right now
        self.known = False        # probe has answered at least once
        self._idle_since = None
        self._unknown_since = None

    def update(self, demand, now=None):
        if now is None:
            now = time.monotonic()
        if demand is None:
            # Detection unavailable. If it never worked, never risk
            # a silent mic. If it worked before and we are idle, a
            # brief probe hiccup should not reopen the mic; only a
            # persistent failure falls back to always-on.
            if not self.known or self.active:
                self.active = True
                self._idle_since = None
                return True
            if self._unknown_since is None:
                self._unknown_since = now
                return False
            if now - self._unknown_since >= self.unknown_grace_s:
                self.active = True
                self._unknown_since = None
                return True
            return False
        self.known = True
        self._unknown_since = None
        if demand:
            self.active = True
            self._idle_since = None
            return True
        if not self.active:
            return False
        if self._idle_since is None:
            self._idle_since = now
            return True
        if now - self._idle_since >= self.idle_grace_s:
            self.active = False
            self._idle_since = None
            return False
        return True


# ------------------------------------------------------------- COM layer
# IMMDevice -> IAudioSessionManager2 -> session enumerator, via
# ctypes. Windows only; elsewhere the probe returns None.

_IID_SESSION_MANAGER2 = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
_IID_SESSION_CONTROL2 = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
_CLSID_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"


def _list_sessions(endpoint_id):
    """[(state, pid, is_system), ...] for a capture endpoint, or
    None when enumeration fails."""
    import ctypes

    from default_mic import _call, _com_create, _guid, _release

    enumerator = _com_create(_CLSID_ENUMERATOR, _IID_ENUMERATOR)
    if enumerator is None:
        return None
    device = manager = session_enum = None
    try:
        device = ctypes.c_void_p()
        # IMMDeviceEnumerator::GetDevice (idx 5)
        hr = _call(enumerator, 5,
                   [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)],
                   endpoint_id, ctypes.byref(device))
        if hr != 0 or not device.value:
            return None
        manager = ctypes.c_void_p()
        # IMMDevice::Activate (idx 3) -> IAudioSessionManager2
        hr = _call(device, 3,
                   [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p)],
                   ctypes.byref(_guid(_IID_SESSION_MANAGER2)), 0x17,
                   None, ctypes.byref(manager))
        if hr != 0 or not manager.value:
            return None
        session_enum = ctypes.c_void_p()
        # IAudioSessionManager2::GetSessionEnumerator (idx 5)
        hr = _call(manager, 5, [ctypes.POINTER(ctypes.c_void_p)],
                   ctypes.byref(session_enum))
        if hr != 0 or not session_enum.value:
            return None
        count = ctypes.c_int()
        # IAudioSessionEnumerator::GetCount (idx 3)
        hr = _call(session_enum, 3, [ctypes.POINTER(ctypes.c_int)],
                   ctypes.byref(count))
        if hr != 0:
            return None
        sessions = []
        for i in range(max(0, count.value)):
            control = ctypes.c_void_p()
            # IAudioSessionEnumerator::GetSession (idx 4)
            hr = _call(session_enum, 4,
                       [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
                       i, ctypes.byref(control))
            if hr != 0 or not control.value:
                continue
            try:
                state = ctypes.c_int(SESSION_INACTIVE)
                # IAudioSessionControl::GetState (idx 3)
                _call(control, 3, [ctypes.POINTER(ctypes.c_int)],
                      ctypes.byref(state))
                pid, is_system = 0, False
                control2 = ctypes.c_void_p()
                # IUnknown::QueryInterface (idx 0) -> Control2 for PID
                hr = _call(control, 0,
                           [ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_void_p)],
                           ctypes.byref(_guid(_IID_SESSION_CONTROL2)),
                           ctypes.byref(control2))
                if hr == 0 and control2.value:
                    try:
                        pid_val = ctypes.c_ulong()
                        # IAudioSessionControl2::GetProcessId (idx 14)
                        if _call(control2, 14,
                                 [ctypes.POINTER(ctypes.c_ulong)],
                                 ctypes.byref(pid_val)) == 0:
                            pid = int(pid_val.value)
                        # ::IsSystemSoundsSession (idx 15)
                        is_system = _call(control2, 15, []) == 0
                    finally:
                        _release(control2)
                sessions.append((int(state.value), pid, is_system))
            finally:
                _release(control)
        return sessions
    except Exception:
        return None
    finally:
        _release(session_enum)
        _release(manager)
        _release(device)
        _release(enumerator)


# Poll caching: the watchdog asks every 250ms, but a full probe is
# a registry walk (endpoint lookup) plus COM session enumeration.
# Cache the endpoint ID for 30s (invalidated on enumeration
# failure, e.g. cable replugged/renamed) and the probe result for
# 500ms, so polling is stable at ~2 real probes/second - plenty
# fast to catch a call starting, without COM churn. DemandGate
# hysteresis on top means the mic still opens immediately when a
# fresh probe first reports demand.
_ENDPOINT_TTL_S = 30.0
_RESULT_TTL_S = 0.5
_probe_lock = threading.Lock()
_probe_cache = {"endpoint_id": None, "endpoint_at": 0.0,
                "result": None, "result_at": 0.0, "has_result": False}


def _cached_endpoint_id(now):
    if (_probe_cache["endpoint_id"]
            and now - _probe_cache["endpoint_at"] < _ENDPOINT_TTL_S):
        return _probe_cache["endpoint_id"]
    from default_mic import find_virtual_mic_endpoint_id
    endpoint_id = find_virtual_mic_endpoint_id()
    _probe_cache["endpoint_id"] = endpoint_id
    _probe_cache["endpoint_at"] = now
    return endpoint_id


def virtual_mic_in_use():
    """True: another app is capturing from Mute Noise Microphone.
    False: nobody is. None: cannot tell (fall back to always-on)."""
    if sys.platform != "win32":
        return None
    try:
        with _probe_lock:
            now = time.monotonic()
            if (_probe_cache["has_result"]
                    and now - _probe_cache["result_at"]
                    < _RESULT_TTL_S):
                return _probe_cache["result"]
            endpoint_id = _cached_endpoint_id(now)
            if not endpoint_id:
                result = None
            else:
                sessions = _list_sessions(endpoint_id)
                if sessions is None:
                    # Endpoint may have moved (replug/rename):
                    # forget it so the next probe re-resolves.
                    _probe_cache["endpoint_id"] = None
                    result = None
                else:
                    result = sessions_in_use(sessions)
            _probe_cache["result"] = result
            _probe_cache["result_at"] = now
            _probe_cache["has_result"] = True
            return result
    except Exception:
        return None
