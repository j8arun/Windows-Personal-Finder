"""Tray application: window, scheduler thread, hotkey, single instance, restart supervisor."""
import datetime as dt
import logging
import os
import queue
import subprocess
import sys
import threading
import time

from . import __version__, config, db, indexer, schedule, search, watcher as live, winutil
from .config import APP_DIR

log = logging.getLogger("app")
RESTART_CODE = 42


# ---------------------------------------------------------------- supervisor

def supervise() -> int:
    """First process: only watches. Starts the real app and starts it again if it dies."""
    config.setup_logging(APP_DIR)
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--worker"]
    else:
        cmd = [sys.executable, "-m", "filefinder", "--worker"]
    flags = 0x08000000 if sys.platform == "win32" else 0  # no console window
    crashes = []
    while True:
        try:
            proc = subprocess.Popen(cmd, cwd=str(APP_DIR), creationflags=flags)
            code = proc.wait()
        except OSError:
            log.exception("could not start the app")
            code = 1
        if code == 0:
            return 0
        if code == RESTART_CODE:
            continue
        now = time.time()
        crashes = [t for t in crashes if now - t < 120] + [now]
        log.error("app stopped unexpectedly (exit code %s), crash %d in the last 2 minutes", code, len(crashes))
        if len(crashes) >= 5:
            winutil.message_box("File finder", "File finder stopped 5 times in 2 minutes and will not restart again.\n\nDetails are in the logs folder next to the program.")
            return 1
        time.sleep(5)


# ---------------------------------------------------------------- worker

