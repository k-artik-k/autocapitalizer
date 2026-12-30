"""macOS menu-bar backend for WhatsApp Capitalise.

Listens for keyboard and mouse-click events only after macOS Accessibility
permission is granted. It modifies text only in enabled desktop apps
(WhatsApp, Telegram, Discord, Slack, Signal, Microsoft Teams, Messenger),
supported browser tabs (requires Screen Recording permission on macOS),
custom apps from my_apps.txt, or all apps when toggled on.

No typed text is logged or saved. Errors only are written to
~/Library/Application Support/WhatsAppCapitalize/error.log.
"""
import fcntl
import os
import plistlib
import subprocess
import sys
import threading

import pystray
from AppKit import NSWorkspace
from Foundation import NSString
from PIL import Image, ImageDraw
import Quartz

try:
    from ApplicationServices import (
        AXIsProcessTrusted,
        AXIsProcessTrustedWithOptions,
        kAXTrustedCheckOptionPrompt,
    )
except ImportError:
    AXIsProcessTrusted = None
    AXIsProcessTrustedWithOptions = None
    kAXTrustedCheckOptionPrompt = None

from whatsapp_capitalize import __version__, apps, autocorrect
from whatsapp_capitalize import settings as settings_store
from whatsapp_capitalize.sentence_engine import Typist, VK_BACK, VK_RETURN

DEBUG = "--debug" in sys.argv
APP_NAME = "WhatsAppCapitalize"
TRAY_TITLE = "WhatsApp Capitalise"
DATA_DIR = os.path.join(os.path.expanduser("~/Library/Application Support"), APP_NAME)
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
CORRECTIONS_PATH = os.path.join(DATA_DIR, "my_corrections.txt")
APPS_PATH = os.path.join(DATA_DIR, "my_apps.txt")
LOCK_PATH = os.path.join(DATA_DIR, "app.lock")
ERROR_LOG_PATH = os.path.join(DATA_DIR, "error.log")
LAUNCH_AGENT_LABEL = "com.whatsappcapitalise.app"
LAUNCH_AGENT_PATH = os.path.expanduser(f"~/Library/LaunchAgents/{LAUNCH_AGENT_LABEL}.plist")
MAX_ERROR_LOG_BYTES = 32 * 1024

# Kept for backwards compatibility with callers/tests importing these names.
WHATSAPP_BUNDLE_IDS = set(apps.BUILTIN_APPS[0].mac_bundle_ids)
BROWSER_BUNDLE_IDS = set(apps.BROWSER_BUNDLE_IDS)
web_title_ok = apps.web_title_ok

# macOS virtual key codes normalized to the Windows-style values understood by
# the platform-neutral sentence engine. Other keys only need their character.
MAC_BACKSPACE = 51
MAC_RETURN = 36
MAC_KEY_F11 = 103
MAC_KEY_F12 = 111
MAC_TO_ENGINE_KEY = {
    48: 0x09,    # Tab
    53: 0x1B,    # Escape
    116: 0x21,   # Page Up
    121: 0x22,   # Page Down
    119: 0x23,   # End
    115: 0x24,   # Home
    123: 0x25,   # Left arrow
    126: 0x26,   # Up arrow
    124: 0x27,   # Right arrow
    125: 0x28,   # Down arrow
    117: 0x2E,   # Forward delete
    MAC_BACKSPACE: VK_BACK,
    MAC_RETURN: VK_RETURN,
}
ENGINE_TO_MAC_KEY = {VK_BACK: MAC_BACKSPACE, VK_RETURN: MAC_RETURN}

MAGIC = 0x57414341

typist = Typist()
tray = None
enabled = True
hook_ok = False
in_target = False
active_app_label = ""
permission_required = False
screen_recording_ok = True
settings = settings_store.default_settings()
swallowed = set()
hotkey_swallowed = set()
_event_tap = None
_event_source = None
_hook_run_loop = None
_hook_thread_obj = None
_lock_handle = None
_stop_event = threading.Event()
_state_lock = threading.Lock()
_tray_lock = threading.Lock()
_icons = {}
_last_tray_state = None
_last_tray_title = None
_last_notice_key = ""


