# File finder 0.1

One pop-up window that searches your files, your own notes and your clipboard history together.
Files are indexed in the background, so search results appear in milliseconds.

## New in 0.1.9

- **Typed words get the stars for you:** `drilling .xls` now finds exactly the same files as `*drilling* .xls`. Each word you type is matched anywhere in the file name, as if you had typed `*word*`, and a file must match every word.
- **Searching inside files:** put the word in quotes, `"drilling"`, to also search folder names and the text inside files, as plain words did before. Phrases such as `"tag mapping"` work as before.
- **Your own stars** (`WIP*.pptx`, `?OP*`) work exactly as before.
- **Switch:** Settings, Search and dates, **Words**. Untick it to go back to the old way, where every word also searches folders and file text.

Nothing else changed.

## New in 0.1.8

- **Home and End work in the search box:** Home jumps to the start of what you typed and End to the end, and Shift + Home or Shift + End selects to there, like any text field. To jump to the first or last result, use **Ctrl + Home** and **Ctrl + End** (before, plain Home and End did that).
- **Window size:** the width and height in Settings, Appearance are the finder's size. In 0.1.6 the bottom bar forced the window to about 1330 px wide whatever you set; 0.1.7 already fixed that, and 0.1.8 adds a test for it. The narrowest the finder goes is about 650 px with 11 pt text (the search row and filters need the room), so a smaller width opens at that size. Settings now says so under Window size.

Nothing else changed.

## New in 0.1.7

