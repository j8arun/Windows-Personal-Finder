"""0.1.6: live updates from the NTFS change journal (USN), read by the File finder service.

The journal and the service only exist on Windows, so these tests feed the plain-Python
parts with made-up journal records: parsing, turning records into paths, the service's
read logic, the app's read position, and the watcher's switch between the journal and
watchdog."""
import io
import json
import os
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from filefinder import config, db, indexer, usn, usn_service, watcher
from filefinder.usn import (CLOSE, DATA_EXTEND, FILE_CREATE, FILE_DELETE, RENAME_NEW_NAME, RENAME_OLD_NAME,
                            DirTable, JournalInfo, JournalServer, UsnFeed, UsnRecord, VolumeState)

ROOT = (5 << 48) | 5   # the root folder: MFT record 5 with its sequence number
DIR = 0x10
FILE = 0x20


def rec(frn, parent, u, reason, name, attrs=FILE):
    return UsnRecord(frn, parent, u, reason, attrs, name)


def pack_v2(r: UsnRecord) -> bytes:
    name = r.name.encode("utf-16-le")
    length = (60 + len(name) + 7) // 8 * 8
    head = struct.pack("<IHHQQqqIIIIHH", length, 2, 0, r.frn, r.parent, r.usn, 0, r.reason, 0, 0, r.attrs, len(name), 60)
    return (head + name).ljust(length, b"\0")


def pack_v3(r: UsnRecord) -> bytes:
    name = r.name.encode("utf-16-le")
    length = (76 + len(name) + 7) // 8 * 8
    head = struct.pack("<IHH16s16sqqIIIIHH", length, 3, 0, r.frn.to_bytes(16, "little"), r.parent.to_bytes(16, "little"),
                       r.usn, 0, r.reason, 0, 0, r.attrs, len(name), 76)
    return (head + name).ljust(length, b"\0")


class FakeJournal:
    """A drive's journal: folders listed at the start, then records appended with rising USNs."""

    def __init__(self, dirs=(), jid=0xABC, per_read=3):
        self.jid, self.per_read = jid, per_read
        self.dirs = list(dirs)
        self.records = []
        self.first, self.next = 1000, 1000
        self.enum_calls = 0

    def add(self, frn, parent, reason, name, attrs=FILE):
        r = rec(frn, parent, self.next, reason, name, attrs)
        self.records.append(r)
        self.next += 64
        return r

    def query(self):
        return JournalInfo(self.jid, self.first, self.next)

    def read(self, start, jid):
        assert jid == self.jid
        got = [r for r in self.records if r.usn >= start][: self.per_read]
        nxt = got[-1].usn + 64 if got else max(start, self.next)
        return nxt, got

    def enum_dirs(self):
        self.enum_calls += 1
        return list(self.dirs)

    def close(self):
        pass


# ---- parsing

def test_parse_v2_and_v3_records_and_skip_files_when_listing_folders():
    a = rec(0x1_0000_0000_0042, ROOT, 1234, FILE_CREATE | CLOSE, "Plan v2.pptx")
    b = rec(0x2_0000_0000_0043, ROOT, 1300, FILE_CREATE | CLOSE, "Reports", DIR)
    c = rec(77, 0x2_0000_0000_0043, 1400, DATA_EXTEND | CLOSE, "தமிழ்.txt")
    buf = struct.pack("<q", 1500) + pack_v2(a) + pack_v2(b) + pack_v3(c)
    assert usn.next_position(buf) == 1500
    assert usn.parse_records(buf) == [a, b, c]
    assert usn.parse_records(buf, dirs_only=True) == [b]
    # a cut-off buffer stops cleanly at the last whole record
    assert usn.parse_records(buf[:-10]) == [a, b]


def test_what_each_record_means():
    ev = usn.event_of
    assert ev(rec(1, ROOT, 1, FILE_CREATE, "a.txt")) is None  # not closed yet: wait for the close record
    assert ev(rec(1, ROOT, 2, FILE_CREATE | DATA_EXTEND | CLOSE, "a.txt")) == "created"
    assert ev(rec(1, ROOT, 3, DATA_EXTEND | CLOSE, "a.txt")) == "modified"
    assert ev(rec(1, ROOT, 4, RENAME_OLD_NAME, "a.txt")) == "deleted"
    assert ev(rec(1, ROOT, 5, RENAME_NEW_NAME | CLOSE, "b.txt")) == "created"
    assert ev(rec(1, ROOT, 6, FILE_DELETE | CLOSE, "b.txt")) == "deleted"
    assert ev(rec(1, ROOT, 7, 0x800 | CLOSE, "b.txt")) is None  # only the security settings changed


