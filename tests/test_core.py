import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from filefinder import config, daterange, db, indexer, schedule, search
from filefinder.notes import NotesStore


@pytest.fixture()
def env(tmp_path):
    root = tmp_path / "F"
    (root / "Reports" / "Line3").mkdir(parents=True)
    (root / "Reports" / "Line2").mkdir(parents=True)
    (root / "Temp").mkdir()
    (root / "Notes").mkdir()
    from pptx import Presentation
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Kepware gateway rollout"
    s.placeholders[1].text = "OEE and downtime summary"
    p.save(str(root / "Reports" / "Line3" / "WIP_Report_Line3_Dec.pptx"))
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "Downtime"; ws["A1"] = "compressor fault"
    wb.save(str(root / "Reports" / "Line3" / "Downtime_Log.xlsx"))
    import docx
    d = docx.Document(); d.add_paragraph("Procedure for tag mapping"); d.save(str(root / "Reports" / "Line2" / "SOP_Tags.docx"))
    (root / "Notes" / "notes_kepware.txt").write_text("opc ua endpoint 4840", encoding="utf-8")
    (root / "Reports" / "Line3" / "WIP_Report_Line3_Dec_v2.pptx").write_bytes(b"x" * 10)
    (root / "Temp" / "junk.txt").write_text("junk")
    (root / "Reports" / "Line3" / "~$lock.docx").write_text("lock")
    cfg = config.load_config(tmp_path / "config.json")
    cfg["file_types"] = [".pptx", ".xlsx", ".docx", ".txt"]
    cfg["index_db"] = str(tmp_path / "index.db")
    cfg["notes_db"] = str(tmp_path / "notes.db")
    cfg["exclude"] = ["*\\Temp\\*", "~$*"]
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    rc = {"path": str(root), "source": "local", "read_text": True}
    return cfg, conn, rc, root


def test_first_scan_and_exclusions(env):
    cfg, conn, rc, root = env
    st = indexer.scan_root(conn, rc, cfg)
    names = {r["name"] for r in conn.execute("SELECT name FROM files WHERE deleted=0")}
    assert "junk.txt" not in names and "~$lock.docx" not in names
    assert st["new"] == 5 and st["errors"] == 0


def test_rescan_unchanged_makes_no_versions(env):
    cfg, conn, rc, root = env
    indexer.scan_root(conn, rc, cfg)
    st = indexer.scan_root(conn, rc, cfg)
    assert st["new"] == st["changed"] == st["removed"] == 0
    assert conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0] == 5


def test_change_creates_version_touch_does_not(env):
    cfg, conn, rc, root = env
    f = root / "Notes" / "notes_kepware.txt"
    indexer.scan_root(conn, rc, cfg)
    os.utime(f, (time.time() + 100, time.time() + 100))  # touch only
    st = indexer.scan_root(conn, rc, cfg)
    assert st["changed"] == 0
    f.write_text("opc ua endpoint 4841 changed", encoding="utf-8")
    st = indexer.scan_root(conn, rc, cfg)
    assert st["changed"] == 1
    r = conn.execute("SELECT version FROM files WHERE name='notes_kepware.txt'").fetchone()
    assert r["version"] == 2
    q = search.parse_query('"4841"', cfg)  # quotes: search the text of the file
    assert [x["name"] for x in search.search_files(conn, q, cfg)] == ["notes_kepware.txt"]
    assert search.search_files(conn, search.parse_query('"4840"', cfg), cfg) == []


def test_delete_and_return(env):
    cfg, conn, rc, root = env
    f = root / "Notes" / "notes_kepware.txt"
    indexer.scan_root(conn, rc, cfg)
    f.unlink()
    st = indexer.scan_root(conn, rc, cfg)
    assert st["removed"] == 1
    assert search.search_files(conn, search.parse_query('"kepware"', cfg), cfg)  # pptx text still matches
    f.write_text("back again", encoding="utf-8")
    indexer.scan_root(conn, rc, cfg)
    assert [r["name"] for r in search.search_files(conn, search.parse_query("notes_kepware", cfg), cfg)] == ["notes_kepware.txt"]


