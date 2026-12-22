"""Offscreen smoke test of the window: real Qt widgets, no screen needed."""
import os
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from filefinder import config, db, indexer
from filefinder.notes import NotesStore
from filefinder.ui import ClipboardWatcher, FinderWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait(app, win, ms=400):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)


@pytest.fixture()
def win(qapp, tmp_path):
    local = tmp_path / "F"; net = tmp_path / "Z"
    for d in (local / "Reports", net / "Production"):
        d.mkdir(parents=True)
    for i in range(30):
        (local / "Reports" / f"WIP_Report_{i:02d}.txt").write_text(f"line {i} kepware")
    (net / "Production" / "WIP_Summary.txt").write_text("net")
    (net / "Production" / "Other.txt").write_text("net")
    cfg = config.load_config(tmp_path / "config.json")
    cfg["index_db"] = str(tmp_path / "index.db"); cfg["notes_db"] = str(tmp_path / "notes.db")
    cfg["file_types"] = [".txt"]; cfg["exclude"] = []
    cfg["folders"] = [{"path": str(local), "source": "local", "read_text": True}, {"path": str(net), "source": "network", "read_text": False}]
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    for rc in cfg["folders"]:
        indexer.scan_root(conn, rc, cfg)
    notes = NotesStore(cfg["notes_db"], cfg)
    notes.add("host 10.20.4.15", title="IoT broker", tags="iot")
    notes.add("hunter2", title="IoT gateway login", tags="iot", secret=True)
    watcher = ClipboardWatcher(notes, cfg)
    w = FinderWindow(cfg, conn, notes, watcher)
    w.show_finder()
    wait(qapp, w)
    yield w
    w.hide()


def type_text(w, text):
    QTest.keyClicks(w.edit, text)


def test_empty_shows_recent(qapp, win):
    assert win.cols[0].list.count() > 0 and win.cols[1].list.count() > 0
    assert win.cols[0].list.item(win.cols[0].list.count() - 1).data(Qt.UserRole)["type"] == "more"  # 30 files, cap 12


def test_typing_filters_and_columns(qapp, win):
    type_text(win, "wip")
    wait(qapp, win)
    assert win.cols[1].list.count() == 1  # only WIP_Summary on the network column
    assert win.cols[0].list.count() == 13  # 12 + more row
    win.edit.clear(); type_text(win, "iot")
    wait(qapp, win)
    assert win.full[2] and len(win.full[2]) == 2 and not win.full[0]


def test_wildcard(qapp, win):
    type_text(win, "WIP_Report_0?.txt")
    wait(qapp, win)
    assert len(win.full[0]) == 10 and not win.full[1]


def test_keyboard_navigation(qapp, win):
    type_text(win, "wip"); wait(qapp, win)
    c = win.cols[0]
    assert c.list.currentRow() == 0
    QTest.keyClick(win.edit, Qt.Key_Down); assert c.list.currentRow() == 1
    QTest.keyClick(win.edit, Qt.Key_PageDown); assert c.list.currentRow() == 9
    QTest.keyClick(win.edit, Qt.Key_End); assert c.list.currentRow() == c.list.count() - 1
    QTest.keyClick(win.edit, Qt.Key_Home); assert c.list.currentRow() == 0
    QTest.keyClick(win.edit, Qt.Key_Tab); assert win.cur == 1 and win.cols[1].list.currentRow() == 0
    QTest.keyClick(win.edit, Qt.Key_Backtab); assert win.cur == 0
    QTest.keyClick(win.edit, Qt.Key_2, Qt.ControlModifier); assert win.cur == 1


def test_expand_and_collapse(qapp, win):
    type_text(win, "wip"); wait(qapp, win)
    QTest.keyClick(win.edit, Qt.Key_End)  # the "+ more" row
    QTest.keyClick(win.edit, Qt.Key_Return)
    assert win.expanded == 0 and win.cols[0].list.count() == 30
    assert not win.cols[1].list.isVisible() or win.cols[1].big.isVisibleTo(win)
    QTest.keyClick(win.edit, Qt.Key_Escape)
    assert win.expanded is None and win.edit.text() == "wip"
    QTest.keyClick(win.edit, Qt.Key_Escape)
    assert win.edit.text() == ""


def test_escape_hides(qapp, win):
    QTest.keyClick(win.edit, Qt.Key_Escape)
    assert not win.isVisible()


def test_save_note_flow(qapp, win):
    type_text(win, "router admin 192.168.0.1")
    QTest.keyClick(win.edit, Qt.Key_S, Qt.ControlModifier)
    assert win.panel.isVisible() and win.panel.body.toPlainText() == "router admin 192.168.0.1"
    win.panel.tags.setText("network router")
    QTest.keyClick(win.panel.title, Qt.Key_Return)
    wait(qapp, win)
    assert not win.panel.isVisible() and win.edit.text() == ""
    assert win.notes.search("router", win.cfg)[0]["tags"] == "network router"


