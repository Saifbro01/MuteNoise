#!/usr/bin/env python3
"""Build prep the GitHub workflow runs before PyInstaller/Inno.

1. Generate mutenoise.ico + logo.png from embedded base64.
2. Fetch the official VB-CABLE driver pack (fetch_vbcable.py,
   SHA-256 verified) into vbcable/ so installer.iss can bundle it
   into MuteNoise-Setup.exe - permitted by VB-Audio under its
   donationware model, with credit shown in the installer, the
   app and the README. Driver binaries stay out of the repo.
"""
import base64, io, os
from PIL import Image
from donate_assets import LOGO_PNG_B64

HERE = os.path.dirname(os.path.abspath(__file__))

def main():
    logo = Image.open(io.BytesIO(base64.b64decode(LOGO_PNG_B64))).convert("RGBA")
    logo.save(os.path.join(HERE, "logo.png"))
    logo.save(os.path.join(HERE, "mutenoise.ico"),
              sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    print("mutenoise.ico + logo.png generated from embedded logo")
    from fetch_vbcable import fetch_vbcable
    fetch_vbcable()

if __name__ == "__main__":
    main()