def test_folder_table_turns_ids_into_paths():
    t = DirTable("f:")
    t.put(10, ROOT, "Projects")
    t.put(11, 10, "Line 4")
    assert t.path_of(11, "wip.xlsx") == "F:\\Projects\\Line 4\\wip.xlsx"
    assert t.path_of(ROOT, "top.txt") == "F:\\top.txt"
    assert t.path_of(99, "lost.txt") is None
    t.apply(rec(11, 10, 1, RENAME_NEW_NAME, "Line 5", DIR))  # renamed folder: children follow
    assert t.path_of(11, "wip.xlsx") == "F:\\Projects\\Line 5\\wip.xlsx"
    t.apply(rec(11, 10, 2, FILE_DELETE | CLOSE, "Line 5", DIR))
    assert t.path_of(11, "wip.xlsx") is None


# ---- the service's side

def test_new_client_starts_from_now_then_gets_changes():
    j = FakeJournal(dirs=[rec(10, ROOT, 0, 0, "Projects", DIR)])
    j.add(1, 10, FILE_CREATE | CLOSE, "old.txt")  # before the client: not sent
    st = VolumeState("F:", j, background=False)
    first = st.read(None, None)
    assert first["start"] and first["events"] == [] and first["next"] == j.next and j.enum_calls == 1
    j.add(2, 10, FILE_CREATE, "new.txt")
    j.add(2, 10, FILE_CREATE | DATA_EXTEND | CLOSE, "new.txt")
    j.add(20, 10, FILE_CREATE | CLOSE, "Line4", DIR)
    j.add(3, 20, FILE_CREATE | CLOSE, "inside.md")  # a file in a folder made just now
    j.add(3, 20, 0x800 | CLOSE, "inside.md")       # noise
    r = st.read(j.jid, first["next"])
    assert r["events"] == [["created", "F:\\Projects\\new.txt", False],
                           ["created", "F:\\Projects\\Line4", True],
                           ["created", "F:\\Projects\\Line4\\inside.md", False]]
    assert r["next"] == j.next and not r.get("more")
    assert st.read(j.jid, r["next"])["events"] == []


def test_rename_move_and_delete_of_a_folder():
    j = FakeJournal(dirs=[rec(10, ROOT, 0, 0, "A", DIR), rec(11, ROOT, 0, 0, "B", DIR), rec(12, 10, 0, 0, "Proj", DIR)])
    st = VolumeState("F:", j, background=False)
    pos = st.read(None, None)["next"]
    j.add(12, 10, RENAME_OLD_NAME, "Proj", DIR)
    j.add(12, 11, RENAME_NEW_NAME, "Proj 2026", DIR)
    j.add(12, 11, RENAME_NEW_NAME | CLOSE, "Proj 2026", DIR)
    j.add(4, 12, DATA_EXTEND | CLOSE, "notes.txt")
    j.add(11, ROOT, FILE_DELETE | CLOSE, "B", DIR)
    r = st.read(j.jid, pos)
    assert r["events"] == [["deleted", "F:\\A\\Proj", True],
                           ["created", "F:\\B\\Proj 2026", True],
                           ["modified", "F:\\B\\Proj 2026\\notes.txt", False],
                           ["deleted", "F:\\B", True]]


def test_client_behind_the_service_is_replayed_without_double_counting():
    j = FakeJournal(dirs=[rec(10, ROOT, 0, 0, "P", DIR)])
    st = VolumeState("F:", j, background=False)
    pos = st.read(None, None)["next"]
    j.add(20, 10, FILE_CREATE | CLOSE, "Q", DIR)
    j.add(5, 20, FILE_CREATE | CLOSE, "x.txt")
    st.read(j.jid, pos)  # a first read moves the folder table on
    again = st.read(j.jid, pos)  # File finder restarted before saving its position
    assert [e[1] for e in again["events"]] == ["F:\\P\\Q", "F:\\P\\Q\\x.txt"]
    assert st.table.path_of(20, "y") == "F:\\P\\Q\\y"


