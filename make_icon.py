#!/usr/bin/env python3
"""Generate mutenoise.ico + logo.png from embedded base64 (CI-safe).

Binaries cannot be pushed to the repo, so the GitHub workflow runs
this before PyInstaller (--icon mutenoise.ico) and Inno Setup
(SetupIconFile / shortcut IconFilename).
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

if __name__ == "__main__":
    main()