def run_worker() -> int:
    from PySide6.QtCore import QObject, QThread, QTimer, Signal
    from PySide6.QtGui import QAction
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from .notes import NotesStore
    from .ui import ClipboardWatcher, FinderWindow, make_icon
    from . import look

    config.setup_logging(APP_DIR)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("File finder")
    look.load_fonts()  # 0.1.7: the bundled IBM Plex fonts, for this app only (nothing installed in Windows)

    config_error = None
    try:
        cfg = config.load_config()
    except config.ConfigError as e:
        config_error = str(e)
        cfg = config.default_config()
    log.info("File finder %s starting, folder %s", __version__, APP_DIR)

    # one copy only
    server_name = "FileFinder-" + os.environ.get("USERNAME", os.environ.get("USER", "user"))
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(300):
        sock.write(b"show"); sock.flush(); sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.listen(server_name)

    conn = db.connect(cfg["index_db"])
    db.init_index(conn)
    notes = NotesStore(cfg["notes_db"], cfg)
    notes.purge_expired()

    watcher = ClipboardWatcher(notes, cfg)
    window = FinderWindow(cfg, conn, notes, watcher)
    icon = make_icon()

    # ---- scanning thread
    class ScanWorker(QObject):
        status = Signal(str)
        finished = Signal()

        def __init__(self):
            super().__init__()
            self.stop_evt, self.wake, self.q = threading.Event(), threading.Event(), queue.Queue()
            self.tried = {}
            self.busy = set()  # roots being scanned right now; the change watcher waits for them
            self.thread = threading.Thread(target=self.loop, daemon=True, name="scanner")

        def request(self, path=None):
            self.q.put(path or "*"); self.wake.set()

        def loop(self):
            winutil.lower_thread_priority()
            c = db.connect(cfg["index_db"])
            while not self.stop_evt.is_set():
                jobs = []
                try:
                    forced = set()
                    while not self.q.empty():
                        forced.add(self.q.get_nowait())
                    for rc in cfg["folders"]:
                        if not rc.get("enabled", True):
                            continue
                        if "*" in forced or rc["path"] in forced:
                            jobs.append(rc); continue
                        last = db.get_meta(c, "last_scan:" + rc["path"])
                        due = schedule.is_due(rc.get("schedule", "manual"), float(last) if last else None, dt.datetime.now(), cfg["run_missed_scans"])
                        if due and time.time() - self.tried.get(rc["path"], 0) > 600:
                            jobs.append(rc)
                    for rc in jobs:
                        if self.stop_evt.is_set():
                            break
                        self.tried[rc["path"]] = time.time()
                        self.status.emit(f"Scanning {rc['path']} …")
                        self.busy.add(rc["path"])
                        try:
                            st = indexer.scan_root(c, rc, cfg,
                                                   progress=lambda root, n: self.status.emit(f"Scanning {root}  {n:,} files"),
                                                   cancel=self.stop_evt.is_set)
                        finally:
                            self.busy.discard(rc["path"])
                        if st.get("skipped"):
                            self.status.emit(f"{rc['path']} is not reachable, will retry later")
                        else:
                            self.finished.emit()
                    if jobs:
                        self.finished.emit()
                except Exception:
                    log.exception("scan loop error")
                self.wake.wait(30); self.wake.clear()

        def start(self):
            self.thread.start()

        def stop(self):
            self.stop_evt.set(); self.wake.set()

    scanner = ScanWorker()

    # ---- live updates for local drives (0.1.5)
    class LiveBridge(QObject):
        changed = Signal()
        mode = Signal(str)
    live_bridge = LiveBridge()
    watch = live.LiveWatcher(cfg, busy=lambda: set(scanner.busy), on_changed=live_bridge.changed.emit,
                             request_scan=scanner.request, on_mode=live_bridge.mode.emit)

    def refresh_status():
        try:
            n = conn.execute("SELECT COUNT(*) FROM files WHERE deleted=0 AND kind='file'").fetchone()[0]
            nd = conn.execute("SELECT COUNT(*) FROM files WHERE deleted=0 AND kind='folder'").fetchone()[0]
            lasts = [float(db.get_meta(conn, "last_scan:" + f["path"], 0) or 0) for f in cfg["folders"] if f.get("enabled", True)]
            last = max(lasts) if lasts else 0
            when = dt.datetime.fromtimestamp(last).strftime("%d %b %H:%M") if last else "never"
            what = f"{n:,} files" + (f", {nd:,} folders" if nd else "")
            window.set_live(watch.labels())  # 0.1.7: live drives show as tags with a green dot
            window.set_index_status(f"{what} · scanned {when}")
        except Exception:
            log.exception("status refresh failed")

    scanner.status.connect(window.set_index_status)
    scanner.finished.connect(refresh_status)
    scanner.finished.connect(lambda: window.isVisible() and window.run_search())
    live_bridge.changed.connect(refresh_status)
    live_bridge.changed.connect(lambda: window.isVisible() and window.run_search())
    scanner.start()
    live_off = watch.start()
    refresh_status()

    # ---- tray
    tray = QSystemTrayIcon(icon)
    tray.setToolTip("File finder")
    menu = QMenu()
    menu.addAction("Open finder", window.show_finder)
    scan_menu = menu.addMenu("Scan now")
    scan_menu.addAction("All folders", lambda: scanner.request())
    for f in cfg["folders"]:
        scan_menu.addAction(f["path"], lambda p=f["path"]: scanner.request(p))
    menu.addSeparator()
    pause_act = QAction("Pause clipboard capture for 1 hour", menu, checkable=True)

    def toggle_pause(on):
        watcher.pause(60) if on else watcher.resume()
        window._update_status()
    pause_act.toggled.connect(toggle_pause)
    menu.addAction(pause_act)

    def clear_clips():
        n = notes.clear_clips(); tray.showMessage("File finder", f"Cleared {n} clipboard items", QSystemTrayIcon.Information, 2500)
        window.run_search() if window.isVisible() else None
    menu.addAction("Clear clipboard history", clear_clips)

    def export_notes():
        box = QMessageBox(QMessageBox.Warning, "Export notes", "The file will contain your secret notes as readable text.\nKeep it somewhere safe and delete it after use.", QMessageBox.Ok | QMessageBox.Cancel)
        if box.exec() == QMessageBox.Ok:
            path = str(APP_DIR / f"notes_export_{dt.date.today():%Y%m%d}.json")
            try:
                n = notes.export_json(path)
                tray.showMessage("File finder", f"Exported {n} notes to {path}", QSystemTrayIcon.Information, 4000)
            except OSError as e:
                tray.showMessage("File finder", str(e), QSystemTrayIcon.Warning, 5000)
    menu.addAction("Export notes…", export_notes)
    menu.addSeparator()
    def open_settings_dialog():
        from . import settings_ui
        tab = window.settings_tab
        window.settings_tab = None
        window.hide()
        settings_ui.open_settings(cfg, lambda: (scanner.stop(), app.exit(RESTART_CODE)), tab=tab)
    window.settings_requested.connect(open_settings_dialog)
    menu.addAction("Settings…", open_settings_dialog)
    menu.addAction("Open settings file (advanced)", lambda: winutil.open_path(str(config.CONFIG_PATH)))
    menu.addAction("Open logs folder", lambda: winutil.open_path(str(APP_DIR / "logs")))
    menu.addAction("Restart (applies settings)", lambda: (scanner.stop(), app.exit(RESTART_CODE)))
    menu.addAction("Quit", lambda: (scanner.stop(), app.exit(0)))
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: window.toggle() if reason == QSystemTrayIcon.Trigger else None)
    tray.show()

    if live_off and live_off != "off":
        log.warning("live updates are off: %s", live_off)
        tray.showMessage("File finder", f"Live updates are off because {live_off}. New files show after the next scan.", QSystemTrayIcon.Warning, 9000)
    elif watch.fallback:
        log.warning("change journal not used: %s", watch.fallback)
        tray.showMessage("File finder", f"Live updates use watchdog for now, because {watch.fallback}. "
                         "Settings, Folders shows the service.", QSystemTrayIcon.Information, 9000)

    def journal_mode(why):
        refresh_status()
        if why:
            tray.showMessage("File finder", f"Live updates switched to watchdog, because {why}.", QSystemTrayIcon.Information, 7000)
    live_bridge.mode.connect(journal_mode)

    if config_error:
        tray.showMessage("File finder", config_error + "\nUsing default settings until fixed.", QSystemTrayIcon.Warning, 8000)

    # ---- hotkey
    class HotkeyThread(QThread):
        """Owns the shortcut. Shortcuts with Win (like the default win+1) and any shortcut another
        program already holds are taken with a keyboard hook, which swallows the keys so Windows
        and the other program do not act on them."""
        triggered = Signal()
        failed = Signal(str)
        taken = Signal(str)

        def __init__(self, spec):
            super().__init__()
            self.spec, self.tid = spec, None

        def run(self):
            if not winutil.IS_WIN:
                return
            import ctypes
            from ctypes import wintypes
            u, k = winutil.user32, winutil.kernel32
            try:
                mods, vk = winutil.parse_hotkey(self.spec)
                use_hook = winutil.needs_hook(self.spec)
            except ValueError as e:
                self.failed.emit(str(e)); return
            self.tid = k.GetCurrentThreadId()
            hook = None
            registered = False
            if not use_hook:
                registered = bool(u.RegisterHotKey(None, 1, mods | 0x4000, vk))
            if not registered:
                hook = winutil.KeyboardHook(self.spec, self.triggered.emit)
                if not hook.install():
                    log.error("keyboard hook for %s failed, error %s", self.spec, ctypes.get_last_error())
                    self.failed.emit(self.spec); return
                self.taken.emit(self.spec)
                u.SetTimer(None, 0, 5 * 60 * 1000, None)  # WM_TIMER every 5 minutes: put the hook back
            log.info("shortcut %s ready (%s)", self.spec, "keyboard hook" if hook else "RegisterHotKey")
            msg = wintypes.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.triggered.emit()
                elif msg.message == 0x0113 and hook is not None:  # WM_TIMER
                    if not hook.reinstall():
                        log.error("could not put the keyboard hook back")
            if hook is not None:
                hook.uninstall()
            if registered:
                u.UnregisterHotKey(None, 1)

        def stop(self):
            if winutil.IS_WIN and self.tid:
                winutil.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)
            self.wait(1000)

    hk = {"thread": None}

    def start_hotkey(spec):
        t = HotkeyThread(spec)
        t.triggered.connect(window.toggle)
        t.failed.connect(lambda what: tray.showMessage(
            "File finder", f"Could not take the shortcut {what}. Open the finder from the tray icon, "
            "or choose another shortcut in Settings, on the Shortcuts tab.", QSystemTrayIcon.Warning, 12000))
        t.start()
        hk["thread"] = t

    start_hotkey(cfg["hotkey"])

    # ---- optional mouse trigger (Ctrl + middle click), needs pynput
    if cfg.get("mouse_trigger") == "ctrl+middle":
        try:
            from pynput import mouse

            class MouseBridge(QObject):
                hit = Signal()
            bridge = MouseBridge(); bridge.hit.connect(window.toggle)

            def on_click(x, y, button, pressed):
                if pressed and button == mouse.Button.middle and winutil.ctrl_is_down():
                    bridge.hit.emit()
            listener = mouse.Listener(on_click=on_click); listener.daemon = True; listener.start()
        except Exception:
            log.exception("mouse trigger unavailable; install pynput")

    # ---- single instance: another launch asks us to show the window
    def new_connection():
        s = server.nextPendingConnection()
        s.waitForReadyRead(200)
        window.show_finder()
    server.newConnection.connect(new_connection)

    # ---- housekeeping
    hourly = QTimer(); hourly.timeout.connect(notes.purge_expired); hourly.start(3600 * 1000)

    code = app.exec()
    scanner.stop()
    watch.stop()
    if hk["thread"]:
        hk["thread"].stop()
    log.info("exit code %s", code)
    return code