def test_long_backlog_comes_in_parts():
    j = FakeJournal(dirs=[rec(10, ROOT, 0, 0, "P", DIR)], per_read=2)
    st = VolumeState("F:", j, background=False)
    pos = st.read(None, None)["next"]
    for i in range(7):
        j.add(100 + i, 10, FILE_CREATE | CLOSE, f"f{i}.txt")
    got, rounds = [], 0
    while True:
        r = st.read(j.jid, pos, limit=3)
        got += [e[1] for e in r["events"]]
        pos = r["next"]; rounds += 1
        if not r.get("more"):
            break
    assert got == [f"F:\\P\\f{i}.txt" for i in range(7)] and rounds >= 2


def test_journal_recreated_or_wrapped_asks_for_a_scan():
    j = FakeJournal()
    st = VolumeState("F:", j, background=False)
    pos = st.read(None, None)["next"]
    j.first = pos + 500  # the journal ran past what was read
    j.next = pos + 900
    assert st.read(j.jid, pos)["reset"]
    j.first = 1000
    assert st.read(0x999, pos)["reset"]  # another journal id: it was deleted and made again


def test_client_waits_while_folders_are_listed():
    j = FakeJournal()
    st = VolumeState("F:", j, background=True)
    st._start_build = lambda: None  # the listing has not finished
    r = st.read(j.jid, j.next)
    assert r["warming"] and r["next"] == j.next and r["events"] == []


def test_server_requests():
    opened = []

    def open_volume(v):
        opened.append(v)
        if v == "Q:":
            raise OSError(0, "a FAT32 drive, not NTFS")
        return FakeJournal()
    s = JournalServer(open_volume, version="0.1.6", background=False)
    assert s.handle({"op": "ping"}) == {"ok": True, "version": "0.1.6", "protocol": usn.PROTOCOL}
    assert "error" in s.handle({"op": "read", "volume": "..\\x"})
    assert "error" in s.handle({"op": "read", "volume": "F:", "usn": "12"})
    assert "error" in s.handle({"op": "format"})
    assert s.handle({"op": "read", "volume": "f:"})["start"]
    r = s.handle({"op": "read", "volume": "Q:"})
    assert r["volume_error"] and "NTFS" in r["error"]
    assert opened == ["F:", "Q:"]


# ---- the pipe

class FakePipe:
    def __init__(self, answers):
        self.out = io.BytesIO()
        self.chunks = list(answers)

    def write(self, b): self.out.write(b)
    def read(self, n): return self.chunks.pop(0) if self.chunks else b""
    def close(self): pass


def test_pipe_messages_can_arrive_in_pieces():
    p = FakePipe([b'{"ok": tr', b'ue, "version": "0.1.6"}\n'])
    t = usn.PipeTransport(opener=lambda: p)
    assert t.request({"op": "ping"}) == {"ok": True, "version": "0.1.6"}
    assert json.loads(p.out.getvalue()) == {"op": "ping"}
    with pytest.raises(usn.ServiceDown):
        t.request({"op": "ping"})  # the service hung up
    assert t.f is None

    def refuse():
        raise FileNotFoundError(2, "The system cannot find the file specified")
    with pytest.raises(usn.ServiceDown):
        usn.PipeTransport(opener=refuse).request({"op": "ping"})


# ---- the app's read position

def test_feed_keeps_its_place_and_saves_only_on_commit():
    saved = {"F": "2748:1640"}
    asked = []

    def request(msg):
        asked.append(msg)
        return {"journal": 2748, "next": msg["usn"] + 128, "events": [["created", "F:\\a.txt", False]], "more": False}
    f = UsnFeed("F:\\", request, lambda: saved.get("F"), lambda t: saved.__setitem__("F", t))
    b = f.poll()
    assert asked[0]["journal"] == 2748 and asked[0]["usn"] == 1640 and asked[0]["volume"] == "F:"
    assert b.events == [["created", "F:\\a.txt", False]] and not b.scan
    assert saved["F"] == "2748:1640"  # not yet: the change is not in the index
    f.commit()
    assert saved["F"] == "2748:1768"


