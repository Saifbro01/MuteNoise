# Publishing a MuteNoise update

GitHub is the update server — no extra server or cost. Installed apps
check for the latest release on startup and pop an in-app dialog with
the release notes and **Skip / Update now** buttons. Update downloads
`MuteNoise-Setup.exe` inside the app (progress bar), installs it
silently (`/VERYSILENT`; installer relaunches MuteNoise) — users never
visit GitHub. Skip is remembered per version; the **Check for
updates** button always shows the dialog again.

## To release a new version

1. Bump the version in **all** places (keep them equal;
   `test_updater.py` fails if they drift):
   - `updater.py` → `APP_VERSION`
   - `app.py` → the fallback `APP_VERSION` (used only if the
     updater import fails)
   - `installer.iss` → `MyAppVersion`
   - `version_info.txt` → `filevers`/`prodvers` tuples **and** the
     `FileVersion`/`ProductVersion` strings (e.g. `(1, 9, 0, 0)`
     and `'2.0.0.0'`)
2. Run tests: `python test_updater.py && python test_default_mic.py && python test_demand.py && python test_app_gui.py && python test_engine.py`
3. Push the code to `main`.
4. Create a version tag and push it, e.g.:
   ```
   git tag v2.0.0
   git push origin v2.0.0
   ```
   (Or on github.com: Releases → Draft a new release → tag `v2.0.0`.)
   The tag must be strict `vX.Y.Z` — pre-release tags such as
   `v2.0.0-beta` are ignored by installed apps on purpose.
5. The **Build MuteNoise** workflow builds `MuteNoise-Setup.exe` +
   portable `MuteNoise.exe` and attaches them to the GitHub Release
   automatically (tag builds only). The installer asset must keep
   the exact name `MuteNoise-Setup.exe`: the updater downloads only
   that asset, checks its size exactly against what GitHub reports,
   and verifies the SHA-256 digest the GitHub API provides for it.
6. Write release notes in the Release body — users see that text as
   "What's new" in the update dialog (plain bullet list is best;
   HTML/markdown is flattened to plain text by the app).
7. Done — every installed MuteNoise pops the Skip/Update dialog on
   next launch and updates in-app; settings in
   `%APPDATA%\MuteNoise` are kept.

## Notes

- Tag must match `APP_VERSION` (`v2.0.0` tag ⇔ `APP_VERSION = "2.0.0"`),
  otherwise apps will keep offering / never offer the update.
- Pre-releases and drafts are ignored by the update check, as are
  non-`vX.Y.Z` tags. A release without an exact
  `MuteNoise-Setup.exe` asset (or with an implausible size/digest)
  offers no update at all.
- The app never auto-installs without the user pressing **Update now**
  in the dialog; download + silent install then happen in-app.
  Downloads land in `%TEMP%\MuteNoise-update\<version>\` and older
  version folders there are cleaned up.
- Portable `MuteNoise.exe` users who update in-app get the
  **installed** version; their portable file is not replaced (the
  README warns them to delete it). There is no portable self-update.
- The installer is 64-bit Windows 10/11 only, refuses to downgrade
  over a newer install (override: `/ALLOWDOWNGRADE=1`), and its
  Desktop-icon/auto-start tasks are unticked by default and skipped
  on update so removed icons/entries are not resurrected.
  `/MUTENOISEBACKGROUND=1` makes a silent install relaunch hidden
  in the tray; `/LOG="C:\path\setup.log"` (native Inno Setup)
  writes an install log for debugging.
- VB-CABLE is bundled in the installer (VB-Audio donationware
  permission, 2026-12-27): the workflow's make_icon.py step runs
  fetch_vbcable.py, which downloads the official driver pack,
  verifies its pinned SHA-256 and extracts it to vbcable/ for
  installer.iss. If VB-Audio ships a new pack, update PACK_NAME +
  PACK_SHA256 in fetch_vbcable.py. Keep the VB-Audio credit
  (installer info page, app Donate dialog, README) - it is a
  condition of the permission. Release notes must say: VB-CABLE
  now included, no separate download, restart PC once after
  first install.
- Uninstall keeps `%APPDATA%\MuteNoise` settings on purpose; see
  the README troubleshooting note for complete removal.
- The app's default language is English (Bangla toggle in-app);
  keep release notes and installer text English-first.
- Offline users see nothing (silent check); the manual button reports
  a connection failure instead of claiming "up to date".
