# Troubleshooting

This page lists real problems you can hit with WhatsApp Capitalise and how to fix them.

## I opened the app on Windows, but nothing appeared

Windows 11 hides new system tray icons inside the `^` arrow next to the clock. Click `^` to find the green `A` icon, and drag it onto the taskbar if you want it always visible.

If you launch a second copy, a message box confirms the app is already running in the tray.

## macOS says `Accessibility permission required`

1. Click **Open Accessibility settings** in the menu bar icon (or open **System Settings → Privacy & Security → Accessibility**).
2. Enable **WhatsApp Capitalise**.
3. Click **Restart keyboard listener** in the app menu.

If you rebuilt or replaced an unsigned `.app` bundle, macOS can treat it as a different app. Remove the old entry in Accessibility settings with `-`, add the new app, and restart the listener.

## macOS browser tabs are ignored

Desktop chat apps work with Accessibility permission alone. Browser tabs (WhatsApp Web, Telegram Web, Discord, Slack, Microsoft Teams, Google Messages, Messenger, and `title:` rules) also need **Screen & System Audio Recording** permission so macOS returns the tab's window title from `kCGWindowName`.

1. Click **Open Screen Recording settings** in the menu bar icon.
2. Enable **WhatsApp Capitalise**.
3. Restart the app if macOS asks you to.

## It stopped typing fixes inside Windows

Windows can silently remove a low-level keyboard hook if the system stalls. Click **Restart keyboard hook** in the tray menu. If it keeps happening, check `error.log` in `%APPDATA%\WhatsAppCapitalize`.

## It rewrites text inside my browser address bar or Find box

Browser matching checks the tab's window title, not which input box inside the browser has focus. While a matching chat tab is open, typing in the address bar (`Ctrl+L` / `Cmd+L`) or Find bar (`Ctrl+F` / `Cmd+F`) is treated as typing in that tab. Press `Ctrl+Alt+F11` (Windows) or `Cmd+Option+F11` (macOS) to pause temporarily if needed.

## A custom line in `my_corrections.txt` or `my_apps.txt` does not work

Check the top of the app menu for a warning line, or wait 2 seconds after saving. The loader checks these limits:

- `my_corrections.txt`: max 64 KB, max 500 custom lines, UTF-8 text (BOM allowed). Keys must be 1-40 letters, digits, or apostrophes and include at least one letter (no spaces or underscores). Values must be 1-120 printable characters (no tabs, newlines, or invisible control characters).
- `my_apps.txt`: max 16 KB, max 100 entries, UTF-8 text (BOM allowed). Each line must be a Windows `.exe` name, a macOS bundle ID (like `com.apple.Notes`), or `title:<Tab name>`.

Also note: if you override `i = i` in `my_corrections.txt`, `i` stays lowercase mid-sentence, but sentence capitalisation still capitalises the first letter of a new sentence when **Capital at start of sentences** is turned on.

## Typing `Backspace` after a fix undid the whole word

Pressing `Backspace` right after a space-triggered fix undoes that correction so you can reject unwanted replacements. If you wanted to change the trailing space to a comma or exclamation mark, type the punctuation directly (for example `dont,`) instead of typing a space and backspacing.

## International keyboards (AltGr, Option, dead keys)

- On Windows, `AltGr` (`LCtrl + RAlt`) passes characters such as `@`, `€`, and `ł` without resetting sentence state.
- On Windows, dead keys (for example `'` + `e` = `é` on US-International) let the next character pass through untouched so the accent is not turned into a capital letter.
- On macOS, `Option` (`⌥`) is not treated as a shortcut modifier, so accents and Option symbols keep working.

## Checking which app name or title to put in `my_apps.txt`

Run the app from source with `--debug` (see [Setup and install](setup.md#run-from-source)). Focus the target app or browser tab and copy the printed `process`, `bundle`, or `title` value into `my_apps.txt`.

## Where to find error logs

The app only logs errors — never typed text or window titles — to:

- Windows: `%APPDATA%\WhatsAppCapitalize\error.log`
- macOS: `~/Library/Application Support/WhatsAppCapitalize/error.log`

When the log grows past 32 KB, it rotates to `error.log.old`.