def test_feed_first_start_and_reset():
    saved = {}
    f = UsnFeed("F:", lambda m: {"journal": 7, "next": 500, "events": [], "start": True}, lambda: None,
                lambda t: saved.__setitem__("F", t))
    assert not f.poll().scan and saved["F"] == "7:500"  # first start: from now, no scan
    f.request = lambda m: {"journal": 8, "next": 90, "events": [], "reset": True}
    assert f.poll().scan and saved["F"] == "8:90"
    f.request = lambda m: {"error": "F: cannot read the change journal"}
    with pytest.raises(usn.FeedError):
        f.poll()
    assert usn.UsnFeed("F:", None, lambda: "junk", None) is not None


def test_volume_of():
    assert usn.volume_of("F:\\") == "F:" and usn.volume_of("f:\\Projects") == "F:"
    assert usn.volume_of("\\\\server\\share") is None and usn.volume_of("Z") is None and usn.volume_of("/home/x") is None


# ---- the watcher on the journal (made-up service, real index)

@pytest.fixture()
def live(tmp_path, monkeypatch):
    root = tmp_path / "F"
    (root / "Reports").mkdir(parents=True)
    (root / "Reports" / "plan.txt").write_text("kepware plan", encoding="utf-8")
    cfg = config.load_config(tmp_path / "config.json")
    cfg["file_types"] = [".txt", ".md"]
    cfg["index_db"] = str(tmp_path / "index.db")
    cfg["exclude"] = ["*\\Temp\\*", "~$*"]
    cfg["live_updates"] = "usn"
    rc = {"path": str(root), "source": "local", "read_text": True, "enabled": True}
    cfg["folders"] = [rc]
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    indexer.scan_root(conn, rc, cfg)
    real = usn.volume_of
    monkeypatch.setattr(usn, "volume_of", lambda p: "F:" if str(p).startswith(str(root)) else real(p))
    return cfg, conn, rc, root


class FakeService:
    def __init__(self):
        self.up, self.pos, self.pending, self.reads = True, 100, [], []

    def __call__(self, msg):
        if not self.up:
            raise usn.ServiceDown("pipe not found")
        if msg["op"] == "ping":
            return {"ok": True, "version": "0.1.6"}
        self.reads.append(msg)
        if msg["usn"] is None:
            return {"journal": 1, "next": self.pos, "events": [], "start": True}
        ev, self.pending = self.pending, []
        self.pos += 64 * len(ev)
        return {"journal": 1, "next": self.pos, "events": ev}


def names(conn):
    return {r["name"] for r in conn.execute("SELECT name FROM files WHERE deleted=0 AND kind='file'")}


def test_journal_changes_reach_the_index_and_the_place_is_saved(live):
    cfg, conn, rc, root = live
    svc = FakeService()
    busy = set()
    w = watcher.LiveWatcher(cfg, conn=conn, usn_request=svc, busy=lambda: busy)
    assert w._try_usn() == "" and w.labels() == [str(root) + " (USN)"] and w.watched() == [rc["path"]]
    assert db.get_meta(conn, "usn_cursor:F:") == "1:100"
    (root / "Reports" / "fresh.txt").write_text("seen through the journal")
    svc.pending = [["created", str(root / "Reports" / "fresh.txt"), False],
                   ["created", str(root / "Reports" / "~$fresh.txt"), False],
                   ["created", str(root.parent / "elsewhere.txt"), False]]
    assert w.poll_journal() == 3 and len(w.queue) == 1
    busy.add(rc["path"])  # a scan of the drive runs: nothing is indexed, and the place is not saved
    w.process(now=time.time() + 10)
    assert db.get_meta(conn, "usn_cursor:F:") == "1:100"
    busy.clear()
    assert w.process(now=time.time() + 10) == 1
    assert "fresh.txt" in names(conn) and db.get_meta(conn, "usn_cursor:F:") == "1:292"


def test_falls_back_to_watchdog_and_comes_back(live):
    cfg, conn, rc, root = live
    svc = FakeService(); svc.up = False
    modes = []

    class FakeObserver:
        def schedule(self, handler, path, recursive=True): return ("watch", path)
        def unschedule(self, w): pass
        def start(self): pass

    w = watcher.LiveWatcher(cfg, conn=conn, usn_request=svc, on_mode=modes.append)
    assert "not running" in w._try_usn() and w.feeds == {}
    w.observer = FakeObserver(); w.check_drives()
    assert w.labels() == [str(root)]  # on watchdog
    svc.up = True
    w.fallback = "the File finder service is not running"
    w.retry_journal()
    assert w.labels() == [str(root) + " (USN)"] and w.watches == {} and modes == [""] and w.fallback == ""
    svc.up = False  # the service stops
    w.poll_journal()
    assert w.feeds == {} and w.labels() == [str(root)] and "stopped" in modes[-1]


