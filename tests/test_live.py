"""0.1.5: live updates for local drives, the Win+1 shortcut and the settings migration."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from filefinder import config, db, indexer, search, winutil
from filefinder.watcher import ChangeQueue, LiveWatcher


@pytest.fixture()
def live(tmp_path):
    root = tmp_path / "F"
    (root / "Reports").mkdir(parents=True)
    (root / "Temp").mkdir()
    (root / "Reports" / "plan.txt").write_text("kepware plan", encoding="utf-8")
    cfg = config.load_config(tmp_path / "config.json")
    cfg["file_types"] = [".txt", ".md"]
    cfg["index_db"] = str(tmp_path / "index.db")
    cfg["exclude"] = ["*\\Temp\\*", "~$*"]
    rc = {"path": str(root), "source": "local", "read_text": True, "enabled": True}
    cfg["folders"] = [rc, {"path": str(tmp_path / "Z"), "source": "network", "enabled": True}]
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    indexer.scan_root(conn, rc, cfg)
    return cfg, conn, rc, root


def live_names(conn, kind="file"):
    return {r["name"] for r in conn.execute("SELECT name FROM files WHERE deleted=0 AND kind=?", (kind,))}


def found(conn, cfg, text):
    return [x["name"] for x in search.search_files(conn, search.parse_query(text, cfg), cfg)]


# ---- queue

def test_queue_waits_until_quiet():
    q = ChangeQueue(2)
    q.add("F", "F/a.txt", now=100)
    q.add("F", "F/a.txt", now=101.5)  # still being written
    assert q.take_ready(now=102.5) == {}
    assert q.take_ready(now=103.6) == {"F": (["F/a.txt"], [])}
    assert len(q) == 0


def test_queue_holds_roots_being_scanned_and_keeps_new_dir_flag():
    q = ChangeQueue(1)
    q.add("F", "F/new", now=0, new_dir=True)
    q.add("F", "F/new", now=0.5)  # a later modified event keeps it marked as new
    assert q.take_ready(now=5, skip_roots={"F"}) == {}
    assert q.take_ready(now=5) == {"F": ([], ["F/new"])}


# ---- single path updates

def test_new_file_and_edit_show_without_a_scan(live):
    cfg, conn, rc, root = live
    f = root / "Reports" / "new_note.txt"
    f.write_text("opc ua endpoint 4840", encoding="utf-8")
    st = indexer.update_paths(conn, rc, cfg, [str(f)])
    assert st["new"] == 1 and found(conn, cfg, '"4840"') == ["new_note.txt"]
    f.write_text("opc ua endpoint 4841 edited", encoding="utf-8")
    os.utime(f, (time.time() + 5, time.time() + 5))
    st = indexer.update_paths(conn, rc, cfg, [str(f)])
    assert st["changed"] == 1 and found(conn, cfg, '"4841"') == ["new_note.txt"] and found(conn, cfg, '"4840"') == []


def test_saves_within_an_hour_are_one_version(live):
    cfg, conn, rc, root = live
    f = root / "Reports" / "plan.txt"
    conn.execute("UPDATE versions SET seen = seen - 7200"); conn.commit()  # v1 was recorded two hours ago
    for i in range(3):
        f.write_text(f"kepware plan edit {i}", encoding="utf-8")
        os.utime(f, (time.time() + 10 * (i + 1), time.time() + 10 * (i + 1)))
        indexer.update_paths(conn, rc, cfg, [str(f)])
    r = conn.execute("SELECT id, version FROM files WHERE name='plan.txt'").fetchone()
    assert r["version"] == 2
    assert conn.execute("SELECT COUNT(*) FROM versions WHERE file_id=?", (r["id"],)).fetchone()[0] == 2
    # the full scan afterwards sees nothing new
    st = indexer.scan_root(conn, rc, cfg)
    assert st["changed"] == 0 and st["new"] == 0


def test_delete_rename_and_wrong_type(live):
    cfg, conn, rc, root = live
    f = root / "Reports" / "plan.txt"
    g = root / "Reports" / "plan_final.txt"
    f.rename(g)
    indexer.update_paths(conn, rc, cfg, [str(f), str(g)])
    assert "plan.txt" not in live_names(conn) and "plan_final.txt" in live_names(conn)
    h = root / "Reports" / "plan_final.bak"
    g.rename(h)  # no longer a file type we index
    indexer.update_paths(conn, rc, cfg, [str(g), str(h)])
    assert live_names(conn) == set()


def test_new_folder_is_walked_and_deleted_folder_takes_its_files(live):
    cfg, conn, rc, root = live
    d = root / "Projects" / "Line4"
    d.mkdir(parents=True)
    (d / "a.txt").write_text("alpha")
    (d / "b.md").write_text("beta")
    (d / "skip.pdf").write_text("not a type here")
    st = indexer.update_paths(conn, rc, cfg, [], new_dirs=[str(root / "Projects")])
    assert {"a.txt", "b.md"} <= live_names(conn) and "skip.pdf" not in live_names(conn)
    assert {"Projects", "Line4"} <= live_names(conn, "folder")
    import shutil
    shutil.rmtree(root / "Projects")
    st = indexer.update_paths(conn, rc, cfg, [str(root / "Projects")])  # Windows may report it as a file
    assert st["removed"] == 4
    assert live_names(conn) == {"plan.txt"} and "Line4" not in live_names(conn, "folder")


def test_excluded_folders_stay_out(live):
    cfg, conn, rc, root = live
    t = root / "Temp" / "deep"
    t.mkdir()
    (t / "x.txt").write_text("x")
    (root / "Reports" / "~$lock.txt").write_text("lock")
    indexer.update_paths(conn, rc, cfg, [str(t / "x.txt"), str(root / "Reports" / "~$lock.txt")], new_dirs=[str(t)])
    assert live_names(conn) == {"plan.txt"}


def test_paths_outside_the_root_are_ignored(live, tmp_path):
    cfg, conn, rc, root = live
    other = tmp_path / "elsewhere.txt"; other.write_text("x")
    indexer.update_paths(conn, rc, cfg, [str(other), str(root)])
    assert live_names(conn) == {"plan.txt"}


# ---- the watcher itself (events are fed by hand; no watchdog needed)

def test_only_local_folders_are_watched(live):
    cfg, conn, rc, root = live
    w = LiveWatcher(cfg, conn=conn)
    assert list(w.roots) == [rc["path"]]
    cfg2 = dict(cfg, watch_changes=False)
    assert LiveWatcher(cfg2, conn=conn).roots == {}
    cfg3 = dict(cfg, folders=[dict(rc, watch=False)])
    assert LiveWatcher(cfg3, conn=conn).roots == {}


def test_watcher_events_end_up_in_the_index(live):
    cfg, conn, rc, root = live
    changed = []
    busy = set()
    w = LiveWatcher(cfg, conn=conn, busy=lambda: busy, on_changed=lambda: changed.append(1))
    r = rc["path"]
    f = root / "Reports" / "fresh.txt"; f.write_text("hello live")
    w.note(r, str(f), "created", False)
    w.note(r, str(root / "Reports" / "~WRL0001.tmp"), "created", False)  # Office temp file: ignored
    w.note(r, str(root / "Temp" / "junk.txt"), "created", False)  # excluded
    assert len(w.queue) == 1
    busy.add(r)  # a full scan of F: is running: wait
    assert w.process(now=time.time() + 10) == 0 and len(w.queue) == 1
    busy.clear()
    assert w.process(now=time.time() + 10) == 1 and changed == [1]
    assert "fresh.txt" in live_names(conn)


def test_drive_going_away_and_back(live, monkeypatch):
    cfg, conn, rc, root = live
    scans = []

    class FakeObserver:
        def __init__(self): self.n = 0
        def schedule(self, handler, path, recursive=True):
            self.n += 1; return ("watch", path, self.n)
        def unschedule(self, w): pass

    w = LiveWatcher(cfg, conn=conn, request_scan=scans.append)
    w.observer = FakeObserver()
    w.check_drives()
    assert w.watched() == [rc["path"]]
    moved = root.with_name("F_gone"); root.rename(moved)
    w.check_drives()
    assert w.watched() == [] and scans == []
    moved.rename(root)
    w.check_drives()
    assert w.watched() == [rc["path"]] and scans == [rc["path"]]


def test_real_watchdog_picks_up_a_new_file(live):
    pytest.importorskip("watchdog")
    cfg, conn, rc, root = live
    cfg["watch_delay_seconds"] = 0.3
    hits = []
    w = LiveWatcher(cfg, on_changed=lambda: hits.append(1))
    assert w.start() == ""
    try:
        time.sleep(0.5)
        (root / "Reports" / "watched.txt").write_text("seen live")
        for _ in range(60):
            if hits:
                break
            time.sleep(0.1)
        assert "watched.txt" in live_names(conn)
    finally:
        w.stop()


# ---- shortcut

class Keys:
    def __init__(self): self.down = set()
    def __call__(self, vk): return vk in self.down


def test_parse_win_1():
    assert winutil.parse_hotkey("win+1") == (0x8, 0x31)
    assert winutil.needs_hook("win+1") and not winutil.needs_hook("ctrl+alt+space")


def test_matcher_takes_win_1_once_and_swallows_it():
    keys = Keys()
    m = winutil.HotkeyMatcher("win+1", keys)
    assert m.feed(0x31, True) == (False, False, False)  # 1 alone types a 1
    assert m.feed(0x31, False) == (False, False, False)
    keys.down.add(0x5B)  # left Win held
    assert m.feed(0x31, True) == (True, True, True)  # swallow, open, stop Start opening
    assert m.feed(0x31, True) == (True, False, False)  # auto-repeat: no second toggle
    assert m.feed(0x31, False) == (True, False, False)
    assert m.feed(winutil.MASK_VK, True, injected=True) == (False, False, False)
    keys.down.add(0xA0)  # Win+Shift+1 is not ours
    assert m.feed(0x31, True) == (False, False, False)


def test_matcher_right_win_and_other_shortcuts():
    keys = Keys(); keys.down.add(0x5C)
    assert winutil.HotkeyMatcher("win+1", keys).feed(0x31, True)[1]
    keys = Keys(); keys.down |= {0xA2, 0x12}
    swallow, fire, mask = winutil.HotkeyMatcher("ctrl+alt+space", keys).feed(0x20, True)
    assert swallow and fire and mask


# ---- settings migration

def test_old_config_moves_to_win_1(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"hotkey": "alt+space", "hotkey_fallback": "ctrl+alt+space", "theme": "dark"}))
    cfg = config.load_config(p)
    assert cfg["hotkey"] == "win+1" and "hotkey_fallback" not in cfg and cfg["theme"] == "dark"
    saved = json.loads(p.read_text())
    assert saved["hotkey"] == "win+1" and "hotkey_fallback" not in saved and saved["config_version"] == config.CONFIG_VERSION
    # once moved, a shortcut chosen later in Settings is kept
    config.update_user_file({"hotkey": "ctrl+alt+f"}, p)
    assert config.load_config(p)["hotkey"] == "ctrl+alt+f"


def test_new_config_defaults(tmp_path):
    cfg = config.load_config(tmp_path / "config.json")
    assert cfg["hotkey"] == "win+1" and cfg["watch_changes"] is True
    assert [config.watches(f) for f in cfg["folders"]] == [True, False, False]
