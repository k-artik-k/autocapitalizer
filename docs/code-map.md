# Code map

This page tells you where to look when you want to read or change part of WhatsApp Capitalise.

## If you want to change...

| What you want to change | Look in |
| --- | --- |
| App version number | `src/whatsapp_capitalize/__init__.py` (`__version__` — read by `pyproject.toml` and build scripts) |
| Which OS backend launches | `src/whatsapp_capitalize/__main__.py` |
| Built-in supported apps or browser matching | `src/whatsapp_capitalize/apps.py` (`BUILTIN_APPS`, `clean_app_title`, `web_title_ok`, `match_target`) |
| `my_apps.txt` format or limits | `src/whatsapp_capitalize/apps.py` (`reload_if_changed`, `default_apps_template`) |
| Sentence capitalisation, abbreviations, or undo | `src/whatsapp_capitalize/sentence_engine.py` (`ABBREVIATIONS`, `SentenceTracker`, `Typist`) |
| Built-in contractions or `my_corrections.txt` rules | `src/whatsapp_capitalize/autocorrect.py` (`DEFAULTS`, `clean_entry`, `reload_if_changed`, `fix_for`) |
| Saved toggles and defaults | `src/whatsapp_capitalize/settings.py` (`DEFAULTS`, `load`, `save`) |
| Windows keyboard/mouse hook, AltGr, dead keys, tray menu, startup key | `src/whatsapp_capitalize/windows_app.py` |
| macOS event tap, Accessibility/Screen Recording checks, LaunchAgent, menu bar | `src/whatsapp_capitalize/macos_app.py` |
| Windows portable EXE build and file version metadata | `scripts/build-windows.ps1` |
| Windows installer wizard and uninstall cleanup | `packaging/windows/WhatsAppCapitalize.iss` |
| macOS `.app` bundle, `Info.plist`, signing, and DMG build | `scripts/build-macos.sh` |
| Pull request / `main` test checks | `.github/workflows/verify.yml` |
| Tag-based release build and publishing | `.github/workflows/release.yml` |

## Folders and files

- `assets/` — `icon.ico` (Windows installer/EXE icon) and `icon.png` (256×256 source used to build the macOS `.icns`).
- `docs/` — project documentation (`setup.md`, `how-it-works.md`, `code-map.md`, `troubleshooting.md`, `releasing.md`).
- `packaging/windows/WhatsAppCapitalize.iss` — Inno Setup 6 installer script for Windows.
- `requirements/windows.txt` — Windows runtime and PyInstaller dependencies.
- `requirements/macos.txt` — macOS runtime, PyObjC frameworks, and PyInstaller dependencies.
- `requirements/dev.txt` — test-only dependency (`pytest`).
- `scripts/build-windows.ps1` — builds the Windows portable EXE and Setup installer.
- `scripts/build-macos.sh` — builds the macOS `.app` bundle and `.dmg` image.
- `src/whatsapp_capitalize/` — application source package.
- `tests/test_apps.py` — tests for multi-app matching, browser tab title rules, and `my_apps.txt`.
- `tests/test_backend_static.py` — cross-platform regression checks on backend code and version alignment.
- `tests/test_sentence_engine.py` — tests for capitalisation, abbreviations, deferred period fixes, undo, and `my_corrections.txt`.
- `tests/test_settings.py` — tests for `settings.json` validation and backwards compatibility.
- `pyproject.toml` — package metadata, dynamic version, dependencies, and pytest configuration.
- `.github/workflows/` — GitHub Actions workflows for verification and releases.
