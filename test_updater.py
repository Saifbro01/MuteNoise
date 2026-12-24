"""Offline tests for updater.py (fake GitHub API responses)."""
import hashlib
import io
import json
import os
import re
import tempfile
import time
import urllib.request

import updater
from updater import (APP_VERSION, check_for_update, check_update_status,
                     clean_notes, download_update, is_newer,
                     launch_installer, parse_version)

HERE = os.path.dirname(os.path.abspath(__file__))
SETUP_SIZE = 2 * 1024 * 1024
SETUP_URL = ("https://github.com/Saifbro01/MuteNoise/releases/"
             "download/v9.9.9/MuteNoise-Setup.exe")


class FakeResp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def geturl(self):
        return None


def opener_for(payload):
    def _open(req, timeout=None):
        return FakeResp(json.dumps(payload).encode())
    return _open


def setup_asset(**kw):
    asset = {"name": "MuteNoise-Setup.exe", "size": SETUP_SIZE,
             "browser_download_url": SETUP_URL}
    asset.update(kw)
    return asset


def release(tag, assets=None, **kw):
    base = {"tag_name": tag,
            "html_url": "https://github.com/Saifbro01/MuteNoise/"
                        f"releases/tag/{tag}",
            "assets": [setup_asset()] if assets is None else assets}
    base.update(kw)
    return base


def payload_bytes():
    return b"MZ" + b"\0" * (SETUP_SIZE - 2)


def test_parse_and_compare_strict_semver():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.2.3") == (1, 2, 3)
    for bad in ("1.2", "v2.0", "v1.2.3-beta", "v1.2.3+build",
                "v01.2.3", "junk", "", None, "v1.2.3.4"):
        assert parse_version(bad) is None, bad
    assert is_newer("v1.2.0", "1.1.0")
    assert is_newer("v2.0.0", "1.9.9")
    assert not is_newer("v1.1.0", "1.1.0")
    assert not is_newer("v1.0.9", "1.1.0")
    assert not is_newer("v9.9.9-beta", "1.1.0")  # pre-release tag
    assert APP_VERSION.count(".") == 2
    assert parse_version(APP_VERSION) is not None


def test_newer_release_picks_exact_setup_asset():
    payload = release("v9.9.9", assets=[
        {"name": "MuteNoise.exe", "size": SETUP_SIZE,
         "browser_download_url": "https://github.com/Saifbro01/"
         "MuteNoise/releases/download/v9.9.9/MuteNoise.exe"},
        setup_asset(),
    ])
    info = check_for_update(opener=opener_for(payload))
    assert info["version"] == "9.9.9"
    assert info["download_url"] == SETUP_URL
    assert info["size"] == SETUP_SIZE
    assert info["sha256"] == ""


def test_no_exact_setup_asset_means_no_update():
    # Portable-only, lookalike names, wrong host/path: never guess.
    cases = [
        [{"name": "MuteNoise.exe", "size": SETUP_SIZE,
          "browser_download_url": SETUP_URL}],
        [setup_asset(name="mutenoise-setup.exe")],
        [setup_asset(name="MuteNoise-Setup.exe.bak")],
        [setup_asset(browser_download_url=
                     "https://evil.example/MuteNoise-Setup.exe")],
        [setup_asset(browser_download_url=
                     "http://github.com/Saifbro01/MuteNoise/releases/"
                     "download/v9.9.9/MuteNoise-Setup.exe")],
        [setup_asset(browser_download_url=
                     "https://github.com/SomeoneElse/MuteNoise/"
                     "releases/download/v9.9.9/MuteNoise-Setup.exe")],
        [setup_asset(size=4242)],                      # implausibly small
        [setup_asset(size=updater.MAX_SETUP_BYTES + 1)],  # over cap
        [setup_asset(digest="sha256:not-hex")],        # unusable digest
        [setup_asset(digest="md5:" + "a" * 32)],
        [],
    ]
    for assets in cases:
        calls = []

        def opener(req, timeout=None, _assets=assets):
            calls.append(req.full_url)
            return FakeResp(json.dumps(
                release("v9.9.9", assets=_assets)).encode())

        info, ok = check_update_status(opener=opener)
        assert info is None and ok, assets
        assert len(calls) == 1  # API answered; no fallback guessing


