# WhatsApp Capitalise

WhatsApp Capitalise is a small local background app for Windows and macOS. It capitalises the first letter of each message and sentence as you type, and fixes common contractions such as `dont` to `don't` and `im` to `I'm`.

It is for anyone who types messages on a desktop keyboard and wants basic sentence case and contraction fixes without cloud tools. It started for WhatsApp and now works in several chat apps, custom apps you add, or every app if you turn on **All apps**.

The tray icon is green when active, grey when paused, and red when the keyboard listener needs attention. On Windows, left-click pauses or resumes and right-click opens the menu.

## What it can do

- Capitalise the start of messages, new lines, and sentences (skipping abbreviations like `e.g.` and `Mr.`).
- Fix built-in contractions (`i`, `im`, `dont`, `cant`, `youre`, and more) when you finish a word.
- Avoid breaking domains, filenames, and abbreviations such as `dont.com`, `im.jpg`, and `i.e.`.
- Undo an autocorrect with `Backspace` right after the trailing space.
- Work in WhatsApp, Telegram, Discord, Slack, Signal, Microsoft Teams, Google Messages, and Messenger (desktop apps and supported browser tabs).
- Add extra desktop apps or browser tab titles in `my_apps.txt`, or turn on **All apps** from the menu.
- Add custom word replacements in `my_corrections.txt`.
- Keep all data on your device with no network code. Only errors (never typed text or window titles) go into `error.log`.

| Action | Windows | macOS |
| --- | --- | --- |
| Pause / resume | `Ctrl + Alt + F11` | `Command + Option + F11` |
| Quit | `Ctrl + Alt + F12` | `Command + Option + F12` |

## How it works (in 5 lines)

1. A platform backend (`windows_app.py` or `macos_app.py`) listens for key presses and mouse clicks.
2. When you press a key, `apps.match_target` checks whether the front window is an enabled app.
3. If it is, `Typist.process` in `sentence_engine.py` tracks the sentence and checks `autocorrect.fix_for`.
4. When a letter should be capitalised or a word should change, the backend replaces that key and sends the fixed text.
5. A background thread reloads `my_corrections.txt` and `my_apps.txt` every 1.5 seconds so typing never waits on disk reads.

## Documentation

- [Setup and install](docs/setup.md) — download release builds, grant macOS permissions, run from source, and build installers.
- [How it works](docs/how-it-works.md) — follow a key press, an autocorrect, an undo, and custom files through the code.
- [Code map](docs/code-map.md) — find which file to open when you want to change something.
- [Troubleshooting](docs/troubleshooting.md) — fix permission issues, hidden tray icons, skipped config lines, and keyboard edge cases.
- [Releasing](docs/releasing.md) — publish signed or unsigned builds with GitHub Actions.
