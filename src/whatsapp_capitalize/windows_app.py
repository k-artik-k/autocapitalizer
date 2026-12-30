"""
windows_app.py - Windows tray backend for WhatsApp Capitalise.

Capitalises the first letter of each sentence and fixes common contractions
(lets -> let's, dont -> don't, i -> I ...) in enabled chat apps (WhatsApp,
Telegram, Discord, Slack, Signal, Microsoft Teams, Google Messages, Messenger),
custom apps from my_apps.txt, or all apps when enabled.

    python -m whatsapp_capitalize            run silently (no console window)
    python -m whatsapp_capitalize --debug    print focus changes for debugging

Left-click the tray icon = pause / resume.  Right-click = menu.
Hotkeys: Ctrl+Alt+F11 pause/resume     Ctrl+Alt+F12 quit

Privacy: no network code, and nothing you type is logged or saved. Errors only
are written to %APPDATA%\\WhatsAppCapitalize\\error.log (never typed text or titles).
"""
import ctypes
import os
import shutil
import sys
import threading
import winreg
from ctypes import wintypes

import pystray
from PIL import Image, ImageDraw

from whatsapp_capitalize import __version__, apps, autocorrect
from whatsapp_capitalize import settings as settings_store
from whatsapp_capitalize.sentence_engine import NAV_KEYS, Typist, VK_BACK, VK_RETURN

DEBUG = "--debug" in sys.argv
APP_NAME = "WhatsAppCapitalize"
TRAY_TITLE = "WhatsApp Capitalise"

# Kept for backwards compatibility with callers/tests importing these names.
WHATSAPP_PROCESSES = set(apps.BUILTIN_APPS[0].win_processes)
TITLE_MATCH_PROCESSES = set(apps.TITLE_MATCH_PROCESSES)
web_title_ok = apps.web_title_ok

# Per-user, always writable. Kept as WhatsAppCapitalize so upgrades preserve user files.
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "WhatsAppCapitalize")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
CORRECTIONS_PATH = os.path.join(DATA_DIR, "my_corrections.txt")
APPS_PATH = os.path.join(DATA_DIR, "my_apps.txt")
ERROR_LOG_PATH = os.path.join(DATA_DIR, "error.log")
MAX_ERROR_LOG_BYTES = 32 * 1024


def program_dir():
    base = sys.executable if getattr(sys, "frozen", False) else __file__
    return os.path.dirname(os.path.abspath(base))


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


# ---------------------------------------------------------------------------
# Win32 plumbing
# ---------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT, WM_APP_RESTART = 0x0012, 0x8001
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
WM_LBUTTONDOWN, WM_RBUTTONDOWN = 0x0201, 0x0204
LLKHF_INJECTED = 0x10
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_SHIFT, VK_CONTROL, VK_MENU, VK_CAPITAL = 0x10, 0x11, 0x12, 0x14
VK_LWIN, VK_RWIN, VK_F11, VK_F12 = 0x5B, 0x5C, 0x7A, 0x7B
VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA3, 0xA4, 0xA5
MODIFIER_VKS = {0x10, 0x11, 0x12, 0x14, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
ERROR_ALREADY_EXISTS = 183
MB_OK, MB_ICONINFORMATION = 0x0000, 0x0040
MAGIC = 0x57414341          # tags the keys WE inject, so we never react to them

LRESULT = ctypes.c_ssize_t
ULONG_PTR = wintypes.WPARAM
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HMODULE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HANDLE
user32.CallNextHookEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HANDLE,)
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyState.argtypes = (ctypes.c_int,)
user32.GetKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetKeyboardLayout.argtypes = (wintypes.DWORD,)
user32.GetKeyboardLayout.restype = wintypes.HANDLE
user32.ToUnicodeEx.argtypes = (wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
                               wintypes.LPWSTR, ctypes.c_int, wintypes.UINT, wintypes.HANDLE)
