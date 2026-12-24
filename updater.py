"""MuteNoise in-app updates via GitHub Releases.

The "server" is GitHub: publishing a version tag (v1.9.1) triggers the
Build workflow, which attaches MuteNoise-Setup.exe + portable exe to a
GitHub Release. Installed apps ask GitHub for the latest release,
show the release notes in an in-app dialog (Skip / Update), download
the Setup exe inside the app with a progress bar, then launch it
silently - the user never has to visit GitHub.

No account, no extra server, no cost. Offline / API failure is silent:
check_for_update() returns None and the app carries on normally.

Trust rules (the downloaded exe is run, so be strict):
- Only a strict vX.Y.Z tag counts; pre-releases/drafts and tags like
  v1.9.1-beta are ignored.
- Only the asset named exactly "MuteNoise-Setup.exe" is downloaded -
  never "any .exe" (that could be the portable build, or worse).
- Download URLs must be https on an allowlisted GitHub host, and
  every redirect must stay https on an allowlisted host.
- The download must match the size GitHub reported exactly, stay
  under a hard size cap, and match the asset's SHA-256 digest when
  the API provides one.
"""
import hashlib
import html
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

APP_VERSION = "1.9.1"
REPO = "Saifbro01/MuteNoise"
LATEST_RELEASE_API = (
    f"https://api.github.com/repos/{REPO}/releases/latest")
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"

SETUP_ASSET_NAME = "MuteNoise-Setup.exe"
# A real Setup is tens of MB. Anything tiny is an error page; anything
# huge is not our installer - refuse both instead of filling the disk.
MIN_SETUP_BYTES = 1024 * 1024
MAX_SETUP_BYTES = 250 * 1024 * 1024
MAX_API_BYTES = 2 * 1024 * 1024

# github.com serves the release-download URL and redirects to a signed
# URL on one of the two asset hosts. Nothing else is ever trusted.
DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
API_HOSTS = frozenset({"api.github.com"})
PAGE_HOSTS = frozenset({"github.com"})

