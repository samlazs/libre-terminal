# winget manifests

Templates for publishing Libre Terminal to the [Windows Package Manager community repository](https://github.com/microsoft/winget-pkgs)
as `samlazs.LibreTerminal` (manifest schema 1.6.0). They describe the per-user Inno Setup installer
`Libre-Terminal-Setup.exe` built by `scripts/installer/build_installer.ps1` (or the `Windows installer` workflow).

| File | Manifest type |
|---|---|
| `samlazs.LibreTerminal.yaml` | version |
| `samlazs.LibreTerminal.installer.yaml` | installer |
| `samlazs.LibreTerminal.locale.en-US.yaml` | defaultLocale |

## Before each submission

The installer manifest ships with **placeholder** values that must be replaced for every release:

1. Publish `Libre-Terminal-Setup.exe` on the GitHub release and set `InstallerUrl` to that asset's URL.
2. Set `InstallerSha256` to the file's SHA-256 (the `SHA256SUMS.txt` artifact lists it; for a signed build, hash the signed file).
3. Set `PackageVersion` in all three files to the release version (`terminal/version.py`) and update `ReleaseNotesUrl` if you pin it.
4. Check the manifests: `winget validate --manifest scripts\installer\winget`
5. Test an install and an upgrade: `winget settings --enable LocalManifestFiles`, then
   `winget install --manifest scripts\installer\winget`.
6. Copy the three files to `manifests/s/samlazs/LibreTerminal/<version>/` in a fork of `winget-pkgs` and open a pull request.

## Notes

- `InstallerType: inno`, `Scope: user`: the installer needs no administrator rights. The silent switches are Inno Setup's
  (`/VERYSILENT /NORESTART`); a silent install skips the optional "import your data" page. A scripted install can still import
  a ZIP install's data with `/ImportFrom="C:\path\to\Libre-Terminal"`.
- `ProductCode: LibreTerminal_is1` is the installer's Add/Remove Programs key. The in-app updater keeps its `DisplayVersion`
  current after an in-app update, so `winget upgrade` compares the real version.
- `UpgradeBehavior: install` runs the new installer over the old one; the user's `local` folder is never touched by it.
- Until the installer is code-signed, Windows SmartScreen may show a warning on first run.
