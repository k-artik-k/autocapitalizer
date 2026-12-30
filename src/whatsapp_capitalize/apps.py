"""Platform-independent app matching for desktop apps, browser tabs, and my_apps.txt."""
from dataclasses import dataclass
import os
import re
import threading


@dataclass(frozen=True)
class AppProfile:
    id: str
    label: str
    default_enabled: bool = True
    win_processes: tuple[str, ...] = ()
    mac_bundle_ids: tuple[str, ...] = ()
    web_titles: tuple[str, ...] = ()


BUILTIN_APPS = (
    AppProfile(
        id="whatsapp",
        label="WhatsApp",
        win_processes=("whatsapp.exe", "whatsapp.root.exe"),
        mac_bundle_ids=("net.whatsapp.WhatsApp",),
        web_titles=("whatsapp web", "whatsapp"),
    ),
    AppProfile(
        id="telegram",
        label="Telegram",
        win_processes=("telegram.exe",),
        mac_bundle_ids=("ru.keepcoder.Telegram", "ph.telegra.Telegraph"),
        web_titles=("telegram web", "telegram"),
    ),
    AppProfile(
        id="discord",
        label="Discord",
        win_processes=("discord.exe", "discordptb.exe", "discordcanary.exe"),
        mac_bundle_ids=("com.hnc.Discord", "com.hnc.DiscordPTB", "com.hnc.DiscordCanary"),
        web_titles=("discord",),
    ),
    AppProfile(
        id="slack",
        label="Slack",
        win_processes=("slack.exe",),
        mac_bundle_ids=("com.tinyspeck.chatlyio",),
        web_titles=("slack",),
    ),
    AppProfile(
        id="signal",
        label="Signal",
        win_processes=("signal.exe",),
        mac_bundle_ids=("org.whispersystems.signal-desktop",),
        web_titles=(),
    ),
    AppProfile(
        id="teams",
        label="Microsoft Teams",
        win_processes=("ms-teams.exe", "teams.exe"),
        mac_bundle_ids=("com.microsoft.teams2", "com.microsoft.teams"),
        web_titles=("microsoft teams",),
    ),
    AppProfile(
        id="google_messages",
        label="Google Messages",
        win_processes=(),
        mac_bundle_ids=(),
        web_titles=("google messages", "messages for web"),
    ),
    AppProfile(
        id="messenger",
        label="Messenger",
        win_processes=(),
        mac_bundle_ids=("com.facebook.Messenger",),
        web_titles=("facebook messenger", "messenger"),
    ),
)

TITLE_MATCH_PROCESSES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    "chromium.exe",
    "applicationframehost.exe",
})

BROWSER_BUNDLE_IDS = frozenset({
    "com.apple.Safari",
    "com.google.Chrome",
    "com.microsoft.edgemac",
    "org.mozilla.firefox",
    "com.brave.Browser",
    "com.operasoftware.Opera",
    "com.vivaldi.Vivaldi",
    "company.thebrowser.Browser",
    "org.chromium.Chromium",
})

_BROWSER_SUFFIXES = (
    " - google chrome",
    " \u2014 google chrome",
    " \u2013 google chrome",
    " - microsoft edge",
    " \u2014 microsoft edge",
    " - mozilla firefox",
    " \u2014 mozilla firefox",
    " - brave",
    " \u2014 brave",
    " - opera",
    " \u2014 opera",
    " - vivaldi",
    " \u2014 vivaldi",
    " - arc",
    " \u2014 arc",
    " - chromium",
    " \u2014 chromium",
)

_UNREAD_RE = re.compile(r"^\(\d+\+?\)\s*")
_EDGE_MORE_PAGES_RE = re.compile(r"\s+and\s+\d+\s+more\s+pages?(?:\s+[-\u2014\u2013]\s+[^-\u2014\u2013]+)?$")
_CHROME_PROFILE_RE = re.compile(r"\s+[-\u2014\u2013]\s+(?:personal|work|profile\s+\d+|incognito|inprivate)$")
_WIN_PROC_RE = re.compile(r"^[A-Za-z0-9._ -]{1,80}\.exe$", re.IGNORECASE)
_MAC_BUNDLE_RE = re.compile(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+){1,12}$")

