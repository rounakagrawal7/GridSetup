# Releasing GRID

## Release flow

1. Update the version in `pyproject.toml` and add the matching `CHANGELOG.md` entry.
2. Run the validation pass:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests
   python tools\build_installer.py --skip-runtime --skip-desktop --output dist\GRID-Setup-smoke.exe
   dist\GRID-Setup-smoke.exe --extract-only $env:TEMP\grid-smoke
   ```
3. Commit and push `master`, then create and push the version tag:
   ```powershell
   git tag v3.3.1
   git push origin master v3.3.1
   ```
4. `.github/workflows/release.yml` runs on the `v*` tag. It builds the Android debug APK (`:androidApp:assembleDebug`), builds the web Command Deck, builds the Compose Desktop distributable, builds `GRID-Setup-<version>.exe` with `--android-apk` (bundled at `android/GRID-Android.apk`), smoke-tests payload extraction and runtime imports, writes `checksums.txt`, uploads the workflow artifact, and publishes the GitHub Release with the installer and checksum.
5. Manual `workflow_dispatch` runs build and upload the installer artifact without publishing a release.

## Unsigned release install note

Public releases are unsigned unless the optional signing secret is configured. Windows SmartScreen may show *"Windows protected your PC"* on first run. The GitHub Release body and README include this note:

> Verify the installer's SHA-256 against `checksums.txt`, then choose **More info → Run anyway**.

```powershell
Get-FileHash .\GRID-Setup-3.3.1.exe -Algorithm SHA256
Get-Content .\checksums.txt
```

The built-in updater verifies the SHA-256 digest published by GitHub Releases before launching an update. A self-signed certificate is only useful for local testing; it still triggers warnings for public users.

## Safe in-app update handoff

`POST /api/v1/update/install` saves memory, writes `run/update_request.json`, stops the host after the HTTP response, and launches detached `grid_core.update_helper`. The helper waits for the host and GRID Desktop processes to exit (new Desktop polls the request marker and exits; stubborn older processes are terminated without killing the helper), retries until Desktop files are writable, clears the request marker, then launches the downloaded installer. Failures clear the request and record `run/update_status.json` + `run/update_helper.log`.

The installer extracts to a sibling `.grid-stage-*` directory, swaps managed directories and backs up other payload files under `.grid-backup-*`, retries locked-file operations, and rolls back to the previous file set on failure. It also stops any running GRID/Desktop/python process from the install directory before applying, so updates launched by older hosts still succeed.

## Optional code signing

`tools/build_installer.py` accepts `--sign-command "<template>"` or the `GRID_SIGN_COMMAND` environment variable. The template must contain `{file}` (quote paths as needed, e.g. `"{file}"`). When configured, the hook runs in this order:

1. every staged Desktop `.exe` (for example `desktop/GRID.exe`) before the payload zip is created;
2. the final `GRID-Setup-<version>.exe` after compilation.

A non-zero exit, missing `{file}`, or missing Desktop executable fails the build, so a partially signed release is never published.

To enable signing in GitHub Actions, add a repository secret named `GRID_SIGN_COMMAND` with a command that signs and timestamp-signs one file in place. The Release workflow runs the hook during the build, then verifies with `Get-AuthenticodeSignature` that the final installer and the extracted Desktop executable both report `Valid`.

Examples of the command shape (use the CLI requirements of your CA or cloud-HSM provider):

```powershell
# Certificate / HSM key available in the Windows certificate store
signtool sign /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256 /sha1 <cert-thumbprint> "{file}"
```

Useful options for GRID:

- **SignPath Foundation** — free code signing for eligible open-source projects (application required).
- **OV certificate + cloud HSM / CI signing** — DigiCert KeyLocker, SSL.com eSigner, Sectigo cloud signing or similar; private keys stay in the provider's HSM and the provider CLI replaces the signing step. OV certificates can be used worldwide.
- **Azure Artifact Signing** (formerly Trusted Signing) — ~$9.99/month, GitHub Actions OIDC integration, no USB token. Public-trust certificates are limited by organization/individual location eligibility (check current Microsoft requirements).

Sign every release with the same verified publisher identity. SmartScreen reputation builds over consistent releases and clean downloads; an EV certificate no longer bypasses warnings. Never commit certificates, private keys, tokens or passwords. Keep signing credentials in GitHub Actions secrets and pass them only to the signing command.

## Local packaging artifacts

```powershell
# Standalone Windows installer (web/dist + Android APK must be built first)
python tools\build_installer.py --build-desktop --android-apk clients\androidApp\build\outputs\apk\debug\androidApp-debug.apk

# Portable source bundle (tracked files only; no config/refs/run/logs)
python tools\build_bundle.py

# Wheel (includes bundled web, skills and third_party data)
python -m pip wheel . --no-deps -w dist
```
