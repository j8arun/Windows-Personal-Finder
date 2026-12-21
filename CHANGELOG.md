# Changelog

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
