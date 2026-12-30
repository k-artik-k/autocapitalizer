from pathlib import Path
import re

from whatsapp_capitalize import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_macos_backend_uses_correct_frameworks_and_option_key_handling():
    source = (ROOT / "src" / "whatsapp_capitalize" / "macos_app.py").read_text(encoding="utf-8")

    assert "from ApplicationServices import" in source
    assert "Quartz.AXIsProcessTrusted" not in source
    assert "CGPreflightScreenCaptureAccess" in source
    assert "NSString.stringWithString_" in source
    assert "kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskControl" in source
    assert "kCGEventLeftMouseDown" in source


def test_windows_backend_has_altgr_mouse_hook_and_lock():
    source = (ROOT / "src" / "whatsapp_capitalize" / "windows_app.py").read_text(encoding="utf-8")

    assert "WH_MOUSE_LL" in source
    assert "VK_RMENU" in source
    assert "_tray_lock" in source
    assert "Typist.MAX_BACKSPACES" in source
    assert "kernel32.CloseHandle(mutex)" in source


def test_release_workflow_and_installer_default_match_package_version():
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    iss = (ROOT / "packaging" / "windows" / "WhatsAppCapitalize.iss").read_text(encoding="utf-8")

    assert f'default: "{__version__}"' in release
    assert re.search(rf'#define MyAppVersion "{re.escape(__version__)}"', iss)