_SEMVER_RE = re.compile(
    r"^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def parse_version(text):
    """Strict semver: 'v1.2.3' -> (1, 2, 3).

    Anything else - '1.2', 'v1.2.3-beta', 'junk', leading zeros -
    returns None, so a pre-release tag can never look like a release.
    """
    match = _SEMVER_RE.match(str(text or "").strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def is_newer(latest, current=APP_VERSION):
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        return False
    return a > b


def _validate_url(url, allowed_hosts):
    """https + allowlisted host + no credentials/odd port, or raise."""
    parsed = urllib.parse.urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        raise ValueError("update URL is not https")
    if host not in allowed_hosts:
        raise ValueError(f"update URL host not allowed: {host or '?'}")
    if parsed.username or parsed.password:
        raise ValueError("update URL must not contain credentials")
    if parsed.port not in (None, 443):
        raise ValueError("update URL must use the default https port")
    return parsed


def _canonical_download_url(tag):
    return (f"https://github.com/{REPO}/releases/download/"
            f"{tag}/{SETUP_ASSET_NAME}")


def _parse_digest(asset):
    """SHA-256 hex from the API asset, '' if absent, raise if bogus.

    GitHub reports e.g. "sha256:abc...". A digest we cannot parse is
    a reason to refuse the update, not to skip verification.
    """
    digest = asset.get("digest")
    if digest is None or digest == "":
        return ""
    text = str(digest).strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    if not _SHA256_RE.match(text):
        raise ValueError("release asset has an unusable digest")
    return text


def _pick_asset(release, tag):
    """(download_url, size, sha256) of the exact Setup asset.

    Returns None when the release has no asset named exactly
    MuteNoise-Setup.exe, or its size/URL/digest is not plausible -
    the caller then offers no update rather than guessing a URL.
    """
    for asset in release.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        if asset.get("name") != SETUP_ASSET_NAME:
            continue
        url = asset.get("browser_download_url") or ""
        try:
            parsed = _validate_url(url, DOWNLOAD_HOSTS)
            # On github.com the path must be this release's Setup;
            # signed asset-host URLs carry an opaque path instead.
            if (parsed.hostname or "").lower() == "github.com":
                want = (f"/{REPO}/releases/download/{tag}/"
                        f"{SETUP_ASSET_NAME}")
                if urllib.parse.unquote(parsed.path) != want:
                    return None
            size = int(asset.get("size") or 0)
            sha256 = _parse_digest(asset)
        except (TypeError, ValueError):
            return None
        if not MIN_SETUP_BYTES <= size <= MAX_SETUP_BYTES:
            return None
        return url, size, sha256
    return None


def check_for_update(current=APP_VERSION, timeout=5, opener=None):
    """Return {'version', 'url', 'download_url', ...} if a newer
    release exists, else None. Never raises (offline, rate limit,
    bad JSON). `timeout` is a total budget across both attempts."""
    info, _ok = check_update_status(current, timeout, opener)
    return info


def _ssl_context():
    """certifi CA bundle when available (frozen exe), else system."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


class _RestrictedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to https on an allowlisted host."""

    def __init__(self, allowed_hosts):
        super().__init__()
        self._allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl, self._allowed_hosts)
        return super().redirect_request(
            req, fp, code, msg, headers, newurl)


def _open(opener, req, timeout, allowed_hosts):
    """Open `req`, enforcing the host allowlist on the final URL too
    (covers injected openers that redirect internally)."""
    _validate_url(req.full_url, allowed_hosts)
    if opener is not None:
        resp = opener(req, timeout=timeout)
    else:
        handlers = [_RestrictedRedirectHandler(allowed_hosts)]
        ctx = _ssl_context()
        if ctx is not None:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        resp = urllib.request.build_opener(*handlers).open(
            req, timeout=timeout)
    geturl = getattr(resp, "geturl", None)
    final_url = geturl() if callable(geturl) else None
    if final_url:
        try:
            _validate_url(final_url, allowed_hosts)
        except Exception:
            try:
                resp.close()
            except Exception:
                pass
            raise
    status = getattr(resp, "status", None)
    if status is None:
        getcode = getattr(resp, "getcode", None)
        status = getcode() if callable(getcode) else None
    if status is not None and int(status) >= 400:
        try:
            resp.close()
        except Exception:
            pass
        raise ValueError(f"update server returned HTTP {status}")
    return resp


def clean_notes(text, limit=3000):
    """Release-notes markdown/HTML -> plain text for the dialog.

    Release bodies are author-controlled markup shown in a plain-text
    widget: strip HTML (dropping script/style contents entirely),
    unescape entities, then flatten the markdown we use.
    """
    raw = str(text or "")
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    raw = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", "",
                 raw, flags=re.I | re.S)
    raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
    raw = re.sub(r"<li\b[^>]*>", "\n- ", raw, flags=re.I)
    raw = re.sub(r"</(p|div|h[1-6]|ul|ol|tr|blockquote)\s*>", "\n",
                 raw, flags=re.I)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = html.unescape(raw)
    raw = "".join(c for c in raw
                  if c in "\n\t" or ord(c) >= 0x20)
    lines = []
    for line in raw.splitlines():
        line = line.strip()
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
          size=0, sha256=""):
    if not is_newer(tag, current):
        return None
    version = ".".join(str(p) for p in parse_version(tag))
    if url:
        try:
            _validate_url(url, PAGE_HOSTS)
        except ValueError:
            url = None
    return {
        "version": version,
        "url": url or f"https://github.com/{REPO}/releases/tag/{tag}",
        "download_url": download_url or _canonical_download_url(tag),
        "notes": clean_notes(notes),
        "size": int(size or 0),
        "sha256": sha256 or "",
    }