user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
user32.MessageBoxW.restype = ctypes.c_int
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateMutexW.restype = wintypes.HANDLE


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def process_name(pid):
    """Looked up fresh every time (no cache), so a reused PID cannot fool matching."""
    if not pid:
        return ""
    handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return ""


def matched_app(proc, title):
    return apps.match_target(
        "win32",
        proc,
        title,
        enabled_apps=settings.get("enabled_apps"),
        all_apps=settings.get("all_apps", False),
    )


def is_target(proc, title):
    return matched_app(proc, title) is not None


_last_seen = None


def foreground_info():
    global _last_seen
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, "", ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc = process_name(pid.value)
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    if DEBUG and (proc, buf.value) != _last_seen:
        _last_seen = (proc, buf.value)
        shown = buf.value[:60] if apps.is_browser("win32", proc) else "-"
        print(f"[focus] process={proc!r} title={shown!r} match={matched_app(proc, buf.value)!r}")
    return hwnd, proc, buf.value


_pending_dead_key = False


def vk_to_char(hwnd, vk, scan, shift, caps, altgr=False):
    """Return the character this key types right now, respecting layout, Shift, Caps and AltGr."""
    global _pending_dead_key
    state = (ctypes.c_ubyte * 256)()
    if shift:
        state[VK_SHIFT] = 0x80
    if caps:
        state[VK_CAPITAL] = 0x01
    if altgr:
        state[VK_CONTROL] = 0x80
        state[VK_MENU] = 0x80
    layout = user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(hwnd, None))
    buf = ctypes.create_unicode_buffer(8)
    n = user32.ToUnicodeEx(vk, scan, state, buf, len(buf), 0x4, layout)  # 0x4 = don't alter key state
    if n < 0:
        _pending_dead_key = True
        return ""
    if n >= 1:
        return buf.value[:1]
    return ""


def _ki(vk=0, scan=0, flags=0):
    u = _INPUTUNION()
    u.ki = KEYBDINPUT(vk, scan, flags, 0, MAGIC)
    return INPUT(INPUT_KEYBOARD, u)


