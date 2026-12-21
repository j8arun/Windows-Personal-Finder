"""Live updates for local drives (0.1.5).

Windows tells the program when something changes on a local drive (ReadDirectoryChangesW,
through the watchdog package), so new, saved, renamed and deleted files and folders show
in search within a few seconds instead of waiting for the nightly scan.

- Only folders with source "local" are watched, and only when their "watch" switch and the
  global "watch_changes" switch are on. Network drives keep their schedules.
- Events are collected and handled once a path has been quiet for watch_delay_seconds,
  so a file being copied or saved in many small writes is read once.
- While a full scan of a drive runs, that drive's changes wait until the scan is done.
- Every 30 seconds the watcher checks its drives. A drive that went away is dropped and
  watched again when it comes back, with a full scan to catch up on what was missed.
- The scheduled scans stay as they are, as a backup.
"""
import logging
import os
import threading
import time

from . import config, db, indexer, winutil

log = logging.getLogger("watcher")

try:  # optional: without it the app runs as before, on scans only
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    HAVE_WATCHDOG = True
except Exception:  # pragma: no cover - depends on the PC
    FileSystemEventHandler = object
    Observer = None
    HAVE_WATCHDOG = False


class ChangeQueue:
    """Paths waiting to be indexed, each with the time of its last event.
    A path is ready once nothing has happened to it for `delay` seconds."""

    def __init__(self, delay: float = 2.0):
        self.delay = float(delay)
        self.lock = threading.Lock()
        self.items = {}  # root -> {path: [last_event_time, is_new_dir]}

    def add(self, root: str, path: str, now: float = None, new_dir: bool = False):
        now = time.time() if now is None else now
        with self.lock:
            per = self.items.setdefault(root, {})
            old = per.get(path)
            per[path] = [now, new_dir or (old[1] if old else False)]

    def take_ready(self, now: float = None, skip_roots=()):
        """Remove and return {root: (paths, new_dirs)} for paths that have settled."""
        now = time.time() if now is None else now
        out = {}
        with self.lock:
            for root, per in self.items.items():
                if root in skip_roots:
                    continue
                ready = [p for p, (t, _) in per.items() if now - t >= self.delay]
                if not ready:
                    continue
                paths, dirs = [], []
                for p in ready:
                    _, nd = per.pop(p)
                    (dirs if nd else paths).append(p)
                out[root] = (paths, dirs)
            for root in [r for r, per in self.items.items() if not per]:
                del self.items[root]
        return out

    def drop_root(self, root: str):
        with self.lock:
            self.items.pop(root, None)

    def __len__(self):
        with self.lock:
            return sum(len(v) for v in self.items.values())


class _Handler(FileSystemEventHandler):
    def __init__(self, owner, root):
        super().__init__()
        self.owner, self.root = owner, root

    def on_any_event(self, event):  # runs on watchdog's thread: keep it quick
        try:
            kind = getattr(event, "event_type", "")
            if kind in ("opened", "closed", "closed_no_write"):
                return
            is_dir = bool(getattr(event, "is_directory", False))
            src = os.fsdecode(event.src_path)
            if kind == "moved":
                self.owner.note(self.root, src, "deleted", is_dir)
                self.owner.note(self.root, os.fsdecode(event.dest_path), "created", is_dir)
            else:
                self.owner.note(self.root, src, kind, is_dir)
        except Exception:
            log.exception("could not read a change event")


