"""Offline tests for updater.py (fake GitHub API responses)."""
import io
import json

from updater import APP_VERSION, check_for_update, is_newer, parse_version


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def opener_for(payload):
    def _open(req, timeout=None):
        return FakeResp(json.dumps(payload).encode())
    return _open


def release(tag, assets=None, **kw):
    base = {"tag_name": tag, "html_url": "https://example.test/rel",
            "assets": assets or []}
    base.update(kw)
    return base


def test_parse_and_compare():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.2") == (1, 2)
    assert parse_version("junk") == (0,)
    assert is_newer("v1.2.0", "1.1.0")
    assert is_newer("v2.0", "1.9.9")
    assert not is_newer("v1.1.0", "1.1.0")
    assert not is_newer("v1.0.9", "1.1.0")
    assert APP_VERSION.count(".") == 2


def test_newer_release_prefers_setup_asset():
    payload = release("v9.9.9", assets=[
        {"name": "MuteNoise.exe",
         "browser_download_url": "https://example.test/portable.exe"},
        {"name": "MuteNoise-Setup.exe",
         "browser_download_url": "https://example.test/setup.exe"},
    ])
    info = check_for_update(opener=opener_for(payload))
    assert info["version"] == "9.9.9"
    assert info["download_url"] == "https://example.test/setup.exe"


def test_same_or_older_returns_none():
    assert check_for_update(
        current="1.1.0", opener=opener_for(release("v1.1.0"))) is None
    assert check_for_update(
        current="1.1.0", opener=opener_for(release("v1.0.0"))) is None


def test_prerelease_and_draft_ignored():
    assert check_for_update(opener=opener_for(
        release("v9.0.0", prerelease=True))) is None
    assert check_for_update(opener=opener_for(
        release("v9.0.0", draft=True))) is None


def test_offline_failure_is_silent():
    def boom(req, timeout=None):
        raise OSError("no internet")
    assert check_for_update(opener=boom) is None


def test_bad_json_is_silent():
    def bad(req, timeout=None):
        return FakeResp(b"not json")
    assert check_for_update(opener=bad) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All updater tests passed.")
