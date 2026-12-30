import pytest

from whatsapp_capitalize import apps


@pytest.fixture(autouse=True)
def reset_apps_state():
    old_path = apps._path
    old_sig = apps._signature
    old_auto = apps._auto_reload
    old_win = apps._custom_win_procs
    old_mac = apps._custom_mac_bundles
    old_titles = apps._custom_titles
    old_status = dict(apps._status)
    apps.set_auto_reload(True)
    apps._path = None
    apps._signature = None
    apps._custom_win_procs = frozenset()
    apps._custom_mac_bundles = frozenset()
    apps._custom_titles = ()
    apps._status = {"custom_count": 0, "skipped": 0, "error": "", "path": None}
    yield
    apps._path = old_path
    apps._signature = old_sig
    apps._auto_reload = old_auto
    apps._custom_win_procs = old_win
    apps._custom_mac_bundles = old_mac
    apps._custom_titles = old_titles
    apps._status = old_status


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("WhatsApp", True),
        ("(3) WhatsApp - Google Chrome", True),
        ("(99+) WhatsApp Web - Google Chrome", True),
        ("WhatsApp Web - Google Chrome", True),
        ("WhatsApp - Mozilla Firefox", True),
        ("WhatsApp \u2014 Mozilla Firefox", True),
        ("WhatsApp and 2 more pages - Personal - Microsoft Edge", True),
        ("WhatsApp - Google Chrome - Personal", True),
        ("WhatsApp - Wikipedia - Google Chrome", False),
        ("WhatsApp - Google Search - Google Chrome", False),
        ("Is WhatsApp safe? - Google Chrome", False),
        ("whatsappfake.com - Google Chrome", False),
    ],
)
def test_web_title_matching_avoids_false_positives_and_matches_whatsapp_web(title, expected):
    assert apps.web_title_ok(title) is expected


def test_matches_multiple_desktop_and_web_apps():
    assert apps.match_target("win32", "whatsapp.root.exe", "") == "WhatsApp"
    assert apps.match_target("win32", "telegram.exe", "") == "Telegram"
    assert apps.match_target("win32", "discord.exe", "") == "Discord"
    assert apps.match_target("win32", "slack.exe", "") == "Slack"
    assert apps.match_target("win32", "signal.exe", "") == "Signal"
    assert apps.match_target("win32", "ms-teams.exe", "") == "Microsoft Teams"
    assert apps.match_target("win32", "chrome.exe", "(2) Discord | #general | Team - Google Chrome") == "Discord"
    assert apps.match_target("win32", "chrome.exe", "Chat | Alice | Microsoft Teams - Google Chrome") == "Microsoft Teams"
    assert apps.match_target("win32", "chrome.exe", "Google Messages - Google Chrome") == "Google Messages"
    assert apps.match_target("win32", "chrome.exe", "Slack | general | MyTeam - Google Chrome") == "Slack"
    assert apps.match_target("win32", "chrome.exe", "Telegram Web - Google Chrome") == "Telegram"
    assert apps.match_target("win32", "chrome.exe", "Messenger - Google Chrome") == "Messenger"

    assert apps.match_target("darwin", "net.whatsapp.WhatsApp", "") == "WhatsApp"
    assert apps.match_target("darwin", "ru.keepcoder.Telegram", "") == "Telegram"
    assert apps.match_target("darwin", "com.hnc.Discord", "") == "Discord"
    assert apps.match_target("darwin", "com.tinyspeck.chatlyio", "") == "Slack"
    assert apps.match_target("darwin", "org.whispersystems.signal-desktop", "") == "Signal"
    assert apps.match_target("darwin", "com.microsoft.teams2", "") == "Microsoft Teams"
    assert apps.match_target("darwin", "com.facebook.Messenger", "") == "Messenger"
    assert apps.match_target("darwin", "company.thebrowser.Browser", "WhatsApp Web - Arc") == "WhatsApp"


def test_respects_enabled_apps_and_all_apps_mode():
    assert apps.match_target("win32", "discord.exe", "", enabled_apps={"discord": False}) is None
    assert apps.match_target("win32", "notepad.exe", "", all_apps=False) is None
    assert apps.match_target("win32", "notepad.exe", "", all_apps=True) == "All apps"


def test_custom_my_apps_file_with_bom_and_validation(tmp_path):
    content = (
        "\ufeff"
        "# Comment\n"
        "obsidian.exe\n"
        "com.apple.Notes\n"
        "title:Notion\n"
        "invalid line!\n"
    )
    (tmp_path / "my_apps.txt").write_bytes(content.encode("utf-8"))
    apps.set_folder(tmp_path)

    status = apps.status()
    assert status["custom_count"] == 3
    assert status["skipped"] == 1
    assert status["error"] == ""

    assert apps.match_target("win32", "obsidian.exe", "") == "obsidian.exe"
    assert apps.match_target("darwin", "com.apple.Notes", "") == "Notes"
    assert apps.match_target("win32", "chrome.exe", "Notion - My Page - Google Chrome") is not None