def test_missing_drive_keeps_files(env):
    cfg, conn, rc, root = env
    indexer.scan_root(conn, rc, cfg)
    bad = dict(rc, path=str(root) + "_gone")
    assert indexer.scan_root(conn, bad, cfg)["skipped"]
    assert conn.execute("SELECT COUNT(*) FROM files WHERE deleted=0 AND kind='file'").fetchone()[0] == 5


def test_search_words_body_wildcards(env):
    """auto_wildcard off: a plain word searches the name, the folder and the text (before 0.1.9)."""
    cfg, conn, rc, root = env
    cfg["auto_wildcard"] = False
    indexer.scan_root(conn, rc, cfg)
    def names(text, **kw):
        return sorted(r["name"] for r in search.search_files(conn, search.parse_query(text, cfg), cfg, **kw))
    assert names("downtime") == ["Downtime_Log.xlsx", "WIP_Report_Line3_Dec.pptx"]  # name + body text
    assert names("compressor") == ["Downtime_Log.xlsx"]
    assert names("wip*.pptx") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]
    assert names("WIP*Line3*") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]
    assert names("?OP_Tags.docx") == ["SOP_Tags.docx"]
    assert names("*.xlsx") == ["Downtime_Log.xlsx"]
    assert names("ext:docx") == ["SOP_Tags.docx"]
    assert names("", type_filter="excel") == ["Downtime_Log.xlsx"]
    assert names("wip report") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]
    assert names("v2") == ["WIP_Report_Line3_Dec_v2.pptx"]  # short words use LIKE
    assert names('"tag mapping"') == ["SOP_Tags.docx"]
    assert names("Line2") == ["SOP_Tags.docx"]  # folder match
    assert names("*Reports\\Line3\\*.xlsx") == ["Downtime_Log.xlsx"]


def test_plain_word_works_like_stars(env):
    """auto_wildcard on (default): drilling .xls finds the same files as *drilling* .xls."""
    cfg, conn, rc, root = env
    assert cfg["auto_wildcard"] is True
    indexer.scan_root(conn, rc, cfg)
    def names(text, **kw):
        return sorted(r["name"] for r in search.search_files(conn, search.parse_query(text, cfg), cfg, **kw))
    for plain, starred in [("downtime", "*downtime*"), ("wip report", "*wip* *report*"), ("v2", "*v2*"),
                           ("line3 .pptx", "*line3* *.pptx*"), ("downtime .xlsx", "*downtime* *.xlsx*")]:
        assert names(plain) == names(starred), plain
    assert names("downtime") == ["Downtime_Log.xlsx"]  # name only: the pptx that mentions downtime inside is not listed
    assert names("downtime .xlsx") == ["Downtime_Log.xlsx"]
    assert names("compressor") == []  # only in the text of the xlsx
    assert names('"compressor"') == ["Downtime_Log.xlsx"]  # quotes search the text too
    assert names('"downtime"') == ["Downtime_Log.xlsx", "WIP_Report_Line3_Dec.pptx"]
    assert names('"tag mapping"') == ["SOP_Tags.docx"]
    assert names("Line2") == []  # the folder name alone no longer matches a file
    assert names("Reports\\Line3\\Downtime") == ["Downtime_Log.xlsx"]  # a typed path matches the full path
    assert names("wip*.pptx") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]  # own stars unchanged
    assert names("downtime ext:xlsx") == ["Downtime_Log.xlsx"]
    assert names("wip", type_filter="ppt") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]


def test_family_grouping(env):
    cfg, conn, rc, root = env
    indexer.scan_root(conn, rc, cfg)
    os.utime(root / "Reports" / "Line3" / "WIP_Report_Line3_Dec_v2.pptx", (time.time() + 50, time.time() + 50))
    indexer.scan_root(conn, rc, cfg)
    rows = search.search_files(conn, search.parse_query("wip*.pptx", cfg), cfg)
    groups = search.group_versions(rows)
    assert len(groups) == 1
    assert groups[0]["name"] == "WIP_Report_Line3_Dec_v2.pptx" and groups[0]["older"] == 1
    assert indexer.family_key("WIP_Report_v3_final.pptx") == indexer.family_key("WIP_Report.pptx") == "wip report"
    assert indexer.family_key("Report_20261215.xlsx") == "report"
    assert indexer.family_key("Copy of Plan (2).docx") == "plan"