def log_error(message):
    """Append an error line to error.log (size-capped). Never pass typed text or titles."""
    text = str(message).strip()
    if DEBUG:
        print(text)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(ERROR_LOG_PATH) and os.path.getsize(ERROR_LOG_PATH) > MAX_ERROR_LOG_BYTES:
            os.replace(ERROR_LOG_PATH, ERROR_LOG_PATH + ".old")
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass


def frontmost_app():
    try:
        return NSWorkspace.sharedWorkspace().frontmostApplication()
    except Exception:
        return None


def window_title_for_pid(pid):
    """Return the frontmost standard window title owned by *pid*, if present."""
    try:
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        windows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or ()
        for window in windows:
            if window.get(Quartz.kCGWindowOwnerPID) != pid:
                continue
            if window.get(Quartz.kCGWindowLayer, 0) != 0:
                continue
            title = window.get(Quartz.kCGWindowName, "")
            if title:
                return str(title)
    except Exception:
        pass
    return ""


def matched_app(bundle_id, title):
    return apps.match_target(
        "darwin",
        bundle_id,
        title,
        enabled_apps=settings.get("enabled_apps"),
        all_apps=settings.get("all_apps", False),
    )


def is_target(bundle_id, title):
    return matched_app(bundle_id, title) is not None


def foreground_info():
    app = frontmost_app()
    if app is None:
        return "", ""
    bundle_id = str(app.bundleIdentifier() or "")
    title = window_title_for_pid(app.processIdentifier()) if apps.is_browser("darwin", bundle_id) else ""
    if DEBUG:
        print(f"[focus] bundle={bundle_id!r} title={title[:80]!r} match={matched_app(bundle_id, title)!r}")
    return bundle_id, title