- **A quieter look**, light and dark. The blue is gone: plain grey surfaces, a black Send button (off-white in dark), and colour only where it tells you something.
- **Matches** get an amber highlighter band, in names and in folder paths.
- **File icons** are small page sheets. Only the folded corner (and one line) carries the file type's colour: PowerPoint orange, Excel green, CSV teal, Word blue, PDF red, text grey. Folders and notes use thin line icons.
- **Shortcuts show as small keys** (Ctrl S, Ctrl D, Enter) on the buttons and in the right-click and Folders menus.
- **Drive tags:** F:, Z: and Y: are small tags in the column heads. A green dot means the drive updates live; the bottom line shows the same, for example "live [F:] USN".
- **Layout:** the filters sit in three groups (time, file type, source), the Notes column is narrower, and the week badge (W51) is a quiet tag. Dates read "5 Dec", paths end in `\`.
- **Narrow windows:** when the bottom bar is short of space, the keys on its buttons and the clipboard note step aside, so the window never grows past the size you set.
- **Font:** IBM Plex Sans and IBM Plex Mono come in the new `fonts\` folder and load for File finder only; nothing is installed in Windows. Your config.json moves from Calibri to IBM Plex Sans once; you can pick Calibri (or any font) again in Settings, Appearance.
- Settings has the same look. Nothing else changed: same keys, columns, settings and index.
- **Credits:** design pass made with unslop by @heydamir (CC BY 4.0). Line icons from Lucide (ISC licence, `LICENSE-lucide.txt`). IBM Plex fonts by IBM, SIL Open Font License 1.1 (`fonts\OFL.txt`).

## New in 0.1.6

- **USN journal for live updates (optional):** in Settings, Folders, "Live updates with" can be **Watchdog** (built in, the default) or **USN journal (File finder service)**. The journal is the change log NTFS keeps for every drive. Reading it, File finder also catches changes made while it was closed, and you can see "live: F: (USN)" on the bottom line.
- **The service:** reading the journal needs administrator rights, so, like Everything, File finder installs a small Windows service for it. Press **Install service…** (or pick USN journal and Save); Windows asks for administrator permission once. The service program is copied to `C:\Program Files\FileFinder Service` and starts with Windows. **Remove service…** takes it away again and switches back to watchdog. Its log is `C:\ProgramData\FileFinder\usn-service.log`.
- **Safe fallback:** if the service is missing or stops, File finder uses watchdog by itself and tells you in a tray message, then goes back to the journal when the service answers again.
- The service needs the built exe (`build_exe.bat` then `install_to_c.bat`): `run_from_source.bat` alone has no service program to install.
- **Work PC note:** even with administrator rights, installing a Windows service on a company PC may fall under your IT team's rules. Check with them first if you are not sure. Watchdog needs no service and no administrator rights.

## New in 0.1.5

- **Live updates on local drives:** new, saved, renamed and deleted files and folders on F: (and any other local folder) show in search within a few seconds. No more waiting for the 19:15 scan. Network drives (Z:, Y:) are not watched and keep their weekly scan. The scheduled scans stay as a backup. The bottom line says which drives are live, for example "live: F:".
- Switch it in Settings, Folders: "Watch local folders for changes" turns it all on or off, and the Watch column does it per folder. Network folders cannot be watched.
- **Win + 1 opens the finder.** It takes Win + 1 over from Windows, so the first app pinned on your taskbar no longer opens with it (Win + 2 to 9 still work). The backup shortcut is gone. Change it in Settings, Shortcuts.
- Needs one new package, watchdog. Run `setup_packages.bat` once (or `build_exe.bat`, which includes it). Without it, File finder still runs and says live updates are off.
- The zip has no config.json any more, so unzipping it over your folder keeps your settings, index and notes.

## New in 0.1.4

- **Week number:** a small W51-style badge at the right of the bottom bar, next to the indexed time. Hover it for the dates of the week. It follows "Week starts on" (Monday gives ISO weeks). Switch it off in Settings, Appearance.
- **Picked folders:** the **▴ Folders** button at the left of the bottom bar (or Ctrl + G) lists folders you pick yourself. A click opens the folder in Explorer, or in your default file manager. Add one by right-clicking a result, by pressing Ctrl + D on a result (a file adds its folder), or in Settings, on the new Picked folders tab, where you can also name, reorder and remove them. Z:, Y: and `\\server\share` paths work. If a drive is not connected, the finder says so.
- **Folders in search results:** typing a word or a pattern now also shows folders whose own name matches, as their own rows with a folder icon, above the files in each column (3 at most until you expand the column). Enter opens the folder in Explorer, Ctrl + Enter shows it in its parent folder. Folders are added on the next scan of each drive; tray, Scan now, does it straight away. Switch it off, or change the number of folder rows, in Settings, Search and dates.
- Right-click on any result opens a small menu with its actions.

## New in 0.1.3

- Apple-style look: softer grey surfaces, a 16 px rounded window, a blue Send button and matching gear button, pill-shaped filter buttons, rounded selection, tinted file-type badges, round column dots and column titles in normal case.
- The Settings window gets centred pill tabs, rounded fields and table, and a blue Save and restart button.
- Light and dark both follow the Theme setting (auto, light, dark). Your font, sizes, columns and config.json are unchanged.

## First test (about 10 minutes)

1. Install Python 3.10 or newer if it is not there already (`python --version`).
2. Unzip this folder anywhere, for example `C:\FileFinder`.
3. Open Settings (the ⚙ button, Ctrl+, or the tray menu). On the Folders tab, check that your real drives are listed (F:, Z:, Y:). Press Save and restart.
4. Double-click `setup_packages.bat` (installs the packages once, needs the proxy to allow pip).
5. Double-click `run_from_source.bat`. A tray icon with an F appears near the clock.
6. Wait for the first scan. The window's bottom line shows progress. F: is quick, Z: and Y: take longer.
7. Press **Win + 1** (or click the tray icon) and start typing.

Win + 1 is taken over from Windows, which normally uses it for the first app pinned on the taskbar.
Change the shortcut in Settings, on the Shortcuts tab. If a shortcut cannot be taken at all, a tray message says so.

## Turning it into an exe

1. `build_exe.bat` (takes a few minutes, creates `dist\FileFinder\`).
2. `install_to_c.bat` copies it to `C:\FileFinder`, adds a Startup shortcut and starts it.
   Running it again later updates the program and keeps your `config.json`, index and notes.

The program restarts itself if it stops unexpectedly. Quit from the tray menu stops it for good.

## Settings

Open with the gear button, Ctrl+, or the tray menu. Folders and schedules, which columns show (Local, Network, Notes), theme, font (default IBM Plex Sans, bundled), text size, window size, file types, excluded paths, clipboard rules and shortcuts are all there. Saving restarts the app to apply them.

## Keys

| Key | Does |
|---|---|
| Win + 1 | open or hide the finder |
| type anywhere | search (the box always has focus) |
| Up, Down, PgUp, PgDn | move through results |
| Ctrl + Home, Ctrl + End | first or last result |
| Home, End | start or end of the search text (with Shift: select to there) |
| Tab, Shift + Tab | next or previous column (when a column is expanded, it opens that column) |
| Ctrl + 1, 2, 3 | go to Local, Network, Notes |
| Enter | open the file, open a folder in Explorer, or copy the note |
| Ctrl + Enter | open the folder |
| Ctrl + E | show the file in Explorer |
| Ctrl + C | copy the path (copy the note when a note is selected) |
| Ctrl + H | show versions and similar files |
| Ctrl + D | pick (or unpick) the selected folder, or the folder of the selected file |
| Ctrl + G | open the list of picked folders |
| Right-click | actions for that result, including picking its folder |
| Ctrl + S | save what you typed as a note (the Send button) |
| Ctrl + P | keep a clipboard item forever |
| Ctrl + R | show or hide a secret |
| Del | delete a note (twice) or a clipboard item. Ctrl + Shift + Del erases the last clipboard item |
| Ctrl + Right, or Enter on "+ more" | expand a column |
| Esc | closes the save panel, then collapses a column, then clears the search, then hides |
| Alt + 1 to 9 | All, Recent, Date menu, PPT, Excel, Word, PDF, Notes, Clipboard |

## What you can type

- `wip` finds the word anywhere in file names, as if you typed `*wip*`. `drilling .xls` finds the same files as `*drilling* .xls`.
- `"wip"` (in quotes) finds the word in file names, folders and the text inside files.
- `WIP*.pptx`: `*` is any characters, `?` is one character, matched on the whole file name.
- `"tag mapping"`: an exact phrase, in names, folders and file text.
- Settings, Search and dates, **Words** off: plain words search names, folders and file text, as before 0.1.9.
- `ext:xlsx`: only that file type.
- Dates: `d:today d:yesterday d:week d:lastweek d:30d`, `wk:50`, `wk:50/2025`, `m:nov`, `m:11/2025`, `q3`, `h1`, `2026`.
  Combine freely: `WIP*.pptx q3 2026`. The Date menu just types these for you.

## Notes, secrets and clipboard

- Type text, press **Send** (Ctrl + S). Add a title and tags if you want. Long text is fine.
- Tick **Secret** for passwords. The content is encrypted with your Windows login (DPAPI). Only the
  title and tags can be searched. Enter copies it and the clipboard clears after 20 seconds.
  A secret cannot be opened on another PC or Windows account, so use tray > Export notes before moving.
- Everything you copy is kept for 30 days (Ctrl + P keeps one for good). Skipped: anything a password
  manager or Windows marks as private, apps in `skip_apps`, very short or very long text.
  Tray menu: pause for an hour, clear history.
- Notes live in `notes.db`. This is the one file to back up. `index.db` can always be rebuilt.

## What "version" means here

Each time a file's size or modified time changes, a new version is recorded (local drives also compare content,
so just opening and saving the same content does not count). On a watched drive, saves within an hour of each other count as one version. `v6` on a row means the sixth recorded version.
Files in the same folder with names like `_v2`, `_final`, `(1)`, `20261215` are grouped, with the newest shown
and "+2 older" beside it. Ctrl + H lists the history and similar files anywhere on your drives.
Network drives are not hashed (30 TB would take days), so only size and date are compared there.

## Files in this folder

- `config.json`: written by the Settings window, so you rarely need to open it. Holds folders, schedules, file types, excluded paths, hotkey, clipboard rules, week and year rules.
- `index.db`, `notes.db`: created on first run. `logs\finder.log`: look here when something is wrong.
- `fonts\`: IBM Plex Sans and Mono (0.1.7), loaded by File finder only, with their licence (`OFL.txt`).
- `filefinder\`: the program. `tests\`: automatic tests (`python -m pytest tests`).
- `service_main.py`: the File finder service's own small program (0.1.6), built into `dist\FileFinder\service` by `build_exe.bat`.

## Not done yet, on purpose

- Outlook and Teams (the Notes column has room for them).
- Clicking a folder name in a path (use Open folder, Ctrl + Enter).
- Text inside old `.doc`, `.xls`, `.ppt` files (names are still searchable).
- A settings window (tray > Open settings file; tray > Restart applies the change).
- Windows' own "recent files" list. Recent means files you opened here or changed lately.

## If something is wrong

- No window on Win + 1: read the tray message, or try the tray icon, then check `logs\finder.log`.
  Win + 1 does not reach File finder while a program running as administrator is in front.
- The service does not install, or Settings says it is not running: look in `C:\ProgramData\FileFinder\usn-service.log`,
  and in Windows' Services app for "File finder change journal". File finder keeps working on watchdog meanwhile.
- After updating File finder, Settings may say the service is an older version: press **Update service…**.
- A new file on F: does not show: check the bottom line says "live: F:" or "live: F: (USN)". If it does not, check Settings, Folders,
  and look for "watching" in `logs\finder.log`. Tray, Scan now, always works.
- "pip" blocked: tell me, I can prepare an offline package folder.
- A network drive is empty: check that Z: is connected in Explorer first. A scan of an unreachable drive is
  skipped and never deletes what was indexed before.
- Antivirus complains about the exe: ask IT to allow `C:\FileFinder`, or keep using `run_from_source.bat`.