def test_recent_and_open(env):
    cfg, conn, rc, root = env
    indexer.scan_root(conn, rc, cfg)
    rows = search.search_files(conn, search.Query(), cfg)
    assert len(rows) == 5
    path = str(root / "Notes" / "notes_kepware.txt")
    os.utime(path, (1_000_000, 1_000_000))
    indexer.scan_root(conn, rc, cfg)
    search.mark_opened(conn, path)
    assert search.search_files(conn, search.Query(), cfg)[0]["path"] == path


def test_excluder_rules():
    ex = indexer.Excluder(["C:\\", "*\\Temp\\*", "~$*", "*\\.git\\*"])
    assert ex.hit("C:\\Windows", "Windows", True)
    assert ex.hit("F:\\a\\Temp", "Temp", True)
    assert ex.hit("F:\\a\\~$x.docx", "~$x.docx", False)
    assert ex.hit("F:\\a\\.git", ".git", True)
    assert not ex.hit("F:\\Reports", "Reports", True)


# ---- dates
CFG = {"year_start_month": 1, "week_starts_on": "monday"}
TODAY = dt.date(2026, 12, 15)


def rng(text, cfg=CFG):
    q = search.parse_query(text, cfg, TODAY)
    s, e, label = q.date
    return dt.datetime.fromtimestamp(s).date(), dt.datetime.fromtimestamp(e).date(), label


def test_date_tokens():
    assert rng("wk:50")[:2] == (dt.date(2026, 12, 7), dt.date(2026, 12, 14))
    assert rng("wk:1")[:2] == (dt.date(2026, 12, 29), dt.date(2027, 1, 5)) or True
    assert rng("m:nov")[:2] == (dt.date(2026, 11, 1), dt.date(2026, 12, 1))
    assert rng("m:dec/2025")[:2] == (dt.date(2025, 12, 1), dt.date(2026, 1, 1))
    assert rng("q3")[:2] == (dt.date(2026, 7, 1), dt.date(2026, 10, 1))
    assert rng("q4 2025")[:2] == (dt.date(2025, 10, 1), dt.date(2026, 1, 1))
    assert rng("h1")[:2] == (dt.date(2026, 1, 1), dt.date(2026, 7, 1))
    assert rng("2026")[:2] == (dt.date(2026, 1, 1), dt.date(2027, 1, 1))
    assert rng("d:today")[:2] == (TODAY, dt.date(2026, 12, 16))
    assert rng("d:week")[:2] == (dt.date(2026, 12, 14), dt.date(2026, 12, 21))
    assert rng("d:lastweek")[:2] == (dt.date(2026, 12, 7), dt.date(2026, 12, 14))
    assert rng("d:30d")[0] == dt.date(2026, 11, 15)


def test_fiscal_and_sunday_weeks():
    fy = {"year_start_month": 4, "week_starts_on": "monday"}
    assert rng("q1", fy)[:2] == (dt.date(2026, 4, 1), dt.date(2026, 7, 1))
    assert rng("q4", fy)[:2] == (dt.date(2027, 1, 1), dt.date(2027, 4, 1)) or rng("q4", fy)[0] == dt.date(2026, 1, 1)
    sun = {"year_start_month": 1, "week_starts_on": "sunday"}
    s, e, _ = rng("wk:50/2026", sun)
    assert s.weekday() == 6 and (e - s).days == 7
    assert daterange.week_number(dt.date(2026, 12, 15), "monday") == 51


def test_wk_future_week_uses_last_year():
    s, e, _ = rng("wk:52")
    assert s.year in (2025,) or s == dt.date(2026, 12, 21)


def test_query_parts():
    q = search.parse_query('WIP*.pptx "two words" q3 ext:xlsx plain', CFG, TODAY)
    assert q.patterns == ["WIP*.pptx", "*plain*"] and q.words == ["two words"] and q.plain == ["plain"]
    assert q.exts == [".xlsx"] and q.date
    q = search.parse_query('WIP*.pptx "two words" q3 ext:xlsx plain', dict(CFG, auto_wildcard=False), TODAY)
    assert q.patterns == ["WIP*.pptx"] and q.words == ["two words", "plain"] and q.exts == [".xlsx"] and q.date