def make_icon(state="on", size=64):
    """Draw the green/grey/red status icon."""
    key = (state, size)
    if key in _icons:
        return _icons[key]
    source_size = 256
    image = Image.new("RGBA", (source_size, source_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    colour = {"on": (37, 211, 102), "paused": (120, 124, 130), "error": (222, 62, 62)}[state]
    white = (255, 255, 255, 255)
    draw.rounded_rectangle((8, 8, source_size - 8, source_size - 8), radius=56, fill=colour + (255,))
    if state == "on":
        draw.line([(62, 200), (128, 56), (194, 200)], fill=white, width=30, joint="curve")
        draw.line([(88, 152), (168, 152)], fill=white, width=24)
    elif state == "paused":
        draw.rectangle((84, 64, 116, 192), fill=white)
        draw.rectangle((140, 64, 172, 192), fill=white)
    else:
        draw.rounded_rectangle((112, 56, 144, 150), radius=14, fill=white)
        draw.ellipse((108, 172, 148, 212), fill=white)
    _icons[key] = image.resize((size, size), Image.LANCZOS)
    return _icons[key]


def tray_state():
    if not hook_ok:
        return "error"
    return "on" if enabled else "paused"


def status_text(_item=None):
    if permission_required:
        return "Accessibility permission required"
    if not hook_ok:
        return "Keyboard listener not running"
    if not enabled:
        return "Paused"
    if in_target and active_app_label:
        return f"Active in {active_app_label}"
    if not screen_recording_ok and not settings.get("all_apps", False):
        return "On (grant Screen Recording for browser tabs)"
    return "On - waiting for an enabled app"


def config_warning_text():
    messages = []
    for label, info in (("my_corrections.txt", autocorrect.status()), ("my_apps.txt", apps.status())):
        if info["error"]:
            messages.append(info["error"])
        elif info["skipped"]:
            messages.append(f"{label}: skipped {info['skipped']} invalid line(s).")
    return " ".join(messages)


def refresh_tray(force_menu=False):
    global _last_tray_state, _last_tray_title
    if not tray:
        return
    with _tray_lock:
        try:
            state = tray_state()
            title = f"{TRAY_TITLE} - {status_text()}"
            changed = False
            if state != _last_tray_state:
                tray.icon = make_icon(state)
                _last_tray_state = state
                changed = True
            if title != _last_tray_title:
                tray.title = title
                _last_tray_title = title
                changed = True
            if force_menu or changed:
                tray.update_menu()
        except Exception as exc:
            log_error(f"tray refresh failed: {exc}")


def _queue_refresh(force_menu=False):
    if tray and not _stop_event.is_set():
        threading.Thread(target=refresh_tray, args=(force_menu,), daemon=True).start()


def notify(message):
    try:
        if tray:
            tray.notify(message, TRAY_TITLE)
    except Exception:
        pass


def _check_config_notices():
    global _last_notice_key
    warning = config_warning_text()
    if warning and warning != _last_notice_key:
        _last_notice_key = warning
        notify(warning)
        refresh_tray(force_menu=True)
    elif not warning and _last_notice_key:
        _last_notice_key = ""
        refresh_tray(force_menu=True)


def _check_screen_recording():
    try:
        return bool(Quartz.CGPreflightScreenCaptureAccess())
    except AttributeError:
        return True


def watcher_thread():
    global screen_recording_ok
    while not _stop_event.wait(1.5):
        changed = autocorrect.reload_if_changed()
        changed = apps.reload_if_changed() or changed
        if changed:
            _check_config_notices()
        sr = _check_screen_recording()
        if sr != screen_recording_ok:
            screen_recording_ok = sr
            refresh_tray(force_menu=True)


def _save_settings():
    with _state_lock:
        snapshot = {
            "capitalize": settings["capitalize"],
            "fix_words": settings["fix_words"],
            "all_apps": settings["all_apps"],
            "enabled_apps": dict(settings["enabled_apps"]),
        }
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        settings_store.save(SETTINGS_PATH, snapshot)
    except OSError as exc:
        log_error(f"could not save settings: {exc}")
        notify(f"Could not save settings: {exc}")


def leave_target():
    global in_target, active_app_label
    if in_target or active_app_label:
        typist.lose_track()
        in_target = False
        active_app_label = ""
        swallowed.clear()
        _queue_refresh()


def set_enabled(value):
    global enabled
    enabled = bool(value)
    if not enabled:
        leave_target()
    refresh_tray(force_menu=True)


def toggle_enabled(*_):
    set_enabled(not enabled)


def toggle_capitalize(*_):
    with _state_lock:
        settings["capitalize"] = not settings["capitalize"]
        typist.capitalize = settings["capitalize"]
    _save_settings()
    refresh_tray(force_menu=True)


def toggle_fix_words(*_):
    with _state_lock:
        settings["fix_words"] = not settings["fix_words"]
        typist.fix_words = settings["fix_words"]
    _save_settings()
    refresh_tray(force_menu=True)


def toggle_all_apps(*_):
    with _state_lock:
        settings["all_apps"] = not settings["all_apps"]
        now_all = settings["all_apps"]
    if not now_all:
        leave_target()
    _save_settings()
    refresh_tray(force_menu=True)


def _make_app_toggle(app_id):
    def _toggle(*_):
        with _state_lock:
            current = bool(settings["enabled_apps"].get(app_id, True))
            settings["enabled_apps"][app_id] = not current
        leave_target()
        _save_settings()
        refresh_tray(force_menu=True)
    return _toggle


def _make_app_checked(app_id):
    return lambda _item: bool(settings["enabled_apps"].get(app_id, True))


def startup_command():
    if getattr(sys, "frozen", False):
        return [sys.executable]
    entry_point = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__main__.py")
    return [sys.executable, entry_point]


def startup_enabled():
    return os.path.exists(LAUNCH_AGENT_PATH)


def toggle_startup(*_):
    try:
        if startup_enabled():
            os.remove(LAUNCH_AGENT_PATH)
        else:
            os.makedirs(os.path.dirname(LAUNCH_AGENT_PATH), exist_ok=True)
            plist = {
                "Label": LAUNCH_AGENT_LABEL,
                "ProgramArguments": startup_command(),
                "RunAtLoad": True,
            }
            with open(LAUNCH_AGENT_PATH, "wb") as f:
                plistlib.dump(plist, f)
    except OSError as exc:
        log_error(f"could not change login item: {exc}")
        notify(f"Could not change Start at login: {exc}")
    refresh_tray(force_menu=True)


def _open_path(path, template=None):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if template is not None and not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as file:
                file.write(template)
        subprocess.Popen(["open", path])
    except OSError as exc:
        log_error(f"could not open {os.path.basename(path)}: {exc}")
        notify(f"Could not open {os.path.basename(path)}: {exc}")


def open_corrections(*_):
    _open_path(CORRECTIONS_PATH, apps.default_corrections_template())


def open_apps(*_):
    _open_path(APPS_PATH, apps.default_apps_template())


def open_data_folder(*_):
    _open_path(DATA_DIR)


def open_accessibility_settings(*_):
    try:
        subprocess.Popen([
            "open",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
        ])
    except OSError as exc:
        log_error(f"could not open Accessibility settings: {exc}")


def open_screen_recording_settings(*_):
    try:
        subprocess.Popen([
            "open",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
        ])
    except OSError as exc:
        log_error(f"could not open Screen Recording settings: {exc}")


def _is_accessibility_trusted(prompt=False):
    if AXIsProcessTrusted is None:
        return True
    try:
        if prompt and AXIsProcessTrustedWithOptions is not None and kAXTrustedCheckOptionPrompt is not None:
            return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}))
        return bool(AXIsProcessTrusted())
    except (AttributeError, TypeError) as exc:
        log_error(f"accessibility check failed: {exc}")
        return True