class LiveWatcher:
    """Watches the local folders in cfg and keeps index.db up to date between scans.

    busy() returns the roots that a full scan is working on right now; on_changed() is
    called (from the watcher's thread) after the index changed; request_scan(path) asks
    for a full scan of one root."""

    CHECK_SECONDS = 30

    def __init__(self, cfg: dict, busy=lambda: (), on_changed=lambda: None, request_scan=lambda path: None, conn=None):
        self.cfg = cfg
        self.busy, self.on_changed, self.request_scan = busy, on_changed, request_scan
        self.queue = ChangeQueue(cfg.get("watch_delay_seconds", 2))
        self.exts = set(cfg["file_types"])
        self.excl = indexer.Excluder(cfg["exclude"])
        self.roots = {f["path"]: f for f in self.folders(cfg)}
        self.watches = {}   # root -> watchdog watch
        self.lost = set()   # roots that went away and need a catch-up scan when they return
        self.conn = conn
        self.observer = None
        self.stop_evt = threading.Event()
        self.thread = None
        self.last_check = 0.0

    @staticmethod
    def folders(cfg: dict):
        if not cfg.get("watch_changes", True):
            return []
        return [f for f in cfg.get("folders", []) if config.watches(f)]

    # ---- events in
    def note(self, root: str, path: str, kind: str, is_dir: bool):
        """Queue one change. Cheap checks only; the full rules run when it is indexed."""
        if not indexer.under_root(path, root):
            return
        name = os.path.basename(path)
        if self.excl.hit(path, name, is_dir):
            return
        if not is_dir and kind in ("created", "modified"):
            if os.path.splitext(name)[1].lower() not in self.exts and not os.path.isdir(path):
                return  # a temp file, a log: nothing to index
        self.queue.add(root, path, new_dir=(is_dir and kind == "created"))

    # ---- work
    def process(self, now: float = None) -> int:
        """Index every settled change. Returns how many paths changed the index."""
        if self.conn is None:
            self.conn = db.connect(self.cfg["index_db"])
        busy = set(self.busy() or ())
        changed = 0
        for root, (paths, dirs) in self.queue.take_ready(now, skip_roots=busy).items():
            rc = self.roots.get(root)
            if rc is None:
                continue
            try:
                st = indexer.update_paths(self.conn, rc, self.cfg, paths, new_dirs=dirs)
                changed += st["new"] + st["changed"] + st["removed"] + st["folders_new"]
            except Exception:
                log.exception("live update of %s failed; the next scan will catch it", root)
                try:
                    self.conn.rollback()
                except Exception:
                    pass
        if changed:
            try:
                self.on_changed()
            except Exception:
                log.exception("on_changed failed")
        return changed

    def check_drives(self):
        """Start watching drives that are there, stop watching ones that went away."""
        if self.observer is None:
            return
        for root, rc in self.roots.items():
            here = os.path.isdir(root)
            w = self.watches.get(root)
            if w is not None and (not here or not self._alive(w)):
                self._unwatch(root)
                if not here:
                    log.warning("%s went away; watching it again when it is back", root)
                    self.lost.add(root)
                w = None
            if w is None and here:
                if self._watch(root) and root in self.lost:
                    self.lost.discard(root)
                    self.request_scan(root)  # catch up on what happened while it was away

    def _alive(self, w) -> bool:
        try:
            em = self.observer._emitter_for_watch.get(w)  # noqa: watchdog internals, checked defensively
            return em is None or em.is_alive()
        except Exception:
            return True

    def _watch(self, root) -> bool:
        try:
            self.watches[root] = self.observer.schedule(_Handler(self, root), root, recursive=True)
            log.info("watching %s for changes", root)
            return True
        except Exception as e:
            log.warning("cannot watch %s: %s", root, e)
            return False

    def _unwatch(self, root):
        w = self.watches.pop(root, None)
        self.queue.drop_root(root)
        if w is not None:
            try:
                self.observer.unschedule(w)
            except Exception:
                pass

    def watched(self):
        return sorted(self.watches)

    # ---- thread
    def start(self) -> str:
        """Returns '' when running, or a short reason why live updates are off."""
        if not self.roots:
            return "off"
        if not HAVE_WATCHDOG:
            return "the watchdog package is missing (run setup_packages.bat)"
        self.observer = Observer()
        self.observer.daemon = True
        self.check_drives()
        self.observer.start()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="watcher")
        self.thread.start()
        return ""

    def _loop(self):
        winutil.lower_thread_priority()
        while not self.stop_evt.wait(0.5):
            try:
                if time.time() - self.last_check > self.CHECK_SECONDS:
                    self.last_check = time.time()
                    self.check_drives()
                if len(self.queue):
                    self.process()
            except Exception:
                log.exception("watcher loop error")

    def stop(self):
        self.stop_evt.set()
        if self.observer is not None:
            try:
                self.observer.stop()
                self.observer.join(2)
            except Exception:
                pass
