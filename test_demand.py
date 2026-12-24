"""On-demand mic: demand detection decision + gate hysteresis."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from demand import (SESSION_ACTIVE, SESSION_EXPIRED, SESSION_INACTIVE,
                    DemandGate, sessions_in_use, virtual_mic_in_use)


def test_active_session_from_other_app_is_demand():
    assert sessions_in_use([(SESSION_ACTIVE, 1234, False)],
                           own_pid=999) is True


def test_inactive_or_expired_session_is_no_demand():
    assert sessions_in_use([(SESSION_INACTIVE, 1234, False)],
                           own_pid=999) is False
    assert sessions_in_use([(SESSION_EXPIRED, 1234, False)],
                           own_pid=999) is False
    assert sessions_in_use([], own_pid=999) is False


def test_own_process_and_system_sounds_never_count():
    assert sessions_in_use([(SESSION_ACTIVE, 999, False)],
                           own_pid=999) is False
    assert sessions_in_use([(SESSION_ACTIVE, 0, True)],
                           own_pid=999) is False
    # ...but a real app alongside them still counts.
    assert sessions_in_use([(SESSION_ACTIVE, 999, False),
                            (SESSION_ACTIVE, 1234, False)],
                           own_pid=999) is True


def test_gate_turns_on_immediately_and_off_after_grace():
    gate = DemandGate(idle_grace_s=3.0)
    assert gate.update(True, now=0.0) is True
    assert gate.update(False, now=1.0) is True   # grace period
    assert gate.update(False, now=3.9) is True
    assert gate.update(False, now=4.0) is False  # idle: mic off
    assert gate.update(False, now=9.0) is False
    assert gate.update(True, now=9.1) is True    # instant resume


def test_gate_demand_returning_during_grace_keeps_mic_on():
    gate = DemandGate(idle_grace_s=3.0)
    gate.update(True, now=0.0)
    gate.update(False, now=1.0)
    assert gate.update(True, now=2.0) is True
    # Grace restarts from the next idle moment, not the old one.
    assert gate.update(False, now=2.5) is True
    assert gate.update(False, now=5.4) is True
    assert gate.update(False, now=5.5) is False


def test_gate_unknown_detection_falls_back_to_always_on():
    gate = DemandGate()
    assert gate.update(None, now=0.0) is True
    assert gate.update(None, now=100.0) is True


def test_gate_brief_probe_failure_while_idle_keeps_mic_off():
    gate = DemandGate(idle_grace_s=1.0, unknown_grace_s=5.0)
    gate.update(False, now=0.0)
    assert gate.update(False, now=1.0) is False  # idle
    assert gate.update(None, now=2.0) is False   # hiccup: stay off
    assert gate.update(None, now=6.9) is False
    assert gate.update(None, now=7.0) is True    # persistent: fallback
    # Probe recovering with real demand works again.
    assert gate.update(False, now=8.0) is True   # grace
    assert gate.update(False, now=9.0) is False


def test_default_idle_grace_is_long_enough_for_calls():
    # 3s grace closed/reopened the mic mid-call when apps flipped
    # their session inactive briefly; default must be >=10s.
    gate = DemandGate()
    assert gate.idle_grace_s >= 10.0
    assert gate.update(True, now=0.0) is True
    assert gate.update(False, now=1.0) is True
    assert gate.update(False, now=9.0) is True   # still on
    assert gate.update(True, now=9.5) is True    # demand back, no flap


def test_probe_returns_none_off_windows():
    if sys.platform != "win32":
        assert virtual_mic_in_use() is None


if __name__ == "__main__":
    import traceback
    fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in fns:
        try:
            fn(); print("PASS", name)
        except Exception:
            failed += 1; print("FAIL", name); traceback.print_exc()
    print(f"{len(fns)-failed}/{len(fns)} demand tests passed.")
    raise SystemExit(1 if failed else 0)