def normalize_key(key_code):
    return MAC_TO_ENGINE_KEY.get(key_code, key_code)


def event_character(event):
    """Get the keyboard-layout-aware text associated with a Quartz key event."""
    try:
        length, text = Quartz.CGEventKeyboardGetUnicodeString(event, 8, None, None)
        return str(text or "")[:1] if length else ""
    except Exception:
        return ""


def _is_our_event(event):
    return Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData) == MAGIC


def _is_private_injected_event(event):
    try:
        source_state = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceStateID)
        return source_state == Quartz.kCGEventSourceStatePrivate
    except AttributeError:
        return False


def _post(event):
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MAGIC)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def send_key(key_code):
    _post(Quartz.CGEventCreateKeyboardEvent(None, key_code, True))
    _post(Quartz.CGEventCreateKeyboardEvent(None, key_code, False))


def send_text(text):
    for char in text:
        ns_char = NSString.stringWithString_(char)
        unit_count = ns_char.length()
        key_down = Quartz.CGEventCreateKeyboardEvent(None, 0, True)
        Quartz.CGEventKeyboardSetUnicodeString(key_down, unit_count, ns_char)
        _post(key_down)
        key_up = Quartz.CGEventCreateKeyboardEvent(None, 0, False)
        Quartz.CGEventKeyboardSetUnicodeString(key_up, unit_count, ns_char)
        _post(key_up)


def send_plan(plan):
    for _ in range(max(0, min(plan.backspaces, Typist.MAX_BACKSPACES))):
        send_key(MAC_BACKSPACE)
    if plan.text:
        send_text(plan.text)
    if plan.vk_after:
        send_key(ENGINE_TO_MAC_KEY.get(plan.vk_after, plan.vk_after))


def _set_hook_ok(value, needs_permission=False):
    global hook_ok, permission_required
    hook_ok = value
    permission_required = needs_permission
    _queue_refresh(force_menu=True)