def send_sequence(backspaces=0, text="", vk_after=0):
    """Press Backspace N times, type `text`, then tap one more key in ONE SendInput call."""
    events = []
    for _ in range(max(0, min(backspaces, Typist.MAX_BACKSPACES))):
        events += [_ki(vk=VK_BACK), _ki(vk=VK_BACK, flags=KEYEVENTF_KEYUP)]
    if text:
        data = text.encode("utf-16-le")                      # emoji = two UTF-16 units
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            events += [_ki(scan=unit, flags=KEYEVENTF_UNICODE),
                       _ki(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    if vk_after:
        events += [_ki(vk=vk_after), _ki(vk=vk_after, flags=KEYEVENTF_KEYUP)]
    if events:
        batch = (INPUT * len(events))(*events)
        user32.SendInput(len(events), batch, ctypes.sizeof(INPUT))


# ---------------------------------------------------------------------------
# State shared between hook thread, watcher thread, and tray thread
# ---------------------------------------------------------------------------
typist = Typist()
tray = None
enabled = True
hook_ok = False
in_target = False
active_app_label = ""
hook_tid = 0
settings = settings_store.default_settings()
_stop_event = threading.Event()
_state_lock = threading.Lock()
_tray_lock = threading.Lock()
_last_tray_state = None
_last_tray_title = None
_last_notice_key = ""


# ---------------------------------------------------------------------------
# Tray icon
# ---------------------------------------------------------------------------
_icons = {}


def make_icon(state="on", size=64):
    """state: on (green A) / paused (grey bars) / error (red !)."""
    key = (state, size)
    if key in _icons:
        return _icons[key]
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    colour = {"on": (37, 211, 102), "paused": (120, 124, 130), "error": (222, 62, 62)}[state]
    white = (255, 255, 255, 255)
    d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=colour + (255,))
    if state == "on":
        d.line([(62, 200), (128, 56), (194, 200)], fill=white, width=30, joint="curve")
        d.line([(88, 152), (168, 152)], fill=white, width=24)
    elif state == "paused":
        d.rectangle((84, 64, 116, 192), fill=white)
        d.rectangle((140, 64, 172, 192), fill=white)
    else:
        d.rounded_rectangle((112, 56, 144, 150), radius=14, fill=white)
        d.ellipse((108, 172, 148, 212), fill=white)
    _icons[key] = img.resize((size, size), Image.LANCZOS)
    return _icons[key]


def tray_state():
    if not hook_ok:
        return "error"
    return "on" if enabled else "paused"


def status_text(_item=None):
    if not hook_ok:
        return "Keyboard hook not running"
    if not enabled:
        return "Paused"
    if in_target and active_app_label:
        return f"Active in {active_app_label}"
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
            status = status_text()
            title = f"{TRAY_TITLE} - {status}"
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


# ---------------------------------------------------------------------------
# Background file watcher (keeps disk I/O completely out of the keyboard hook)
# ---------------------------------------------------------------------------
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


def watcher_thread():
    while not _stop_event.wait(1.5):
        changed = autocorrect.reload_if_changed()
        changed = apps.reload_if_changed() or changed
        if changed:
            _check_config_notices()


# ---------------------------------------------------------------------------
# Menu actions
# ---------------------------------------------------------------------------
swallowed = set()          # typing keys whose real key-down we replaced
hotkey_swallowed = set()   # hotkey VKs (kept separate so pause doesn't drop them)


def leave_target():
    """Called when leaving an enabled app or pausing: forget typed text and clear typing swallows."""
    global in_target, active_app_label, _pending_dead_key
    changed = False
    if in_target or active_app_label:
        typist.lose_track()
        in_target = False
        active_app_label = ""
        _pending_dead_key = False
        swallowed.clear()
        changed = True
    if changed:
        _queue_refresh()


def set_enabled(value):
    global enabled
    enabled = bool(value)
    if not enabled:
        leave_target()
    refresh_tray(force_menu=True)


def toggle_enabled(*_):
    set_enabled(not enabled)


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


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    entry_point = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__main__.py")
    return f'"{pythonw}" "{entry_point}"'


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def toggle_startup(*_):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if startup_enabled():
                winreg.DeleteValue(key, APP_NAME)
            else:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, startup_command())
    except OSError as exc:
        log_error(f"could not change startup setting: {exc}")
        notify(f"Could not change startup setting: {exc}")
    refresh_tray(force_menu=True)


def _open_file(path, template=None):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if template is not None and not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(template)
        os.startfile(path)
    except OSError as exc:
        log_error(f"could not open {os.path.basename(path)}: {exc}")
        notify(f"Could not open {os.path.basename(path)}: {exc}")


def open_corrections(*_):
    _open_file(CORRECTIONS_PATH, apps.default_corrections_template())


def open_apps(*_):
    _open_file(APPS_PATH, apps.default_apps_template())


def open_data_folder(*_):
    _open_file(DATA_DIR)


def restart_hook(*_):
    if hook_tid:
        user32.PostThreadMessageW(hook_tid, WM_APP_RESTART, 0, 0)