def test_digest_carried_into_info():
    digest = hashlib.sha256(payload_bytes()).hexdigest()
    info = check_for_update(opener=opener_for(release(
        "v9.9.9", assets=[setup_asset(digest=f"sha256:{digest}")])))
    assert info["sha256"] == digest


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
    assert check_for_update(opener=opener_for(
        release("v9.0.0-beta.1"))) is None


def test_offline_failure_is_silent():
    def boom(req, timeout=None):
        raise OSError("no internet")
    assert check_for_update(opener=boom) is None


def test_bad_json_is_silent():
    def bad(req, timeout=None):
        return FakeResp(b"not json")
    assert check_for_update(opener=bad) is None


def test_api_response_size_capped():
    old = updater.MAX_API_BYTES
    updater.MAX_API_BYTES = 16
    try:
        info, ok = check_update_status(
            opener=opener_for(release("v9.9.9")))
        assert info is None and not ok
    finally:
        updater.MAX_API_BYTES = old


def test_check_timeout_is_total_budget():
    calls = []

    def slow(req, timeout=None):
        calls.append(timeout)
        time.sleep(0.06)
        raise OSError("slow")

    info, ok = check_update_status(timeout=0.05, opener=slow)
    assert info is None and not ok
    assert len(calls) == 1  # budget spent; fallback not attempted
    assert calls[0] <= 0.05


def test_api_rate_limit_falls_back_to_releases_page():
    import urllib.error

    class PageResp(FakeResp):
        def geturl(self):
            return ("https://github.com/Saifbro01/MuteNoise"
                    "/releases/tag/v9.9.9")

    def opener(req, timeout=None):
        if "api.github.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 403, "rate limit exceeded", {}, None)
        return PageResp(b"<html></html>")

    info, ok = check_update_status(current="1.2.0", opener=opener)
    assert ok and info["version"] == "9.9.9"
    assert info["download_url"] == SETUP_URL
    assert info["size"] == 0 and info["sha256"] == ""
    # Same version via fallback: reached GitHub, no update.
    info, ok = check_update_status(current="9.9.9", opener=opener)
    assert ok and info is None


def test_fallback_rejects_prerelease_and_foreign_redirect():
    import urllib.error

    def make_opener(final_url):
        class PageResp(FakeResp):
            def geturl(self):
                return final_url

        def opener(req, timeout=None):
            if "api.github.com" in req.full_url:
                raise urllib.error.HTTPError(
                    req.full_url, 403, "rate limit", {}, None)
            return PageResp(b"")
        return opener

    for final in (
            "https://github.com/Saifbro01/MuteNoise/releases/tag/"
            "v9.9.9-beta",
            "https://evil.example/Saifbro01/MuteNoise/releases/tag/"
            "v9.9.9",
            "http://github.com/Saifbro01/MuteNoise/releases/tag/v9.9.9"):
        info, ok = check_update_status(
            current="1.2.0", opener=make_opener(final))
        assert info is None and not ok, final


def test_redirect_handler_restricts_hosts():
    handler = updater._RestrictedRedirectHandler(updater.DOWNLOAD_HOSTS)
    req = urllib.request.Request(SETUP_URL)
    ok_req = handler.redirect_request(
        req, None, 302, "Found", {},
        "https://release-assets.githubusercontent.com/x/"
        "MuteNoise-Setup.exe?sig=1")
    assert ok_req.full_url.startswith("https://release-assets.")
    for bad in ("https://evil.example/MuteNoise-Setup.exe",
                "http://github.com/MuteNoise-Setup.exe",
                "https://github.com.evil.example/MuteNoise-Setup.exe"):
        try:
            handler.redirect_request(req, None, 302, "Found", {}, bad)
            raise AssertionError(f"redirect accepted: {bad}")
        except ValueError:
            pass