def _event_callback(_proxy, event_type, event, _refcon):
    global in_target, active_app_label
    try:
        if event_type in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            typist.lose_track()
            swallowed.clear()
            if _event_tap:
                Quartz.CGEventTapEnable(_event_tap, True)
            return event

        if event_type in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown):
            if in_target:
                typist.lose_track()
            return event

        key_code = int(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode))
        if _is_our_event(event):
            return event

        if event_type == Quartz.kCGEventKeyUp:
            if key_code in hotkey_swallowed:
                hotkey_swallowed.discard(key_code)
                return None
            if key_code in swallowed:
                swallowed.discard(key_code)
                return None
            return event
        if event_type != Quartz.kCGEventKeyDown:
            return event

        if _is_private_injected_event(event):
            if in_target:
                typist.lose_track()
            return event

        flags = Quartz.CGEventGetFlags(event)
        command_option = (
            bool(flags & Quartz.kCGEventFlagMaskCommand)
            and bool(flags & Quartz.kCGEventFlagMaskAlternate)
            and not bool(flags & Quartz.kCGEventFlagMaskControl)
        )
        if command_option and key_code == MAC_KEY_F12:
            if key_code not in hotkey_swallowed:
                hotkey_swallowed.add(key_code)
                threading.Thread(target=quit_app, daemon=True).start()
            return None
        if command_option and key_code == MAC_KEY_F11:
            if key_code not in hotkey_swallowed:
                hotkey_swallowed.add(key_code)
                threading.Thread(target=toggle_enabled, daemon=True).start()
            return None

        if not enabled:
            leave_target()
            return event

        bundle_id, title = foreground_info()
        label = matched_app(bundle_id, title)
        if label is None:
            leave_target()
            return event
        if not in_target or label != active_app_label:
            typist.reset()
            in_target = True
            active_app_label = label
            _queue_refresh()

        if key_code in swallowed:
            return None

        # On macOS, Option (Alternate) types accents and symbols, so only Command
        # and Control count as shortcut modifiers.
        combo = bool(flags & (
            Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskControl
        ))
        ch = "" if combo else event_character(event)
        if not combo and (flags & Quartz.kCGEventFlagMaskAlternate) and not ch:
            return event

        plan = typist.process(normalize_key(key_code), ch, combo)
        if plan is None:
            return event
        swallowed.add(key_code)
        send_plan(plan)
        return None
    except Exception as exc:
        log_error(f"event callback error: {type(exc).__name__}: {exc}")
        return event


def hook_thread():
    global _event_tap, _event_source, _hook_run_loop
    if not _is_accessibility_trusted(prompt=True):
        _set_hook_ok(False, needs_permission=True)
        return

    mask = (
        (1 << Quartz.kCGEventKeyDown)
        | (1 << Quartz.kCGEventKeyUp)
        | (1 << Quartz.kCGEventLeftMouseDown)
        | (1 << Quartz.kCGEventRightMouseDown)
    )
    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap,
        Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionDefault,
        mask,
        _event_callback,
        None,
    )
    if tap is None:
        log_error("CGEventTapCreate returned None")
        _set_hook_ok(False, needs_permission=True)
        return

    run_loop = Quartz.CFRunLoopGetCurrent()
    source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    _event_tap, _event_source, _hook_run_loop = tap, source, run_loop
    Quartz.CFRunLoopAddSource(run_loop, source, Quartz.kCFRunLoopDefaultMode)
    Quartz.CGEventTapEnable(tap, True)
    _set_hook_ok(True)
    Quartz.CFRunLoopRun()
    Quartz.CFRunLoopRemoveSource(run_loop, source, Quartz.kCFRunLoopDefaultMode)
    _event_tap, _event_source, _hook_run_loop = None, None, None
    if not _stop_event.is_set():
        _set_hook_ok(False)


def _start_hook_thread():
    global _hook_thread_obj
    thread = threading.Thread(target=hook_thread, daemon=True)
    _hook_thread_obj = thread
    thread.start()
    return thread


def restart_hook(*_):
    typist.lose_track()
    swallowed.clear()
    hotkey_swallowed.clear()
    old_loop = _hook_run_loop
    old_thread = _hook_thread_obj
    if old_loop:
        Quartz.CFRunLoopStop(old_loop)

    def _relaunch():
        if old_thread is not None and old_thread.is_alive():
            old_thread.join(timeout=1.5)
        if not _stop_event.is_set():
            _start_hook_thread()

    threading.Thread(target=_relaunch, daemon=True).start()