def quit_app(*_):
    _stop_event.set()
    if hook_tid:
        user32.PostThreadMessageW(hook_tid, WM_QUIT, 0, 0)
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
        pystray.MenuItem("Enabled (Ctrl+Alt+F11)", toggle_enabled,
                         checked=lambda _item: enabled, default=True),
        pystray.MenuItem("Capital at start of sentences", toggle_capitalize,
                         checked=lambda _item: settings["capitalize"]),
        pystray.MenuItem("Fix words (let's, don't, I'm...)", toggle_fix_words,
                         checked=lambda _item: settings["fix_words"]),
        pystray.MenuItem("Apps", _build_apps_submenu()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Start with Windows", toggle_startup, checked=lambda _item: startup_enabled()),
        pystray.MenuItem("Edit my corrections...", open_corrections),
        pystray.MenuItem("Open settings folder", open_data_folder),
        pystray.MenuItem("Restart keyboard hook", restart_hook),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Tip: Backspace undoes a fix", lambda *_: None, enabled=False),
        pystray.MenuItem(f"Version {__version__}", lambda *_: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit (Ctrl+Alt+F12)", quit_app),
    )


# ---------------------------------------------------------------------------
# Low-level keyboard & mouse hooks (dedicated thread; keep fast, no disk I/O)
# ---------------------------------------------------------------------------
def handle_keydown(kb):
    """Return True to block the real key press."""
    global in_target, active_app_label, _pending_dead_key
    vk = kb.vkCode
    ctrl, alt = key_down(VK_CONTROL), key_down(VK_MENU)
    win = key_down(VK_LWIN) or key_down(VK_RWIN)

    if ctrl and alt and not win and vk == VK_F12:
        if vk not in hotkey_swallowed:
            hotkey_swallowed.add(vk)
            threading.Thread(target=quit_app, daemon=True).start()
        return True
    if ctrl and alt and not win and vk == VK_F11:
        if vk not in hotkey_swallowed:
            hotkey_swallowed.add(vk)
            threading.Thread(target=toggle_enabled, daemon=True).start()
        return True
    if not enabled:
        leave_target()
        return False
    if vk in MODIFIER_VKS:
        return False

    hwnd, proc, title = foreground_info()
    label = matched_app(proc, title)
    if label is None:
        leave_target()
        return False
    if not in_target or label != active_app_label:
        typist.reset()
        in_target = True
        active_app_label = label
        _pending_dead_key = False
        _queue_refresh()

    if vk in swallowed:                  # auto-repeat of a key we already replaced
        return True

    # On European/international layouts, AltGr arrives as LCtrl + RAlt.
    altgr = (
        key_down(VK_RMENU)
        and ctrl
        and not key_down(VK_LMENU)
        and not key_down(VK_RCONTROL)
        and not win
    )
    combo = False if altgr else (ctrl or alt or win)
    shift = key_down(VK_SHIFT)
    caps = bool(user32.GetKeyState(VK_CAPITAL) & 1)

    if _pending_dead_key:
        _pending_dead_key = False
        if vk in NAV_KEYS or vk == VK_RETURN or vk == VK_BACK or combo:
            typist.process(vk, "", combo)
            return False
        # The dead key + this key combine into an accented character we cannot
        # read safely with ToUnicodeEx flag 0x4, so pass it through unchanged.
        typist.lose_track()
        return False

    ch = "" if combo else vk_to_char(hwnd, vk, kb.scanCode, shift, caps, altgr=altgr)
    if _pending_dead_key:
        return False

    plan = typist.process(vk, ch, combo)
    if plan is None:
        return False
    swallowed.add(vk)
    send_sequence(plan.backspaces, plan.text, plan.vk_after)
    return True


@HOOKPROC
def hook_proc(n_code, w_param, l_param):
    try:
        if n_code == 0:
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if kb.flags & LLKHF_INJECTED:
                # Our own keys pass untouched. Keys injected by other tools mean
                # we no longer know what is on screen.
                if kb.dwExtraInfo != MAGIC and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN) and in_target:
                    typist.lose_track()
            elif w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                if handle_keydown(kb):
                    return 1
            elif w_param in (WM_KEYUP, WM_SYSKEYUP):
                if kb.vkCode in hotkey_swallowed:
                    hotkey_swallowed.discard(kb.vkCode)
                    return 1
                if kb.vkCode in swallowed:
                    swallowed.discard(kb.vkCode)
                    return 1
    except Exception as exc:                             # never break the user's typing
        log_error(f"hook error: {type(exc).__name__}: {exc}")
    return user32.CallNextHookEx(None, n_code, w_param, l_param)