def _check_via_api(current, timeout, opener):
    req = urllib.request.Request(LATEST_RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"MuteNoise/{current}",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with _open(opener, req, timeout, API_HOSTS) as resp:
        body = resp.read(MAX_API_BYTES + 1)
    if len(body) > MAX_API_BYTES:
        raise ValueError("GitHub API response too large")
    release = json.loads(body.decode("utf-8"))
    if not isinstance(release, dict):
        raise ValueError("GitHub API response is not an object")
    tag = release.get("tag_name") or ""
    if release.get("draft") or release.get("prerelease"):
        return None
    if parse_version(tag) is None:
        return None  # strict vX.Y.Z only; no pre-release tags
    picked = _pick_asset(release, tag)
    if picked is None:
        # The API answered: this release has no usable Setup asset.
        # Do not fall back to guessing a download URL.
        return None
    download_url, size, sha256 = picked
    return _info(tag, current, release.get("html_url"), download_url,
                 notes=release.get("body") or "", size=size,
                 sha256=sha256)


def _check_via_page(current, timeout, opener):
    """Fallback when api.github.com rate-limits (403, 60/hr/IP
    unauthenticated): github.com/releases/latest redirects to
    /releases/tag/vX.Y.Z and is not API-rate-limited. No size/digest
    is known on this path; download_update still enforces the host
    allowlist, size cap and Content-Length."""
    req = urllib.request.Request(RELEASES_PAGE, headers={
        "User-Agent": f"MuteNoise/{current}",
    })
    with _open(opener, req, timeout, PAGE_HOSTS) as resp:
        final_url = resp.geturl() if hasattr(resp, "geturl") else ""
    match = re.fullmatch(
        rf"https://github\.com/{re.escape(REPO)}"
        r"/releases/tag/(v[0-9]+\.[0-9]+\.[0-9]+)/?",
        final_url or "")
    if not match or parse_version(match.group(1)) is None:
        raise ValueError("no strict release tag in redirect")
    return _info(match.group(1), current, final_url)


def check_update_status(current=APP_VERSION, timeout=10, opener=None):
    """(info_or_None, reached_github_bool). Never raises.

    `timeout` is the total budget for API + fallback together, so a
    slow API cannot make the check hang for 2x the timeout.
    """
    deadline = time.monotonic() + max(0.0, float(timeout))
    for check in (_check_via_api, _check_via_page):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            return check(current, remaining, opener), True
        except Exception:
            continue
    return None, False


# ---------------------------------------------------------- in-app install
def _version_from_url(url):
    match = re.search(r"/releases/download/(v[0-9]+\.[0-9]+\.[0-9]+)/",
                      urllib.parse.urlparse(str(url or "")).path)
    if match and parse_version(match.group(1)) is not None:
        return match.group(1).lstrip("v")
    return None


def _cleanup_old_updates(base_dir, keep_version):
    """Remove other versions' update dirs (and the legacy flat
    MuteNoise-Setup.exe) under base_dir. Best-effort: a still-running
    old installer locking its file must not fail this update."""
    try:
        names = os.listdir(base_dir)
    except Exception:
        return
    for name in names:
        path = os.path.join(base_dir, name)
        try:
            if parse_version(name) is not None and name != keep_version:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path, ignore_errors=True)
            elif name in (SETUP_ASSET_NAME, SETUP_ASSET_NAME + ".part"):
                if os.path.isfile(path):
                    os.remove(path)
        except Exception:
            pass


