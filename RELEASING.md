# Publishing a MuteNoise update

GitHub is the update server — no extra server or cost. Installed apps
check for the latest release on startup and pop an in-app dialog with
the release notes and **Skip / Update now** buttons. Update downloads
`MuteNoise-Setup.exe` inside the app (progress bar), installs it
silently (`/VERYSILENT`; installer relaunches MuteNoise) — users never
visit GitHub. Skip is remembered per version; the **Check for
updates** button always shows the dialog again.

## To release a new version

1. Bump the version in all three places (keep them equal):
   - `updater.py` → `APP_VERSION`
   - `installer.iss` → `MyAppVersion`
   - `version_info.txt` → file/prod version
2. Run tests: `python test_updater.py && python test_default_mic.py && python test_demand.py && python test_app_gui.py && python test_engine.py`
3. Push the code to `main`.
4. Create a version tag and push it, e.g.:
   ```
   git tag v1.3.0
   git push origin v1.3.0
   ```
   (Or on github.com: Releases → Draft a new release → tag `v1.3.0`.)
5. The **Build MuteNoise** workflow builds `MuteNoise-Setup.exe` +
   portable `MuteNoise.exe` and attaches them to the GitHub Release
   automatically (tag builds only).
6. Write release notes in the Release body — users see that text as
   "What's new" in the update dialog (plain bullet list is best).
7. Done — every installed MuteNoise pops the Skip/Update dialog on
   next launch and updates in-app; settings in
   `%APPDATA%\MuteNoise` are kept.

## Notes

- Tag must match `APP_VERSION` (`v1.3.0` tag ⇔ `APP_VERSION = "1.2.0"`),
  otherwise apps will keep offering / never offer the update.
- Pre-releases and drafts are ignored by the update check.
- The app never auto-installs without the user pressing **Update now**
  in the dialog; download + silent install then happen in-app.
- Offline users see nothing (silent check); the manual button reports
  a connection failure instead of claiming "up to date".
