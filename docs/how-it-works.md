# How it works

This page explains what happens inside WhatsApp Capitalise from a key press to the replaced text on screen.

## Big picture

The app separates platform code from typing logic. `windows_app.py` and `macos_app.py` handle OS hooks, tray menus, and sending synthetic keys. `sentence_engine.py`, `autocorrect.py`, `apps.py`, and `settings.py` contain plain Python logic shared by both platforms.

```mermaid
flowchart LR
    Key["Key press or click"] --> Backend["windows_app.py / macos_app.py"]
    Backend --> Match["apps.match_target"]
    Match -->|No match| Pass["Pass key through unchanged"]
    Match -->|Enabled app| Engine["Typist.process (sentence_engine.py)"]
    Engine --> Fix["autocorrect.fix_for"]
    Engine -->|None| Pass
    Engine -->|Plan| Send["Send backspaces + text + optional Enter"]
    Watcher["watcher_thread (every 1.5s)"] --> Reload["reload_if_changed"]
    Reload --> Fix
    Reload --> Match
```

`__main__.py` checks `sys.platform` and imports only the backend for the current OS (`win32` or `darwin`).

## Typing a key

1. You press a key. `hook_proc` / `handle_keydown` (`windows_app.py`) or `_event_callback` (`macos_app.py`) receives it.
2. Events tagged with `MAGIC` (`0x57414341`) are passed through untouched. This stops the app from reacting to its own synthetic keys.
3. If another tool injects keys (`LLKHF_INJECTED` on Windows or `kCGEventSourceStatePrivate` on macOS), or if you click the mouse inside a target app, the backend calls `typist.lose_track()` so it forgets stale word state.
4. Hotkeys (`Ctrl+Alt+F11`/`F12` on Windows, `Cmd+Option+F11`/`F12` on macOS) are recorded in `hotkey_swallowed` so holding the key does not flicker pause/resume.
5. `foreground_info` fetches the active process name or bundle ID (plus window title only for supported browsers).
6. `matched_app` calls `apps.match_target`. If no app matches, `leave_target()` clears `typist` state and typing `swallowed` keys, and the key passes through.
7. Shortcuts (`Ctrl`/`Win` on Windows except `AltGr`; `Command`/`Control` on macOS) pass `combo=True`. On Windows, `AltGr` (`LCtrl + RAlt`) is translated with `ToUnicodeEx`. On macOS, `Option` is allowed to type accents and symbols.
8. `Typist.process` runs on `(vk, ch, combo)`. If it returns `None`, the real key goes through. If it returns a `Plan`, the backend records the key in `swallowed`, blocks the real key, and runs `send_sequence` (one `SendInput` batch on Windows) or `send_plan` (`CGEventPost` with `NSString` UTF-16 lengths on macOS).

## Capitalising sentences

`SentenceTracker` in `src/whatsapp_capitalize/sentence_engine.py` tracks four things:

- `state`: `START` (next letter should be uppercase), `AFTER_PUNCT` (saw `.`, `?`, or `!`), or `NEUTRAL` (mid-sentence).
- `hard`: `True` at the start of a message or line, `False` after sentence-ending punctuation plus space.
- `word`: characters typed since the last space.
- `seg_len` and `seg_kind`: how many characters were typed since the last auto-capital, so deleting back to empty restores `START`. Multi-character uppercase conversions like `ß` → `SS` store `len(upper)` (`2`).

A period after an abbreviation in `ABBREVIATIONS` (such as `e.g.`, `i.e.`, `mr.`, `etc.`, even inside `(` or `"`) or after another period (`...`) keeps the tracker out of `AFTER_PUNCT`.

Navigation keys (`NAV_KEYS`: arrows, Home, End, Page Up/Down, Tab, Escape, Insert, Delete, Apps/Menu) reset `state` to `NEUTRAL` and clear `word`.

## Fixing words and avoiding domains