def download_update(info_or_url, dest_dir=None, progress_cb=None,
                    opener=None, timeout=600):
    """Download the Setup exe inside the app. Returns the file path.

    Streams in chunks, calling progress_cb(done_bytes, total_bytes)
    (total 0 when unknown), into a versioned temp dir
    (%TEMP%\\MuteNoise-update\\<version>\\MuteNoise-Setup.exe),
    cleaning up older versions' dirs first. Writes to a .part file
    and renames only after the download is complete and verified:
    exact expected size (when GitHub reported one), Content-Length
    honoured, hard size cap, SHA-256 match (when the API gave a
    digest), MZ header. A dropped/tampered download never leaves a
    runnable Setup behind. `timeout` is a total deadline, not a
    per-read socket timeout. Raises on failure - the dialog shows
    the error and offers retry.
    """
    if isinstance(info_or_url, dict):
        url = info_or_url.get("download_url") or ""
        expected = int(info_or_url.get("size") or 0)
        sha256 = str(info_or_url.get("sha256") or "").strip().lower()
        version = str(info_or_url.get("version") or "")
        if parse_version(version) is None:
            version = _version_from_url(url) or ""
    else:
        url, expected, sha256 = str(info_or_url or ""), 0, ""
        version = _version_from_url(url) or ""
    parsed = _validate_url(url, DOWNLOAD_HOSTS)
    if not urllib.parse.unquote(parsed.path).endswith(
            "/" + SETUP_ASSET_NAME):
        raise ValueError(
            f"update download is not {SETUP_ASSET_NAME}")
    if expected and not MIN_SETUP_BYTES <= expected <= MAX_SETUP_BYTES:
        raise ValueError("reported update size is not plausible")
    if sha256 and not _SHA256_RE.match(sha256):
        raise ValueError("update digest is not a SHA-256 hex string")

    if dest_dir is None:
        dest_dir = os.path.join(tempfile.gettempdir(), "MuteNoise-update")
    if version:
        _cleanup_old_updates(dest_dir, version)
        dest_dir = os.path.join(dest_dir, version)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, SETUP_ASSET_NAME)
    part = dest + ".part"
    req = urllib.request.Request(url, headers={
        "User-Agent": f"MuteNoise/{APP_VERSION}",
        "Accept": "application/octet-stream",
    })
    deadline = time.monotonic() + max(0.0, float(timeout))
    done = 0
    total = expected
    hasher = hashlib.sha256()
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("update download timed out")
        # Socket timeout bounds a single stall; the deadline below
        # bounds the whole transfer (slow-drip included).
        with _open(opener, req, min(30.0, remaining),
                   DOWNLOAD_HOSTS) as resp:
            headers = getattr(resp, "headers", None)
            content_length = None
            if headers is not None:
                try:
                    raw_len = headers.get("Content-Length")
                    content_length = (int(raw_len)
                                      if raw_len is not None else None)
                except Exception:
                    content_length = None
            if content_length is not None:
                if content_length > MAX_SETUP_BYTES:
                    raise ValueError("update download exceeds size cap")
                if expected and content_length != expected:
                    raise ValueError(
                        "update size does not match GitHub's report")
                total = content_length
            with open(part, "wb") as f:
                while True:
                    if time.monotonic() > deadline:
                        raise TimeoutError("update download timed out")
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    done += len(chunk)
                    if done > MAX_SETUP_BYTES:
                        raise ValueError(
                            "update download exceeds size cap")
                    if expected and done > expected:
                        raise ValueError(
                            "update is larger than GitHub reported")
                    if (content_length is not None
                            and done > content_length):
                        raise ValueError(
                            "update is larger than Content-Length")
                    hasher.update(chunk)
                    f.write(chunk)
                    if progress_cb is not None:
                        progress_cb(done, total)
        if done < MIN_SETUP_BYTES:
            raise ValueError("downloaded file is too small to be Setup")
        if expected and done != expected:
            raise ValueError(
                f"update size mismatch: got {done}, "
                f"GitHub reported {expected}")
        if content_length is not None and done != content_length:
            raise ValueError("update download was truncated")
        if sha256 and hasher.hexdigest() != sha256:
            raise ValueError("update SHA-256 digest mismatch")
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


def launch_installer(path, runner=None, background=False,
                     log_path=None):
    """Start the downloaded Setup silently; caller then exits the app
    so the installer can replace the exe. Returns the Popen object.

    background=True relaunches MuteNoise hidden in the tray after
    the update (installer.iss reads /MUTENOISEBACKGROUND=1) - pass it
    when the update was accepted from a background/tray session.
    log_path adds Inno Setup's native /LOG=<path> for diagnostics.
    """
    args = [path, *INSTALLER_ARGS]
    if background:
        args.append("/MUTENOISEBACKGROUND=1")
    if log_path:
        args.append(f"/LOG={log_path}")
    if runner is not None:
        return runner(args)
    kwargs = {"close_fds": True}
    if os.name == "nt":
        # Detached: installer must survive this app exiting.
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    return subprocess.Popen(args, **kwargs)