MAX_FILE_BYTES = 16 * 1024
MAX_CUSTOM_ENTRIES = 100
MAX_TITLE_LEN = 80

_lock = threading.Lock()
_path = None
_signature = None
_auto_reload = True
_custom_win_procs = frozenset()
_custom_mac_bundles = frozenset()
_custom_titles = ()
_status = {"custom_count": 0, "skipped": 0, "error": "", "path": None}


def clean_app_title(title):
    """Strip unread count, profile name, browser suffix, and Edge multi-tab suffix."""
    cleaned = _UNREAD_RE.sub("", (title or "").strip()).lower()
    cleaned = _CHROME_PROFILE_RE.sub("", cleaned).rstrip()
    for suffix in _BROWSER_SUFFIXES:
        if cleaned.endswith(suffix):
            cleaned = cleaned[:-len(suffix)].rstrip()
            break
    cleaned = _EDGE_MORE_PAGES_RE.sub("", cleaned).rstrip()
    cleaned = _CHROME_PROFILE_RE.sub("", cleaned).rstrip()
    return cleaned


def web_title_ok(title, prefixes=None):
    """
    Match chat web-app titles while avoiding arbitrary pages that mention the app name
    (for example, 'WhatsApp - Wikipedia - Google Chrome').
    """
    if prefixes is None:
        prefixes = ("whatsapp web", "whatsapp")
    cleaned = clean_app_title(title)
    if not cleaned:
        return False

    for raw_prefix in prefixes:
        prefix = raw_prefix.lower().strip()
        if not prefix:
            continue
        if cleaned == prefix:
            return True
        if cleaned.startswith(prefix + " | "):
            return True
        if cleaned.endswith(" | " + prefix):
            return True
    return False


def _custom_title_ok(title, prefixes):
    cleaned = clean_app_title(title)
    if not cleaned:
        return False
    for prefix in prefixes:
        if (
            cleaned == prefix
            or cleaned.startswith(prefix + " | ")
            or cleaned.endswith(" | " + prefix)
            or cleaned.startswith(prefix + " - ")
            or cleaned.startswith(prefix + " \u2014 ")
        ):
            return True
    return False


def set_auto_reload(enabled):
    """Disable disk checks during matching when a background thread handles reloads."""
    global _auto_reload
    with _lock:
        _auto_reload = bool(enabled)


def set_folder(folder):
    """Look for my_apps.txt in this folder and load it right away."""
    global _path
    with _lock:
        _path = os.path.join(os.fspath(folder), "my_apps.txt")
    reload_if_changed(force=True)


def status():
    """Return a copy of the latest load status: custom_count, skipped, error, path."""
    with _lock:
        return dict(_status)


def reload_if_changed(force=False):
    """Reload my_apps.txt if its size or nanosecond mtime changed."""
    global _signature, _custom_win_procs, _custom_mac_bundles, _custom_titles, _status
    with _lock:
        path = _path
        prev_sig = _signature
    if not path:
        return False

    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None

    if not force and sig == prev_sig:
        return False

    win_procs = set()
    mac_bundles = set()
    titles = []
    skipped = 0
    error = ""
    count = 0

    if sig is not None:
        if sig[1] > MAX_FILE_BYTES:
            error = f"my_apps.txt is larger than {MAX_FILE_BYTES // 1024} KB and was ignored."
        else:
            try:
                with open(path, encoding="utf-8-sig") as f:
                    for raw_line in f:
                        line = raw_line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if count >= MAX_CUSTOM_ENTRIES:
                            error = f"Only the first {MAX_CUSTOM_ENTRIES} custom apps were loaded."
                            break
                        if line.lower().startswith("title:"):
                            value = line[6:].strip().lower()
                            if 1 <= len(value) <= MAX_TITLE_LEN and value.isprintable():
                                if value not in titles:
                                    titles.append(value)
                                count += 1
                            else:
                                skipped += 1
                        elif _WIN_PROC_RE.match(line):
                            win_procs.add(line.lower())
                            count += 1
                        elif _MAC_BUNDLE_RE.match(line):
                            mac_bundles.add(line)
                            count += 1
                        else:
                            skipped += 1
            except (OSError, UnicodeDecodeError):
                win_procs.clear()
                mac_bundles.clear()
                titles.clear()
                count = 0
                error = "Could not read my_apps.txt as UTF-8 text."

    with _lock:
        if path != _path:
            return False
        _signature = sig
        _custom_win_procs = frozenset(win_procs)
        _custom_mac_bundles = frozenset(mac_bundles)
        _custom_titles = tuple(titles)
        _status = {
            "custom_count": count,
            "skipped": skipped,
            "error": error,
            "path": path,
        }
    return True