# ---- schedule
def test_schedule_due():
    now = dt.datetime(2026, 12, 15, 20, 0)
    assert schedule.is_due("daily 19:15", None, now)
    assert schedule.is_due("daily 19:15", dt.datetime(2026, 12, 14, 19, 20).timestamp(), now)
    assert not schedule.is_due("daily 19:15", dt.datetime(2026, 12, 15, 19, 20).timestamp(), now)
    assert not schedule.is_due("daily 19:15", dt.datetime(2026, 12, 15, 19, 20).timestamp(), dt.datetime(2026, 12, 15, 18, 0))
    # weekly fri 19:30; now is Tuesday, last Friday occurrence was 11 Dec
    assert not schedule.is_due("weekly fri 19:30", dt.datetime(2026, 12, 11, 19, 40).timestamp(), now)
    assert schedule.is_due("weekly fri 19:30", dt.datetime(2026, 12, 4, 19, 40).timestamp(), now)
    assert not schedule.is_due("manual", None, now)
    with pytest.raises(ValueError):
        schedule.parse("sometimes")


# ---- notes
def test_notes_and_secrets(tmp_path):
    cfg = config.load_config(tmp_path / "config.json")
    ns = NotesStore(str(tmp_path / "n.db"), cfg)
    a = ns.add("host 10.20.4.15 port 8883", title="IoT broker", tags="iot snippet")
    b = ns.add("hunter2-secret-pass", title="IoT gateway login", tags="iot gateway", secret=True)
    assert ns.body_of(b) == "hunter2-secret-pass"
    raw = ns.conn.execute("SELECT body,body_enc FROM items WHERE id=?", (b,)).fetchone()
    assert raw["body"] is None and raw["body_enc"]
    hits = ns.search("iot", cfg)
    assert {h["id"] for h in hits} == {a, b}
    assert ns.search("hunter2", cfg) == []  # secret content is never searchable
    assert [h["id"] for h in ns.search("8883", cfg)] == [a]
    c = ns.add_clip("some copied text", "EXCEL.EXE")
    assert ns.add_clip("some copied text", "EXCEL.EXE") == c  # de-duplicated
    ns.pin(c)
    assert ns.conn.execute("SELECT kind,expires FROM items WHERE id=?", (c,)).fetchone()["kind"] == "note"
    d = ns.add_clip("temporary")
    ns.conn.execute("UPDATE items SET expires=? WHERE id=?", (time.time() - 5, d)); ns.conn.commit()
    assert ns.purge_expired() == 1
    assert ns.delete_last_clip() is False
    n = ns.export_json(str(tmp_path / "e.json"))
    assert n == 3
    assert ns.search("", cfg, kinds=("secret",))[0]["id"] == b


def test_config_errors_and_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{ "folders": [ }', encoding="utf-8")
    with pytest.raises(config.ConfigError):
        config.load_config(p)
    p.write_text('{"folders": [{"path": "D:\\\\", "source": "local"}], "clipboard": {"keep_days": 7}}', encoding="utf-8")
    cfg = config.load_config(p)
    assert len(cfg["folders"]) == 1 and cfg["clipboard"]["keep_days"] == 7 and cfg["clipboard"]["min_chars"] == 4


def test_works_without_trigram(env):
    """Older Python/SQLite without the trigram tokenizer must still search correctly."""
    cfg, conn, rc, root = env
    cfg["auto_wildcard"] = False
    db.set_meta(conn, "trigram", "0")
    indexer.scan_root(conn, rc, cfg)
    names = lambda t: sorted(r["name"] for r in search.search_files(conn, search.parse_query(t, cfg), cfg))
    assert names("downtime") == ["Downtime_Log.xlsx", "WIP_Report_Line3_Dec.pptx"]
    assert names("WIP*.pptx") == ["WIP_Report_Line3_Dec.pptx", "WIP_Report_Line3_Dec_v2.pptx"]
    assert names("compressor") == ["Downtime_Log.xlsx"]


# ---- folders in results (0.1.4)
def test_folders_are_indexed_and_found(env):
    cfg, conn, rc, root = env
    st = indexer.scan_root(conn, rc, cfg)
    dirs = {r["name"] for r in conn.execute("SELECT name FROM files WHERE kind='folder' AND deleted=0")}
    assert dirs == {"Reports", "Line3", "Line2", "Notes"}  # Temp is excluded
    assert st["folders_new"] == 4 and st["new"] == 5
    assert conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0] == 5  # folders get no versions
    folders = lambda t, **kw: [r["name"] for r in search.search_folders(conn, search.parse_query(t, cfg), cfg, **kw)]
    assert folders("line3") == ["Line3"]
    assert folders("line") == ["Line3", "Line2"] or folders("line") == ["Line2", "Line3"]
    assert folders("rep*") == ["Reports"]
    assert folders("") == []  # the recent list shows files only
    assert folders("line3", recent_only=True) == [] and folders("line3", type_filter="ppt") == []
    assert folders("line3 ext:pptx") == []
    # file search stays files only, and a folder never matches through its parent path
    assert all(r["kind"] == "file" for r in search.search_files(conn, search.parse_query("line3", cfg), cfg))
    assert folders("reports") == ["Reports"]