1. `Typist.process` calls `_find_fix` when you press a boundary key (`space`, `,`, `!`, `?`, `;`, `:`, or `Enter`).
2. Period (`.`) is deliberately left out of `BOUNDARY_CHARS`. When you type `i.e.`, `dont.com`, `im.jpg`, or `whats.app`, no replacement runs at the dot.
3. If you press `space` or `Enter` right after a single trailing period (for example `dont. ` or `cant.` + `Enter`), `_split_trailing_period` extracts the stem (`dont`), checks `autocorrect.fix_for`, and keeps the period (`don't. `).
4. `autocorrect.fix_for` strips opening quotes/brackets (`"`, `'`, `(`, `[`, `{`, `¿`, `¡`, `“`, `‘`), checks `CORRECTIONS`, and preserves `ALL CAPS` or leading capitals without turning mixed-case names like `iPhone` into `IPhone`.
5. Custom keys starting with `'` (such as `'sup = what's up`) are checked if the stripped core is not found.
6. `Typist.MAX_BACKSPACES` is `128`, which is larger than `autocorrect.MAX_VALUE_LEN` (`120`) plus punctuation and space, so any valid custom replacement can be undone completely.

## Undoing a correction

1. Right after a space-triggered fix, `Typist.process` saves a `Fix` record in `t.last_fix`, including the suffix (like `.`) and the tracker's previous `state`, `hard`, `seg_len`, and `seg_kind`.
2. If your very next key is `Backspace`, `Typist.process` calls `t.undo_fix()` and returns a `Plan` that deletes the replacement, suffix, and trailing space, then retypes the original word and suffix.
3. `t.blocked_word` stores that restored word so pressing space again does not re-apply the same fix.
4. Restoring `orig_seg_len` and `orig_seg_kind` means that if you undo `I'm ` at the start of a message and then delete `Im`, the next letter is still capitalised.

## Matching apps and custom files

`src/whatsapp_capitalize/apps.py` defines `BUILTIN_APPS`:

| App | Desktop ID (Windows / macOS) | Browser tab title prefixes |
| --- | --- | --- |
| WhatsApp | `whatsapp.exe`, `whatsapp.root.exe` / `net.whatsapp.WhatsApp` | `whatsapp web`, `whatsapp` |
| Telegram | `telegram.exe` / `ru.keepcoder.Telegram`, `ph.telegra.Telegraph` | `telegram web`, `telegram` |
| Discord | `discord.exe`, `discordptb.exe`, `discordcanary.exe` / `com.hnc.Discord*` | `discord` |
| Slack | `slack.exe` / `com.tinyspeck.chatlyio` | `slack` |
| Signal | `signal.exe` / `org.whispersystems.signal-desktop` | none |
| Microsoft Teams | `ms-teams.exe`, `teams.exe` / `com.microsoft.teams2`, `com.microsoft.teams` | `microsoft teams` |
| Google Messages | none | `google messages`, `messages for web` |
| Messenger | `com.facebook.Messenger` (macOS) | `facebook messenger`, `messenger` |

`clean_app_title` strips leading unread counts (`(3) `, `(99+) `), profile tags (` - Personal`, ` - Work`), known browser names (` - Google Chrome`, ` - Microsoft Edge`, etc.), and Edge's ` and N more pages` suffix. `web_title_ok` then matches only exact titles or `prefix | ...` / `... | prefix` forms, so pages like `WhatsApp - Wikipedia - Google Chrome` do not match.

`my_apps.txt` adds extra entries, one per line:

- Windows executable name ending in `.exe` (for example `obsidian.exe`).
- macOS bundle identifier (for example `com.apple.Notes`).
- Browser tab title prefix starting with `title:` (for example `title:Notion`).

## Reloading settings and files without slowing typing

- At startup, both backends call `autocorrect.set_auto_reload(False)` and `apps.set_auto_reload(False)`.
- `watcher_thread` polls every 1.5 seconds and calls `reload_if_changed()`, which compares `(st_mtime_ns, st_size)` and reads files with `encoding="utf-8-sig"` (so Windows UTF-8 BOM files work).
- Both modules swap their dictionaries and sets under a `threading.Lock`, so the hook thread never waits on disk I/O or reads a half-loaded dict.
- If a file exceeds its size cap, fails UTF-8 decoding, hits its entry limit, or has skipped lines, `status()` records the message, the tray notifies you once, and a warning line appears at the top of the menu.
- `settings.save` writes to `settings.json.tmp` and calls `os.replace` so a crash never leaves a half-written JSON file.
