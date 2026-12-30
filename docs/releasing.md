# Releasing

This page explains how GitHub Actions builds, signs, and publishes releases for Windows and macOS.

## How a release starts

The `Build and publish release` workflow (`.github/workflows/release.yml`) runs when you push a tag matching `v*`:

```bash
git tag v2.2.0
git push origin v2.2.0
```

Before building, the `prepare` job runs `pytest` and checks that the tag version matches `__version__` in `src/whatsapp_capitalize/__init__.py`. If they differ, the workflow fails.

You can also run the workflow manually from **Actions → Build and publish release**. Manual runs upload downloadable workflow artifacts but do not create a GitHub Release.

## What gets published

Every tagged release attaches:

- Windows x64 portable executable (`WhatsAppCapitalize.exe`)
- Windows x64 installer (`WhatsAppCapitalize-Setup-<version>-win64.exe`)
- macOS Apple silicon DMG (`WhatsAppCapitalize-<version>-macos-arm64.dmg`)
- macOS Intel DMG (`WhatsAppCapitalize-<version>-macos-x86_64.dmg`)
- A `.sha256` checksum file next to every downloadable file

## Unsigned builds

No secrets are required to run a release. Without signing secrets, Windows builds are unsigned (SmartScreen may warn) and macOS builds use ad-hoc signing (`codesign --force --deep --sign -`; Gatekeeper will warn).

## Signing and notarization secrets

For public distribution without OS warnings, add these repository secrets under **Settings → Secrets and variables → Actions**. Never commit certificates, passwords, or keys.

| Secret | What it holds | Used for |
| --- | --- | --- |
| `WINDOWS_CERTIFICATE_BASE64` | Base64-encoded PFX code-signing certificate | Windows signing |
| `WINDOWS_CERTIFICATE_PASSWORD` | Password for that PFX certificate | Windows signing |
| `APPLE_CERTIFICATE_BASE64` | Base64-encoded Developer ID Application `.p12` certificate | macOS signing |
| `APPLE_CERTIFICATE_PASSWORD` | Password for that `.p12` certificate | macOS signing |
| `APPLE_CODESIGN_IDENTITY` | Exact identity, for example `Developer ID Application: Name (TEAMID)` | macOS signing |
| `APPLE_KEYCHAIN_PASSWORD` | Password for the temporary runner keychain | macOS signing (optional) |
| `APPLE_NOTARY_KEY_BASE64` | Base64-encoded App Store Connect API key (`.p8`) | macOS notarization |
| `APPLE_NOTARY_KEY_ID` | App Store Connect key ID | macOS notarization |
| `APPLE_NOTARY_ISSUER_ID` | App Store Connect issuer UUID | macOS notarization |

Encode Apple files on macOS before storing them as secrets:

```bash
base64 -i developer-id-application.p12 -o developer-id-application.base64
base64 -i AuthKey_ABC123DEFG.p8 -o AuthKey_ABC123DEFG.base64
```

When macOS signing secrets are set, `scripts/build-macos.sh` updates `Info.plist` and then signs with hardened runtime and timestamp. When notarization secrets are also set, the workflow submits the DMG to Apple's notary service, waits for approval, staples the ticket, and checks the signature with `codesign` and `spctl`.

## Verifying checksums

On macOS or Linux:

```bash
shasum -a 256 -c WhatsAppCapitalize-2.2.0-macos-arm64.dmg.sha256
```

On Windows PowerShell:

```powershell
Get-FileHash .\WhatsAppCapitalize-Setup-2.2.0-win64.exe -Algorithm SHA256
```

Compare the printed hash with the matching `.sha256` file.
