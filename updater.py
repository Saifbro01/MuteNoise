"""MuteNoise in-app updates via GitHub Releases.

The "server" is GitHub: publishing a version tag (v1.5.0) triggers the
Build workflow, which attaches MuteNoise-Setup.exe + portable exe to a
GitHub Release. Installed apps ask GitHub for the latest release,
show the release notes in an in-app dialog (Skip / Update), download
the Setup exe inside the app with a progress bar, then launch it
silently - the user never has to visit GitHub.

No account, no extra server, no cost. Offline / API failure is silent:
check_for_update() returns None and the app carries on normally.
"""
import json
import os
import re
import ssl
import subprocess
import tempfile
import urllib.parse
import urllib.request

APP_VERSION = "1.5.0"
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


def _pick_asset(release):
    """(download_url, size) of the installer asset, else (page, 0)."""
    assets = release.get("assets") or []
    for wanted in ("mutenoise-setup.exe", ".exe"):
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            url = asset.get("browser_download_url")
            if url and name.endswith(wanted):
                try:
                    return url, int(asset.get("size") or 0)
                except Exception:
                    return url, 0
    return release.get("html_url") or RELEASES_PAGE, 0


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


def clean_notes(text, limit=3000):
    """Release-notes markdown -> plain text for the update dialog."""
    lines = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        line = re.sub(r"^#{1,6}\s*", "", line)          # headings
        line = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", line)  # images
        line = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", line)   # links
        line = line.replace("**", "").replace("__", "").replace("`", "")
        if line.startswith(("- ", "* ")):
            line = "• " + line[2:]
        lines.append(line)
    notes = "\n".join(lines).strip()
    notes = re.sub(r"\n{3,}", "\n\n", notes)
    if len(notes) > limit:
        notes = notes[:limit].rstrip() + "…"
    return notes


def _info(tag, current, url=None, download_url=None, notes="",
          size=0):
    if not is_newer(tag, current):
        return None
    version = tag.lstrip("vV")
    return {
        "version": version,
        "url": url or f"https://github.com/{REPO}/releases/tag/{tag}",
        "download_url": download_url or (
            f"https://github.com/{REPO}/releases/download/"
            f"{tag}/MuteNoise-Setup.exe"),
        "notes": clean_notes(notes),
        "size": int(size or 0),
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
    download_url, size = _pick_asset(release)
    return _info(tag, current, release.get("html_url"), download_url,
                 notes=release.get("body") or "", size=size)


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


# ---------------------------------------------------------- in-app install
def _download_name(url):
    name = os.path.basename(
        urllib.parse.urlparse(str(url or "")).path) or ""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    if not name.lower().endswith(".exe"):
        name = "MuteNoise-Setup.exe"
    return name


def download_update(info_or_url, dest_dir=None, progress_cb=None,
                    opener=None, timeout=30):
    """Download the Setup exe inside the app. Returns the file path.

    Streams in chunks, calling progress_cb(done_bytes, total_bytes)
    (total 0 when unknown). Writes to a .part file and renames only
    after a complete, plausible installer (MZ header, >1 MB) arrived,
    so a dropped connection never leaves a broken Setup behind.
    Raises on failure - the dialog shows the error and offers retry.
    """
    if isinstance(info_or_url, dict):
        url = info_or_url.get("download_url") or ""
        expected = int(info_or_url.get("size") or 0)
    else:
        url, expected = str(info_or_url or ""), 0
    if not url.startswith("https://"):
        raise ValueError("update download URL is not https")
    if dest_dir is None:
        dest_dir = os.path.join(tempfile.gettempdir(), "MuteNoise-update")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, _download_name(url))
    part = dest + ".part"
    req = urllib.request.Request(url, headers={
        "User-Agent": f"MuteNoise/{APP_VERSION}",
        "Accept": "application/octet-stream",
    })
    done = 0
    try:
        with _open(opener, req, timeout) as resp:
            total = expected
            headers = getattr(resp, "headers", None)
            if headers is not None:
                try:
                    total = int(headers.get("Content-Length") or total)
                except Exception:
                    pass
            with open(part, "wb") as f:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress_cb is not None:
                        progress_cb(done, total)
        if done < 1024 * 1024:
            raise ValueError("downloaded file is too small to be Setup")
        with open(part, "rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError("downloaded file is not a Windows exe")
        os.replace(part, dest)
    except Exception:
        try:
            os.remove(part)
        except Exception:
            pass
        raise
    if progress_cb is not None:
        progress_cb(done, total or done)
    return dest


# Inno Setup silent flags: no wizard, no message boxes (the VB-CABLE
# prompt is skipped when silent - see installer.iss), no reboot. The
# installer relaunches MuteNoise itself after a silent install.
INSTALLER_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                  "/CLOSEAPPLICATIONS")


def launch_installer(path, runner=None):
    """Start the downloaded Setup silently; caller then exits the app
    so the installer can replace the exe. Returns the Popen object."""
    if runner is not None:
        return runner([path, *INSTALLER_ARGS])
    kwargs = {"close_fds": True}
    if os.name == "nt":
        # Detached: installer must survive this app exiting.
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    return subprocess.Popen([path, *INSTALLER_ARGS], **kwargs)
