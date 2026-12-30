# Setup and install

This page shows how to install WhatsApp Capitalise, run it from source, and build release files.

## Download a release build

Download the latest release from [GitHub Releases](https://github.com/k-artik-k/autocapitalizer/releases/latest). You do not need Python to run a release build.

| Computer | File | What to do |
| --- | --- | --- |
| Windows 10/11 (64-bit) | `WhatsAppCapitalize-Setup-<version>-win64.exe` | Run the installer wizard. |
| Windows 10/11 (64-bit), portable | `WhatsAppCapitalize.exe` | Run the file directly with no install. |
| Mac with Apple silicon (M1-M4) | `WhatsAppCapitalize-<version>-macos-arm64.dmg` | Open the DMG and drag `WhatsAppCapitalize.app` into Applications. |
| Intel Mac | `WhatsAppCapitalize-<version>-macos-x86_64.dmg` | Open the DMG and drag `WhatsAppCapitalize.app` into Applications. |

File, folder, and bundle names keep the `WhatsAppCapitalize` spelling so upgrades keep your existing settings and custom lists.

### Windows install

Run the setup file. It installs for the current user, creates a Start Menu shortcut, and optionally adds a desktop shortcut and **Start with Windows**. Uninstalling removes the startup entry if you turned it on from the installer or from the tray menu.

For a silent install:

```powershell
.\WhatsAppCapitalize-Setup-2.2.0-win64.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

### macOS install and permissions

1. Open the DMG and drag `WhatsAppCapitalize.app` into **Applications**.
2. Launch it from **Applications**. It runs as a menu-bar app with no Dock icon (`LSUIElement` is `true` in `Info.plist`).
3. Allow **Accessibility** under **System Settings → Privacy & Security → Accessibility**. macOS requires this before any app can listen for and replace key presses.
4. If you use chat apps in a browser (Safari, Chrome, Edge, Firefox, Brave, Opera, Vivaldi, Arc, or Chromium), also allow **Screen & System Audio Recording** under **System Settings → Privacy & Security → Screen & System Audio Recording**. macOS hides other apps' window titles without it. Native desktop apps work without this permission.
5. If you grant permissions while the app is already open, click **Restart keyboard listener** in the menu.

Unsigned builds can trigger Windows SmartScreen or macOS Gatekeeper warnings. See [Releasing](releasing.md) for signing details.

## Where your files live

The app creates these files in your user settings folder:

| Platform | Settings folder |
| --- | --- |
| Windows | `%APPDATA%\WhatsAppCapitalize` |
| macOS | `~/Library/Application Support/WhatsAppCapitalize` |

Inside that folder:

- `settings.json` — toggles for capitalisation, word fixes, **All apps**, and each built-in app.
- `my_corrections.txt` — your custom word replacements.
- `my_apps.txt` — your extra desktop apps or browser tab title prefixes.
- `error.log` — runtime errors only (size-capped at 32 KB; never contains typed text or window titles).

Uninstalling on Windows leaves this folder alone so upgrades keep your files.

## Run from source

You need Python 3.10 or newer (release builds use Python 3.12).

Windows:

```powershell
python -m pip install -r requirements\windows.txt
python -m pip install -e . --no-deps
python -m whatsapp_capitalize --debug
```

macOS:

```bash
python3 -m pip install -r requirements/macos.txt
python3 -m pip install -e . --no-deps
python3 -m whatsapp_capitalize --debug
```

The `--debug` flag prints focus changes (process name or bundle ID, browser tab title, and matched app) so you can check app matching. Run without `--debug` for normal use.

## Run the tests

The test suite works on Windows, macOS, and Linux and only needs `pytest`:

```bash
python -m pip install -r requirements/dev.txt
python -m compileall -q src tests
python -m pytest -v
```

## Build release packages locally

### Windows

Install Python 3.12+ and [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run:

```powershell
.\scripts\build-windows.ps1
```

The script reads the version from `src/whatsapp_capitalize/__init__.py` and writes:

- `dist\windows\WhatsAppCapitalize.exe` (with Windows version metadata)
- `dist\windows\WhatsAppCapitalize-Setup-<version>-win64.exe`

Add `-SkipInstaller` if Inno Setup is not installed.

### macOS

Build macOS packages on a Mac:

```bash
bash scripts/build-macos.sh
```

The script reads the version from `src/whatsapp_capitalize/__init__.py`, builds inside `.venv-macos`, sets `Info.plist` fields (`LSUIElement`, display name, version), re-signs the bundle, and writes:

- `dist/macos/WhatsAppCapitalize.app`
- `dist/macos/WhatsAppCapitalize-<version>-macos-<arch>.dmg`

Set `TARGET_ARCH=universal2` when running on a universal Python build to target both Apple silicon and Intel.

## Common setup errors

- **`Inno Setup 6 was not found`**: install Inno Setup 6, pass `-InnoSetupCompiler <path>`, or use `-SkipInstaller`.
- **macOS menu says `Accessibility permission required`**: enable the app in Privacy & Security → Accessibility, then click **Restart keyboard listener**.
- **macOS browser tabs are ignored**: enable Screen & System Audio Recording in Privacy & Security; see [Troubleshooting](troubleshooting.md#macos-browser-tabs-are-ignored).