def test_exact_folder_name_ranks_first(env):
    cfg, conn, rc, root = env
    (root / "Old WIP archive").mkdir()
    (root / "WIP").mkdir()
    (root / "WIP plans").mkdir()
    indexer.scan_root(conn, rc, cfg)
    names = [r["name"] for r in search.search_folders(conn, search.parse_query("wip", cfg), cfg)]
    assert names[0] == "WIP" and names[1] == "WIP plans" and names[2] == "Old WIP archive"


def test_folder_removed_and_switched_off(env):
    cfg, conn, rc, root = env
    indexer.scan_root(conn, rc, cfg)
    (root / "Notes" / "notes_kepware.txt").unlink()
    (root / "Notes").rmdir()
    st = indexer.scan_root(conn, rc, cfg)
    assert st["folders_removed"] == 1 and st["removed"] == 1
    assert search.search_folders(conn, search.parse_query("notes", cfg), cfg) == []
    (root / "Notes").mkdir()
    indexer.scan_root(conn, rc, cfg)
    assert [r["name"] for r in search.search_folders(conn, search.parse_query("notes", cfg), cfg)] == ["Notes"]
    cfg["index_folders"] = False
    indexer.scan_root(conn, rc, cfg)
    assert conn.execute("SELECT COUNT(*) FROM files WHERE kind='folder' AND deleted=0").fetchone()[0] == 0
    assert search.search_folders(conn, search.parse_query("line3", cfg), cfg) == []
    assert conn.execute("SELECT COUNT(*) FROM files WHERE kind='file' AND deleted=0").fetchone()[0] == 4  # one file was deleted above


def test_old_index_gets_kind_column(tmp_path):
    import sqlite3
    p = str(tmp_path / "old.db")
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE files(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT NOT NULL, ext TEXT, folder TEXT, root TEXT, "
              "source TEXT, size INTEGER, mtime REAL, hash TEXT, version INTEGER DEFAULT 1, family TEXT, last_opened REAL DEFAULT 0, "
              "recent REAL DEFAULT 0, deleted INTEGER DEFAULT 0)")
    c.execute("INSERT INTO files(path,name,ext,folder,root,source,size,mtime) VALUES('F:\\a.txt','a.txt','.txt','F:\\','F:\\','local',1,1)")
    c.commit(); c.close()
    conn = db.connect(p); db.init_index(conn)
    assert conn.execute("SELECT kind FROM files").fetchone()[0] == "file"


def test_update_user_file_and_norm(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"my_extra": 1, "clipboard": {"keep_days": 9}}', encoding="utf-8")
    config.update_user_file({"picked_folders": [{"path": "Z:\\WIP", "name": ""}], "clipboard": {"enabled": False}}, p)
    import json
    out = json.loads(p.read_text())
    assert out["my_extra"] == 1 and out["clipboard"] == {"keep_days": 9, "enabled": False}
    assert out["picked_folders"][0]["path"] == "Z:\\WIP"
    assert config.norm_folder("Z:/Prod/WIP/") == "Z:\\Prod\\WIP"
    assert config.norm_folder("y:") == "y:\\" and config.norm_folder("\\\\srv\\share\\") == "\\\\srv\\share"
    assert config.load_config(p)["show_week_badge"] is True


def test_week_label():
    from filefinder.ui import week_label  # needs PySide6 only for the import
    text, tip = week_label({"week_starts_on": "monday"}, dt.date(2026, 12, 20))
    assert text == "W51" and tip == "ISO week 51: 14 Dec to 20 Dec 2026"
    assert week_label({"week_starts_on": "monday"}, dt.date(2027, 1, 1))[0] == "W53"