def quit_app(*_):
    _stop_event.set()
    if _hook_run_loop:
        Quartz.CFRunLoopStop(_hook_run_loop)
    if tray:
        tray.stop()


def _build_apps_submenu():
    items = [
        pystray.MenuItem(
            "All apps (use anywhere)",
            toggle_all_apps,
            checked=lambda _item: bool(settings["all_apps"]),
        ),
        pystray.Menu.SEPARATOR,
    ]
    for app in apps.BUILTIN_APPS:
        items.append(
            pystray.MenuItem(
                app.label,
                _make_app_toggle(app.id),
                checked=_make_app_checked(app.id),
            )
        )
    items.extend([
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Edit my apps...", open_apps),
    ])
    return pystray.Menu(*items)


def build_menu():
    return pystray.Menu(
        pystray.MenuItem(status_text, lambda *_: None, enabled=False),
        pystray.MenuItem(
            lambda _item: config_warning_text() or "Config files OK",
            lambda *_: None,
            enabled=False,
            visible=lambda _item: bool(config_warning_text()),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Enabled (Cmd+Option+F11)", toggle_enabled,
                         checked=lambda _item: enabled, default=True),
        pystray.MenuItem("Capital at start of sentences", toggle_capitalize,
                         checked=lambda _item: settings["capitalize"]),
        pystray.MenuItem("Fix words (let's, don't, I'm...)", toggle_fix_words,
                         checked=lambda _item: settings["fix_words"]),
        pystray.MenuItem("Apps", _build_apps_submenu()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Start at login", toggle_startup, checked=lambda _item: startup_enabled()),
        pystray.MenuItem("Edit my corrections...", open_corrections),
        pystray.MenuItem("Open settings folder", open_data_folder),
        pystray.MenuItem("Open Accessibility settings", open_accessibility_settings),
        pystray.MenuItem("Open Screen Recording settings", open_screen_recording_settings),
        pystray.MenuItem("Restart keyboard listener", restart_hook),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Tip: Backspace undoes a fix", lambda *_: None, enabled=False),
        pystray.MenuItem(f"Version {__version__}", lambda *_: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit (Cmd+Option+F12)", quit_app),
    )


def acquire_single_instance():
    global _lock_handle
    _lock_handle = open(LOCK_PATH, "a+", encoding="utf-8")
    try:
        fcntl.flock(_lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        _lock_handle.close()
        _lock_handle = None
        return False


def _notify_already_running():
    try:
        subprocess.Popen([
            "osascript",
            "-e",
            f'display notification "{TRAY_TITLE} is already running in the menu bar." with title "{TRAY_TITLE}"',
        ])
    except OSError:
        pass


def main():
    global tray, settings, screen_recording_ok
    os.makedirs(DATA_DIR, exist_ok=True)
    if not acquire_single_instance():
        _notify_already_running()
        return

    try:
        first_run = not os.path.exists(SETTINGS_PATH)
        autocorrect.set_auto_reload(False)
        apps.set_auto_reload(False)
        autocorrect.set_folder(DATA_DIR)
        apps.set_folder(DATA_DIR)
        settings = settings_store.load(SETTINGS_PATH)
        typist.capitalize = settings["capitalize"]
        typist.fix_words = settings["fix_words"]
        screen_recording_ok = _check_screen_recording()

        _start_hook_thread()
        threading.Thread(target=watcher_thread, daemon=True).start()
        tray = pystray.Icon(APP_NAME, make_icon("error"), TRAY_TITLE, build_menu())

        def setup(icon):
            icon.visible = True
            refresh_tray(force_menu=True)
            warning = config_warning_text()
            if warning:
                _check_config_notices()
            elif first_run:
                notify("Running in the menu bar. Grant Accessibility permission to start.")

        tray.run(setup)
    finally:
        _stop_event.set()
        if _lock_handle:
            _lock_handle.close()


if __name__ == "__main__":
    main()