def test_secret_reveal_and_copy(qapp, win):
    type_text(win, "gateway"); wait(qapp, win)
    win.set_col(2); wait(qapp, win, 50)
    e = win.entry()
    assert e["kind"] == "secret"
    QTest.keyClick(win.edit, Qt.Key_R, Qt.ControlModifier)
    assert win.entry()["revealed"] == "hunter2"
    QTest.keyClick(win.edit, Qt.Key_R, Qt.ControlModifier)
    assert win.entry()["revealed"] is None
    QTest.keyClick(win.edit, Qt.Key_Return)
    assert QApplication.clipboard().text() == "hunter2"


def test_delete_note_needs_two_presses(qapp, win):
    type_text(win, "broker"); wait(qapp, win)
    win.set_col(2)
    QTest.keyClick(win.edit, Qt.Key_Delete)
    assert len(win.notes.search("broker", win.cfg)) == 1
    QTest.keyClick(win.edit, Qt.Key_Delete); wait(qapp, win)
    assert win.notes.search("broker", win.cfg) == []


def test_date_menu_token_and_mode(qapp, win):
    win.insert_token("q3"); wait(qapp, win)
    assert "q3" in win.edit.text()
    win.insert_token("m:nov")
    assert win.edit.text().split() == ["m:nov"]
    win.clear_date()
    assert win.edit.text() == ""
    QTest.keyClick(win.edit, Qt.Key_8, Qt.AltModifier); wait(qapp, win)
    assert win.mode == "notes" and win.expanded == 2


def test_clipboard_capture(qapp, win):
    win.watcher._read_calls = 0
    win.watcher.cb.setText("copied from somewhere else")
    wait(qapp, win, 700)
    assert any("copied from somewhere" in (r["title"] or "") for r in win.notes.search("copied", win.cfg, kinds=("clip",)))
    win.watcher.suppress(2)
    win.watcher.cb.setText("suppressed text value")
    wait(qapp, win, 500)
    assert win.notes.search("suppressed", win.cfg, kinds=("clip",)) == []


def test_save_panel_keys(qapp, win):
    type_text(win, "temp text")
    QTest.keyClick(win.edit, Qt.Key_S, Qt.ControlModifier)
    QTest.keyClick(win.panel.title, Qt.Key_Escape)
    assert not win.panel.isVisible()
    QTest.keyClick(win.edit, Qt.Key_S, Qt.ControlModifier)
    win.panel.body.setFocus()
    QTest.keyClick(win.panel.body, Qt.Key_S, Qt.ControlModifier)
    wait(qapp, win)
    assert not win.panel.isVisible() and win.notes.search("temp", win.cfg)


def test_hidden_column_is_skipped(qapp, tmp_path):
    cfg = config.load_config(tmp_path / "config.json")
    cfg["index_db"] = str(tmp_path / "i.db"); cfg["notes_db"] = str(tmp_path / "n.db")
    cfg["file_types"] = [".txt"]; cfg["exclude"] = []; cfg["folders"] = []
    cfg["columns"] = {"local": True, "network": False, "notes": True}
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    notes = NotesStore(cfg["notes_db"], cfg)
    notes.add("some text", title="a note", tags="x")
    w = FinderWindow(cfg, conn, notes, ClipboardWatcher(notes, cfg))
    w.show_finder(); wait(qapp, w)
    assert w.cols[1].isHidden() and not w.cols[0].isHidden()
    w.set_col(1); assert w.cur != 1
    w.step_col(1); assert w.cur == 2
    w.step_col(1); assert w.cur in (0, 2) and w.cur != 1
    w.hide()


# ---- 0.1.4: folders in results, picked folders, week badge
def test_folder_rows_show_first_and_open(qapp, win, monkeypatch):
    opened = []
    monkeypatch.setattr("filefinder.winutil.open_path", lambda p: opened.append(p))
    type_text(win, "reports"); wait(qapp, win)
    first = win.cols[0].list.item(0).data(Qt.UserRole)
    assert first["type"] == "folder" and first["name"] == "Reports"
    assert win.btns["open"].text().startswith("Open in Explorer") and not win.btns["versions"].isVisibleTo(win)
    QTest.keyClick(win.edit, Qt.Key_Return)
    assert opened == [first["path"]] and not win.isVisible()


def test_recent_list_has_no_folders(qapp, win):
    assert all(win.cols[0].list.item(i).data(Qt.UserRole)["type"] != "folder" for i in range(win.cols[0].list.count()))