@HOOKPROC
def mouse_proc(n_code, w_param, l_param):
    global _pending_dead_key
    try:
        if n_code == 0 and w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN) and in_target:
            typist.lose_track()
            _pending_dead_key = False
    except Exception:
        pass
    return user32.CallNextHookEx(None, n_code, w_param, l_param)


def _install_hooks():
    module = kernel32.GetModuleHandleW(None)
    kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc, module, 0)
    ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, module, 0)
    return kb_hook, ms_hook


def _set_hook_ok(value):
    global hook_ok
    hook_ok = value
    _queue_refresh(force_menu=True)
    if not value and not _stop_event.is_set():
        notify("The keyboard hook could not start. Use 'Restart keyboard hook' in the tray menu.")


def hook_thread():
    """Low-level hooks need a dedicated thread with a Windows message loop."""
    global hook_tid
    hook_tid = kernel32.GetCurrentThreadId()
    msg = wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)    # create thread message queue
    kb_hook, ms_hook = _install_hooks()
    if not kb_hook:
        log_error(f"SetWindowsHookExW keyboard failed: error {ctypes.get_last_error()}")
    if not ms_hook:
        log_error(f"SetWindowsHookExW mouse failed: error {ctypes.get_last_error()}")
    _set_hook_ok(bool(kb_hook))
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_APP_RESTART:
            if kb_hook:
                user32.UnhookWindowsHookEx(kb_hook)
            if ms_hook:
                user32.UnhookWindowsHookEx(ms_hook)
            typist.lose_track()
            swallowed.clear()
            hotkey_swallowed.clear()
            kb_hook, ms_hook = _install_hooks()
            _set_hook_ok(bool(kb_hook))
            continue
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    if kb_hook:
        user32.UnhookWindowsHookEx(kb_hook)
    if ms_hook:
        user32.UnhookWindowsHookEx(ms_hook)
    _set_hook_ok(False)


def _migrate_old_corrections():
    """Earlier versions kept my_corrections.txt next to the program; copy it to DATA_DIR."""
    old = os.path.join(program_dir(), "my_corrections.txt")
    if os.path.exists(old) and not os.path.exists(CORRECTIONS_PATH):
        try:
            shutil.copyfile(old, CORRECTIONS_PATH)
        except OSError:
            pass


def _show_already_running():
    user32.MessageBoxW(
        None,
        f"{TRAY_TITLE} is already running in the system tray (near the clock).\n"
        "Click the ^ arrow in the taskbar if the icon is hidden.",
        TRAY_TITLE,
        MB_OK | MB_ICONINFORMATION,
    )


def main():
    global tray, settings
    mutex = kernel32.CreateMutexW(None, False, "Local\\WhatsAppCapitalizeSingleton")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        if mutex:
            kernel32.CloseHandle(mutex)
        if not DEBUG:
            _show_already_running()
        return

    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        first_run = not os.path.exists(SETTINGS_PATH)
        _migrate_old_corrections()
        autocorrect.set_auto_reload(False)
        apps.set_auto_reload(False)
        autocorrect.set_folder(DATA_DIR)
        apps.set_folder(DATA_DIR)
        settings = settings_store.load(SETTINGS_PATH)
        typist.capitalize = settings["capitalize"]
        typist.fix_words = settings["fix_words"]

        threading.Thread(target=hook_thread, daemon=True).start()
        threading.Thread(target=watcher_thread, daemon=True).start()

        tray = pystray.Icon(APP_NAME, make_icon("error"), TRAY_TITLE, build_menu())

        def setup(icon):
            icon.visible = True
            refresh_tray(force_menu=True)
            warning = config_warning_text()
            if warning:
                _check_config_notices()
            elif first_run:
                notify("Running in the system tray. Press Ctrl+Alt+F11 to pause or right-click to pick apps.")

        tray.run(setup)            # blocks until Quit
    finally:
        _stop_event.set()
        if mutex:
            kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
