#!/usr/bin/env python3
"""Fetch the official VB-CABLE driver pack for bundling in Setup.

VB-Audio (Vincent Burel, 2026-12-27) permits distributing VB-CABLE
alongside a free/commercial app, embedded in the installation
package including silent installation, provided the donationware
model stays clear: VB-CABLE is a VB-Audio product, official site
www.vb-cable.com, users may support/license it if they find it
useful. MuteNoise shows that credit in the installer
(VB-CABLE-CREDIT.txt), in the app (Donate dialog) and in README.

The driver binaries are NOT stored in this repo. The build
downloads the official pack from VB-Audio, verifies its SHA-256,
and extracts it to vbcable/ (gitignored), which installer.iss
bundles into MuteNoise-Setup.exe. If VB-Audio publishes a newer
pack, update PACK_NAME + PACK_SHA256 together.
"""
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PACK_NAME = "VBCABLE_Driver_Pack46.zip"
PACK_URL = "https://download.vb-audio.com/Download_CABLE/" + PACK_NAME
PACK_SHA256 = ("bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa"
               "2f0ba3e45b6eb90")
DEST = os.path.join(HERE, "vbcable")
REQUIRED = ("VBCABLE_Setup_x64.exe", "VBCABLE_Setup.exe",
            "vbaudio_cable64_win10.sys", "vbMmeCable64_win10.inf")


def _ready():
    return all(os.path.isfile(os.path.join(DEST, name))
               for name in REQUIRED)


def fetch_vbcable(force=False):
    """Download + verify + extract the pack into vbcable/."""
    if _ready() and not force:
        print("VB-CABLE pack already present in vbcable/ - skipping")
        return DEST
    print("Downloading VB-CABLE from official VB-Audio site:")
    print(" ", PACK_URL)
    req = urllib.request.Request(
        PACK_URL, headers={"User-Agent": "MuteNoise-build"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != PACK_SHA256:
        raise SystemExit(
            "VB-CABLE pack checksum mismatch - refusing to bundle.\n"
            "  expected " + PACK_SHA256 + "\n"
            "  got      " + digest + "\n"
            "If VB-Audio published a new pack, verify it on "
            "https://vb-audio.com/Cable/ and update PACK_NAME + "
            "PACK_SHA256 in fetch_vbcable.py.")
    os.makedirs(DEST, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            # Flat pack; keep only plain filenames (no path tricks).
            name = os.path.basename(info.filename)
            if not name or info.is_dir():
                continue
            with zf.open(info) as src, open(
                    os.path.join(DEST, name), "wb") as out:
                out.write(src.read())
    if not _ready():
        raise SystemExit("VB-CABLE pack extracted but required "
                         "files are missing in vbcable/")
    print("VB-CABLE pack verified (SHA-256 OK) and extracted to "
          "vbcable/ for the installer bundle")
    return DEST


if __name__ == "__main__":
    fetch_vbcable(force="--force" in sys.argv)