def test_release_notes_and_size_in_info():
    payload = release("v9.9.9", body="## What's new\n- **Dark mode**\n"
                      "- [Faster](https://example.test) mic")
    info = check_for_update(opener=opener_for(payload))
    assert info["size"] == SETUP_SIZE
    assert "What's new" in info["notes"]
    assert "• Dark mode" in info["notes"]
    assert "• Faster mic" in info["notes"]
    assert "https://" not in info["notes"] and "**" not in info["notes"]
    assert clean_notes("") == ""


def test_release_notes_html_cleaned():
    notes = clean_notes(
        "<h2>News</h2><script>alert(1)</script>"
        "<style>.x{}</style><p>Fish &amp; chips</p>"
        "<ul><li><b>Fast</b> mic</li><li>Two<br>lines</li></ul>"
        "<!-- hidden --><img src=x onerror=alert(1)>")
    assert "alert" not in notes and "hidden" not in notes
    assert "<" not in notes and ">" not in notes
    assert "News" in notes and "Fish & chips" in notes
    assert "• Fast mic" in notes and "• Two" in notes


def _dl_opener(payload, headers=None, final_url=None):
    class DLResp(FakeResp):
        pass
    DLResp.headers = headers or {}

    def opener(req, timeout=None):
        resp = DLResp(payload)
        if final_url is not None:
            resp.geturl = lambda: final_url
        return resp
    return opener


def test_download_update_versioned_dir_and_cleanup():
    payload = payload_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    seen = []
    with tempfile.TemporaryDirectory() as d:
        old_dir = os.path.join(d, "1.0.0")
        os.makedirs(old_dir)
        open(os.path.join(old_dir, "MuteNoise-Setup.exe"), "wb").close()
        open(os.path.join(d, "MuteNoise-Setup.exe"), "wb").close()
        open(os.path.join(d, "keep.txt"), "w").close()
        path = download_update(
            {"version": "9.9.9", "download_url": SETUP_URL,
             "size": len(payload), "sha256": digest},
            dest_dir=d,
            progress_cb=lambda done, tot: seen.append((done, tot)),
            opener=_dl_opener(
                payload, {"Content-Length": str(len(payload))},
                final_url="https://release-assets.githubusercontent"
                          ".com/x/MuteNoise-Setup.exe?sig=1"))
        assert path == os.path.join(d, "9.9.9", "MuteNoise-Setup.exe")
        assert os.path.getsize(path) == len(payload)
        assert seen[-1] == (len(payload), len(payload))
        assert not os.path.exists(path + ".part")
        assert not os.path.exists(old_dir)          # old version gone
        assert not os.path.exists(os.path.join(d, "MuteNoise-Setup.exe"))
        assert os.path.exists(os.path.join(d, "keep.txt"))


def test_download_update_rejects_bad_file():
    payload = payload_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    cases = [
        # (info, opener) - every one must raise, leaving no Setup.
        ({"version": "9.9.9", "download_url": SETUP_URL,
          "size": len(payload) + 1}, _dl_opener(payload)),   # short
        ({"version": "9.9.9", "download_url": SETUP_URL,
          "size": len(payload) - 1}, _dl_opener(payload)),   # long
        ({"version": "9.9.9", "download_url": SETUP_URL,
          "size": len(payload), "sha256": "0" * 64},
         _dl_opener(payload)),                               # digest
        ({"version": "9.9.9", "download_url": SETUP_URL,
          "size": len(payload)},
         _dl_opener(payload, {"Content-Length": "123"})),    # CL mismatch
        ({"version": "9.9.9", "download_url": SETUP_URL},
         _dl_opener(payload,
                    {"Content-Length": str(len(payload) + 5)})),  # trunc
        ({"version": "9.9.9", "download_url": SETUP_URL,
          "size": len(payload)},
         _dl_opener(payload, final_url=
                    "https://evil.example/MuteNoise-Setup.exe")),
        ({"version": "9.9.9", "download_url": SETUP_URL},
         _dl_opener(b"<html>" + b"x" * SETUP_SIZE)),          # not MZ
        ({"version": "9.9.9", "download_url": SETUP_URL},
         _dl_opener(b"tiny")),                                # too small
    ]
    for info, opener in cases:
        with tempfile.TemporaryDirectory() as d:
            try:
                download_update(info, dest_dir=d, opener=opener)
                raise AssertionError(f"bad download accepted: {info}")
            except ValueError:
                pass
            leftovers = [os.path.join(r, f) for r, _dirs, files
                         in os.walk(d) for f in files]
            assert leftovers == [], leftovers
    assert digest  # (used above via mismatch case construction)
    for bad_url in (
            "http://github.com/Saifbro01/MuteNoise/releases/download/"
            "v9.9.9/MuteNoise-Setup.exe",
            "https://evil.example/releases/download/v9.9.9/"
            "MuteNoise-Setup.exe",
            "https://github.com/Saifbro01/MuteNoise/releases/download/"
            "v9.9.9/MuteNoise.exe"):  # portable, not Setup
        try:
            download_update(bad_url, opener=_dl_opener(payload))
            raise AssertionError(f"bad URL accepted: {bad_url}")
        except ValueError:
            pass


