"""MuteNoise update check via GitHub Releases.

The "server" is GitHub: publishing a version tag (v1.3.0) triggers the
Build workflow, which attaches MuteNoise-Setup.exe + portable exe to a
GitHub Release. Installed apps ask the GitHub API for the latest
release and offer the download when it is newer than APP_VERSION.

No account, no extra server, no cost. Offline / API failure is silent:
check_for_update() returns None and the app carries on normally.
"""
import json
import re
import ssl
import urllib.request

APP_VERSION = "1.4.0"
REPO = "Saifbro01/MuteNoise"
LATEST_RELEASE_API = (
    f"https://api.github.com/repos/{REPO}/releases/latest")
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"


def parse_version(text):
    """'v1.2.3' / '1.2' -> (1, 2, 3) tuple; junk -> (0,)."""
    parts = []
    for chunk in str(text or "").strip().lstrip("vV").split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        if digits == "":
            break
        parts.append(int(digits))
    return tuple(parts) or (0,)


def is_newer(latest, current=APP_VERSION):
    a, b = parse_version(latest), parse_version(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def _pick_download_url(release):
    """Prefer the installer asset, then any .exe, then release page."""
    assets = release.get("assets") or []
    for wanted in ("mutenoise-setup.exe", ".exe"):
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            url = asset.get("browser_download_url")
            if url and name.endswith(wanted):
                return url
    return release.get("html_url") or RELEASES_PAGE


def check_for_update(current=APP_VERSION, timeout=5, opener=None):
    """Return {'version', 'url', 'download_url'} if a newer release
    exists, else None. Never raises (offline, rate limit, bad JSON)."""
    info, _ok = check_update_status(current, timeout, opener)
    return info


def _ssl_context():
    """certifi CA bundle when available (frozen exe), else system."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def _open(opener, req, timeout):
    if opener is not None:
        return opener(req, timeout=timeout)
    ctx = _ssl_context()
    if ctx is not None:
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)
    return urllib.request.urlopen(req, timeout=timeout)


def _info(tag, current, url=None, download_url=None):
    if not is_newer(tag, current):
        return None
    version = tag.lstrip("vV")
    return {
        "version": version,
        "url": url or f"https://github.com/{REPO}/releases/tag/{tag}",
        "download_url": download_url or (
            f"https://github.com/{REPO}/releases/download/"
            f"{tag}/MuteNoise-Setup.exe"),
    }


def _check_via_api(current, timeout, opener):
    req = urllib.request.Request(LATEST_RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"MuteNoise/{current}",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with _open(opener, req, timeout) as resp:
        release = json.loads(resp.read().decode("utf-8"))
    tag = release.get("tag_name") or ""
    if not tag or release.get("draft") or release.get("prerelease"):
        return None
    return _info(tag, current, release.get("html_url"),
                 _pick_download_url(release))


def _check_via_page(current, timeout, opener):
    """Fallback when api.github.com rate-limits (403, 60/hr/IP
    unauthenticated): github.com/releases/latest redirects to
    /releases/tag/vX.Y.Z and is not API-rate-limited."""
    req = urllib.request.Request(RELEASES_PAGE, headers={
        "User-Agent": f"MuteNoise/{current}",
    })
    with _open(opener, req, timeout) as resp:
        final_url = resp.geturl()
    match = re.search(r"/releases/tag/(v?[0-9][^/?#]*)", final_url or "")
    if not match:
        raise ValueError("no release tag in redirect")
    return _info(match.group(1), current, final_url)


def check_update_status(current=APP_VERSION, timeout=10, opener=None):
    """(info_or_None, reached_github_bool). Never raises."""
    for check in (_check_via_api, _check_via_page):
        try:
            return check(current, timeout, opener), True
        except Exception:
            continue
    return None, False