def _is_enabled(enabled_apps, app):
    if enabled_apps is None:
        return app.default_enabled
    return bool(enabled_apps.get(app.id, app.default_enabled))


def match_target(platform, app_id, title, enabled_apps=None, all_apps=False):
    """
    Return the display name of the matched app if typing should be helped, else None.
    platform: "win32" or "darwin"
    app_id:   lowercase process name (Windows) or bundle identifier (macOS)
    title:    window title (only used for supported browsers)
    """
    if _auto_reload:
        reload_if_changed()

    if not app_id:
        return None
    if all_apps:
        return "All apps"

    with _lock:
        custom_win_procs = _custom_win_procs
        custom_mac_bundles = _custom_mac_bundles
        custom_titles = _custom_titles

    if platform == "win32":
        proc = app_id.lower()
        for app in BUILTIN_APPS:
            if _is_enabled(enabled_apps, app) and proc in app.win_processes:
                return app.label
        if proc in custom_win_procs:
            return proc
        if proc in TITLE_MATCH_PROCESSES:
            for app in BUILTIN_APPS:
                if _is_enabled(enabled_apps, app) and app.web_titles and web_title_ok(title, app.web_titles):
                    return app.label
            if custom_titles and _custom_title_ok(title, custom_titles):
                return clean_app_title(title)[:40] or "Custom app"
        return None

    if platform == "darwin":
        for app in BUILTIN_APPS:
            if _is_enabled(enabled_apps, app) and app_id in app.mac_bundle_ids:
                return app.label
        if app_id in custom_mac_bundles:
            return app_id.rsplit(".", 1)[-1] or app_id
        if app_id in BROWSER_BUNDLE_IDS:
            for app in BUILTIN_APPS:
                if _is_enabled(enabled_apps, app) and app.web_titles and web_title_ok(title, app.web_titles):
                    return app.label
            if custom_titles and _custom_title_ok(title, custom_titles):
                return clean_app_title(title)[:40] or "Custom app"
        return None

    return None


def is_browser(platform, app_id):
    if platform == "win32":
        return (app_id or "").lower() in TITLE_MATCH_PROCESSES
    if platform == "darwin":
        return app_id in BROWSER_BUNDLE_IDS
    return False


def default_apps_template():
    return (
        "# Add extra apps here, one per line. Save the file and it updates automatically.\n"
        "# Windows desktop app (executable name):\n"
        "# obsidian.exe\n"
        "# notepad.exe\n"
        "# macOS desktop app (bundle identifier):\n"
        "# com.apple.Notes\n"
        "# Browser web app (matches the start of the tab title):\n"
        "# title:Notion\n"
        "# title:Gmail\n"
    )


def default_corrections_template():
    return (
        "# One per line:   what you type = what it becomes\n"
        "# Keys: 1-40 letters, digits, or apostrophes (must include a letter).\n"
        "# Values: 1-120 printable characters. Save as UTF-8.\n"
        "# Lines starting with # are ignored. Save to apply right away.\n"
        "# omw = on my way\n"
        "# ill = I'll\n"
        "# 2mrw = tomorrow\n"
    )