def test_download_update_size_cap():
    payload = payload_bytes()
    old = updater.MAX_SETUP_BYTES
    updater.MAX_SETUP_BYTES = SETUP_SIZE - 1
    try:
        # Reported size over cap: refused before any request.
        called = []
        try:
            download_update(
                {"version": "9.9.9", "download_url": SETUP_URL,
                 "size": len(payload)},
                opener=lambda req, timeout=None: called.append(1))
            raise AssertionError("over-cap size accepted")
        except ValueError:
            pass
        assert called == []
        # Unreported size streaming over cap: aborted mid-download.
        with tempfile.TemporaryDirectory() as d:
            try:
                download_update(
                    {"version": "9.9.9", "download_url": SETUP_URL},
                    dest_dir=d, opener=_dl_opener(payload))
                raise AssertionError("over-cap stream accepted")
            except ValueError:
                pass
    finally:
        updater.MAX_SETUP_BYTES = old


def test_download_update_total_timeout():
    class SlowResp(FakeResp):
        headers = {}

        def read(self, n=-1):
            time.sleep(0.03)
            return super().read(1024)

    with tempfile.TemporaryDirectory() as d:
        try:
            download_update(
                {"version": "9.9.9", "download_url": SETUP_URL},
                dest_dir=d, timeout=0.05,
                opener=lambda req, timeout=None:
                SlowResp(payload_bytes()))
            raise AssertionError("slow download accepted")
        except TimeoutError:
            pass


def test_launch_installer_silent_args():
    calls = []
    launch_installer("C:/tmp/MuteNoise-Setup.exe",
                     runner=lambda argv: calls.append(argv))
    assert calls == [["C:/tmp/MuteNoise-Setup.exe", "/VERYSILENT",
                      "/SUPPRESSMSGBOXES", "/NORESTART",
                      "/CLOSEAPPLICATIONS"]]
    calls.clear()
    launch_installer("C:/tmp/MuteNoise-Setup.exe",
                     runner=lambda argv: calls.append(argv),
                     background=True, log_path="C:/tmp/setup.log")
    assert calls[0][-2:] == ["/MUTENOISEBACKGROUND=1",
                             "/LOG=C:/tmp/setup.log"]


def test_version_in_sync_everywhere():
    """updater / installer / version_info / app fallback must agree;
    bumping one place only breaks the update offer (RELEASING.md)."""
    def read(name):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            return f.read()

    iss = re.search(r'#define MyAppVersion "([^"]+)"',
                    read("installer.iss")).group(1)
    assert iss == APP_VERSION
    info = read("version_info.txt")
    tuple_version = ".".join(str(p) for p in parse_version(APP_VERSION))
    for field in ("filevers", "prodvers"):
        found = re.search(rf"{field}=\((\d+), (\d+), (\d+), (\d+)\)",
                          info)
        assert found, field
        assert ".".join(found.groups()[:3]) == tuple_version, field
        assert found.group(4) == "0", field
    for field in ("FileVersion", "ProductVersion"):
        found = re.search(rf"'{field}', '([^']+)'", info)
        assert found and found.group(1) == APP_VERSION + ".0", field
    app_fallback = re.search(r'APP_VERSION = "([^"]+)"',
                             read("app.py")).group(1)
    assert app_fallback == APP_VERSION


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All updater tests passed.")