def test_a_drive_the_journal_cannot_read_stays_on_watchdog(live):
    cfg, conn, rc, root = live

    def svc(msg):
        if msg["op"] == "ping":
            return {"ok": True}
        return {"error": "F: a FAT32 drive, not NTFS", "volume_error": True}
    w = watcher.LiveWatcher(cfg, conn=conn, usn_request=svc)
    assert "NTFS" in w._try_usn() and w.feeds == {} and "F:" in w.no_usn
    w.retry_journal()  # not asked again for that drive
    assert w.feeds == {}


def test_watchdog_mode_never_asks_the_service(live):
    cfg, conn, rc, root = live
    cfg["live_updates"] = "watchdog"

    def svc(msg):
        raise AssertionError("asked the service")
    w = watcher.LiveWatcher(cfg, conn=conn, usn_request=svc)
    assert w.mode == "watchdog"
    w.retry_journal()


# ---- service helpers

def test_only_the_installing_user_may_use_the_pipe():
    sid = "S-1-5-21-1004336348-1177238915-682003330-1001"
    assert usn_service.pipe_sddl(sid) == f"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;{sid})"
    assert usn_service.valid_sid(sid)
    for bad in ("", "S-1-5)(A;;GA;;;WD", "WD", "S-1-5-21-1;x"):
        assert not usn_service.valid_sid(bad)
    assert "WD" not in usn_service.pipe_sddl("S-1-5)(A;;GA;;;WD")
    assert usn_service.owner_from_args(["x.exe", "--owner-sid", sid]) == sid
    assert usn_service.owner_from_args(["x.exe", "--owner-sid", "S-1-5)(A"]) == ""


def test_service_command_line():
    cmd = usn_service.service_command(Path("C:/Program Files/FileFinder Service"), "S-1-5-18")
    assert cmd.startswith('"') and cmd.endswith('FileFinderService.exe" --owner-sid S-1-5-18')
    assert "--owner-sid" not in usn_service.service_command(Path("C:/x"), "bad")


@pytest.mark.skipif(sys.platform == "win32", reason="checks the non-Windows answers")
def test_service_state_off_windows():
    assert usn_service.service_state() == "notwindows"
    assert usn_service.install_elevated()[0] is False
    assert usn_service.ping() is None


def test_default_is_watchdog(tmp_path):
    assert config.load_config(tmp_path / "config.json")["live_updates"] == "watchdog"


# ---- Settings (needs PySide6)

def test_settings_live_updates_choice(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication, QMessageBox
    from filefinder import settings_ui
    QApplication.instance() or QApplication([])
    state = {"s": "missing"}
    calls = []
    monkeypatch.setattr(settings_ui.usnsvc, "service_state", lambda: state["s"])

    def install():
        calls.append("install"); state["s"] = "running"; return True, "The service is installed and running."
    monkeypatch.setattr(settings_ui.usnsvc, "install_elevated", install)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    p = tmp_path / "config.json"; p.write_text("{}")
    d = settings_ui.SettingsDialog(config.load_config(p), p)
    assert d.live_mode.currentData() == "watchdog" and "not installed" in d.svc_status.text()
    assert d.svc_install.isEnabled() and not d.svc_remove.isEnabled()
    d.live_mode.setCurrentIndex(1)
    d._save()
    assert calls == ["install"] and json.loads(p.read_text())["live_updates"] == "usn"
    d2 = settings_ui.SettingsDialog(config.load_config(p), p)
    assert d2.live_mode.currentData() == "usn" and "running" in d2.svc_status.text()
    assert d2.svc_install.isHidden() and d2.svc_remove.isEnabled()
    state["s"] = "notwindows"
    d3 = settings_ui.SettingsDialog(config.load_config(p), p)
    assert not d3.svc_install.isEnabled() and "only on Windows" in d3.svc_status.text()
