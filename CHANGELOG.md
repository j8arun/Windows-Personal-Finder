# Changelog

## 0.1.9
- A plain typed word is matched as `*word*` on the file name, so `drilling .xls` gives the same result as `*drilling* .xls`. New setting `auto_wildcard` (Settings, Search and dates, Words), on by default.
- A word or phrase in quotes still searches the file name, the folder and the text inside files. With Words off, every word does, as in 0.1.8.
- Quoted text is never read as a date filter (`"q3"` searches for q3).
- Folder results rank the same way for plain words (exact name first).
- Tests: plain words against their starred form, quotes for file text, and the old behaviour with the setting off.

## 0.1.8
- Home and End now move the cursor in the search box (start and end of the typed text); Shift + Home and Shift + End select, as in any text field. Before, the finder took them to jump to the first and last result, so the cursor never moved.
- Jumping to the first and last result moved to Ctrl + Home and Ctrl + End.
- Window size: checked that the width and height set in Settings hold (700, 900 and 1300 px wide). The 0.1.6 bug where the bottom bar forced about 1330 px was already fixed in 0.1.7; tests now guard it. Settings, Appearance explains the narrowest width (about 650 px with 11 pt text).
- README Keys table updated; tests for the new keys and the window size.

## 0.1.7
- New look (restyle only, no feature changes), in light and dark: quiet grey surfaces, black (light) or off-white (dark) Send and Save buttons, amber edge and ring on the search box.
- Matched text gets an amber highlighter band in names, folder paths and note previews, instead of blue text.
- File sheets in place of coloured PPT/XLS/DOC/PDF tiles: only the folded corner carries the file type's colour. Folders, notes, secrets and clipboard items use Lucide line icons. The gear, Folders and Date glyphs are line icons too.
- Shortcuts drawn as keycaps on Send, Save, Cancel, Back, the bottom bar buttons and in all menus (right-click, Folders, Date, Versions). Menus are rounded with a grey hover.
- Column heads show each folder as a drive tag (F:, Z:, Y:), with a green dot when the drive is watched live. The status line shows "live" with the same tags and USN for drives on the journal, then "Clipboard on" and the week as a quiet tag.
- Filters in three groups (All, Recent, Date | PPT, Excel, Word, PDF | Notes, Clipboard). Notes column narrower (3 : 3 : 2).
- Dates without a leading zero ("5 Dec"); paths end with a backslash for Windows paths.
- The bottom bar fits the window: the keycaps on its buttons and the clipboard note step aside when space is short, the status text ends in … if needed, and long folder tags shrink. The window keeps the size set in Settings.
- Settings restyled to match: filter-style tabs, grey fields with an amber edge when typing, black Save and restart, quiet check boxes and drop-down arrows.
- Font: IBM Plex Sans and IBM Plex Mono bundled in fonts\ (latin, OFL licence) and loaded for this app only. config_version 3 moves the old Calibri default to IBM Plex Sans once; a font picked later is kept.
- New tray icon (dark sheet with an amber band).
- build_exe.bat packs the fonts folder and Qt SVG into the exe.
- Design pass made with unslop by @heydamir (CC BY 4.0). Icons from Lucide (ISC).

## 0.1.6
- Live updates can now come from the NTFS change journal (USN journal), like Everything does. Settings, Folders, "Live updates with": Watchdog (built in, the default) or USN journal (File finder service).
- The journal is read by a small Windows service, FileFinderService.exe. Settings installs, updates or removes it; Windows asks for administrator permission each time. It is copied to C:\Program Files\FileFinder Service, runs as SYSTEM, starts with Windows and restarts itself after a crash. It only answers File finder on this PC, and only the Windows user who installed it.
- With the journal, changes made while File finder was closed are picked up at the next start: File finder saves, per drive, how far it has read (in index.db). If the journal was reset or ran past that point, that drive gets a full scan to catch up.
- If the service is not installed, stopped or stops answering, File finder uses watchdog by itself and says so in a tray message. It tries the service again every 30 seconds and goes back to the journal when it answers. Drives that are not local NTFS drives stay on watchdog. Network drives (Z:, Y:) keep their schedules, as before.
- The bottom line shows "live: F: (USN)" for drives on the journal.
- Your folders, exclusions, file types, read text and hidden or system folder rules apply to journal changes exactly as to watchdog's.
- If a drive has no change journal switched on, the service switches it on (32 MB, the Windows default), as Everything does.
- New package: pywin32 (in requirements.txt and the exe build). build_exe.bat now also builds the service program into dist\FileFinder\service.
- Not in this version: a first index read straight from the Master File Table. The service reads it only to learn the folder names; files still need the normal scan, because File finder also stores sizes, dates and text.

## 0.1.5
- Live updates for local drives: File finder watches local folders (like F:) and new, saved, renamed and deleted files and folders show in search within a few seconds. Network drives (Z:, Y:) are never watched and keep their schedules. The scheduled scan still runs as a backup.
- Settings, Folders: a "Watch local folders for changes" switch and a Watch column per folder (on for local folders, always off for network ones).
- Saves to the same file within an hour count as one version, so watching does not inflate version numbers.
- The bottom line shows which drives are live, for example "live: F:".
- While a full scan of a drive runs, that drive's changes wait for the scan. A watched drive that goes away is watched again when it comes back, with a scan to catch up.
- The shortcut is now Win + 1, and it takes Win + 1 over from Windows (which normally opens the first app pinned on the taskbar). The backup shortcut is gone. Any shortcut, Win + 1 or another, is taken over the same way if another program already holds it.
- Your config.json moves to Win + 1 once, on the first start of 0.1.5. A shortcut you pick in Settings after that is kept.
- New package: watchdog (in requirements.txt and the exe build).
- The zip no longer carries a config.json, so unzipping over your folder keeps your settings. A missing config.json is created with the defaults.

## 0.1.4
- Week number badge (like W51) in the bottom bar, next to the indexed time, with the week's dates on hover. Setting: Appearance, Week number.
- Picked folders: a ▴ Folders button in the bottom bar (Ctrl+G) lists folders you choose. Add them by right-click, Ctrl+D, or the new Picked folders tab in Settings (name, reorder, remove). Network drives and `\\server\share` paths work.
- Folders in search results: folders whose name matches show as their own rows with a folder icon, above the files (3 rows until a column is expanded). Enter opens Explorer, Ctrl+Enter shows the folder in its parent. Settings: Search and dates, Folders.
- Right-click menu on results.
- Index: folders are stored next to files (new "kind" column, added to an existing index.db automatically). Folders appear after the next scan of each drive. The status line counts files and folders.
- Results no longer show a sideways scrollbar.

## 0.1.3
- Apple-style look: softer surfaces, 16 px rounded window, blue Send and gear buttons, pill filter buttons, rounded selection, tinted file-type badges, round column dots, column titles in normal case.
- Settings window: centred pill tabs, rounded fields and table, blue Save and restart.
- Light and dark both follow the Theme setting. Font, sizes, columns and config.json unchanged.

## 0.1.2
- Settings window (gear button, Ctrl+, or tray menu): folders and schedules, columns, theme, font, sizes, file types, exclusions, clipboard rules and shortcuts.
- Each column (Local, Network, Notes) can be switched off.
- Font setting, default Calibri, plus text size.

## 0.1.1
- Window restyled: rounded card, soft drop shadow, tinted surfaces, pill search box.
- New theme setting: auto, light, dark.

## 0.1.0
- First version: indexer, search, notes and clipboard history, pop-up window, tray, hotkey.