def test_folder_rows_capped(qapp, tmp_path):
    cfg = config.load_config(tmp_path / "config.json")
    cfg["index_db"] = str(tmp_path / "i.db"); cfg["notes_db"] = str(tmp_path / "n.db")
    cfg["file_types"] = [".txt"]; cfg["exclude"] = []
    local = tmp_path / "F"
    for i in range(6):
        (local / f"WIP {i}").mkdir(parents=True)
        (local / f"WIP {i}" / f"wip_{i}.txt").write_text("x")
    cfg["folders"] = [{"path": str(local), "source": "local", "read_text": False}]
    conn = db.connect(cfg["index_db"]); db.init_index(conn)
    indexer.scan_root(conn, cfg["folders"][0], cfg)
    notes = NotesStore(cfg["notes_db"], cfg)
    w = FinderWindow(cfg, conn, notes, ClipboardWatcher(notes, cfg))
    w.show_finder(); QTest.keyClicks(w.edit, "wip"); wait(qapp, w)
    kinds = [w.cols[0].list.item(i).data(Qt.UserRole)["type"] for i in range(w.cols[0].list.count())]
    assert kinds[:3] == ["folder"] * 3 and kinds.count("folder") == 3 and kinds[-1] == "more"
    w.expand(0)
    kinds = [w.cols[0].list.item(i).data(Qt.UserRole)["type"] for i in range(w.cols[0].list.count())]
    assert kinds.count("folder") == 6 and kinds.count("file") == 6
    w.hide()


def test_pick_folder_with_ctrl_d_and_open_from_list(qapp, win, monkeypatch):
    import json
    opened = []
    monkeypatch.setattr("filefinder.winutil.open_path", lambda p: opened.append(p))
    type_text(win, "WIP_Summary"); wait(qapp, win)
    win.set_col(1)
    e = win.entry()
    assert e["type"] == "file"
    QTest.keyClick(win.edit, Qt.Key_D, Qt.ControlModifier)
    saved = json.loads((Path(win.cfg["_dir"]) / "config.json").read_text())["picked_folders"]
    assert [f["path"] for f in saved] == [e["folder"]] and win.is_picked(e["folder"])
    assert win.btns["pick"].text().startswith("Unpick")
    m = win.build_picked_menu()
    folder_actions = [a for a in m.actions() if a.toolTip() == e["folder"]]
    assert len(folder_actions) == 1 and folder_actions[0].text().startswith("Production\t")
    folder_actions[0].trigger()
    assert opened == [e["folder"]]
    win.show_finder(); wait(qapp, win)
    type_text(win, "WIP_Summary"); wait(qapp, win); win.set_col(1)
    QTest.keyClick(win.edit, Qt.Key_D, Qt.ControlModifier)
    assert json.loads((Path(win.cfg["_dir"]) / "config.json").read_text())["picked_folders"] == []


def test_picked_menu_empty_and_network_paths(qapp, win):
    win.cfg["picked_folders"] = []
    texts = [a.text() for a in win.build_picked_menu().actions()]
    assert "No picked folders yet" in texts and "Manage picked folders…" in texts
    win.cfg["picked_folders"] = [{"path": "Z:/Production/WIP/", "name": "WIP share"}, "\\\\server\\share"]
    items = win.picked()
    assert [f["path"] for f in items] == ["Z:\\Production\\WIP", "\\\\server\\share"]
    texts = [a.text().split("\t")[0] for a in win.build_picked_menu().actions()]
    assert "WIP share" in texts and "share" in texts
    assert win._is_network("\\\\server\\share")


def test_picked_settings_request(qapp, win):
    got = []
    win.settings_requested.connect(lambda: got.append(win.settings_tab))
    win.open_picked_settings()
    assert got == ["Picked folders"]


def test_week_badge(qapp, win):
    import re as _re
    assert _re.fullmatch(r"W\d{1,2}", win.week.text()) and win.week.isVisibleTo(win)
    assert "to" in win.week.toolTip()


def test_right_click_menu_on_folder(qapp, win, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMenu
    type_text(win, "reports"); wait(qapp, win)
    c = win.cols[0]
    seen = []

    def grab():
        m = QApplication.activePopupWidget()
        if isinstance(m, QMenu):
            seen.extend(a.text().split("\t")[0] for a in m.actions() if a.text())
            m.close()
    QTimer.singleShot(150, grab)
    win._context_menu(c, c.list.visualItemRect(c.list.item(0)).center())
    assert "Open in Explorer" in seen and any(t.startswith("Add this folder to picked folders") for t in seen)


def test_017_bottom_bar_fits_and_live_tags(qapp, win):
    """0.1.7: the bottom bar never widens the window; live drives get a green dot."""
    win.set_live(["F: (USN)"])
    win.set_index_status("184,220 files, 9,430 folders · scanned 20 Dec 19:15")
    wait(qapp, win, 300)
    assert win.card.width() <= win.cfg["window"]["width"] + 2
    assert win.live_box.isVisibleTo(win) or win.btns["open"].compact
    assert win.week.text().startswith("W")
    assert win.cols[0].tags and not win.cols[1].tags[0].live  # network drives never get the live dot
    win.set_live([])
    assert not win.live_box.isVisibleTo(win)


def test_017_menus_use_keycaps_style(qapp, win):
    from filefinder.look import MenuStyle
    m = win.build_picked_menu()
    assert isinstance(m.style(), MenuStyle)
    assert win.date_menu.style() is not None and isinstance(win.date_menu.style(), MenuStyle)
