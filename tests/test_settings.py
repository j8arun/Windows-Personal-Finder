"""Settings dialog: values round-trip into config.json and bad input is refused."""
import json
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from filefinder import config
from filefinder.settings_ui import SettingsDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def make(tmp_path, user=None):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(user or {}))
    cfg = config.load_config(p)
    return SettingsDialog(cfg, p), p


def test_round_trip_keeps_unknown_keys(qapp, tmp_path):
    d, p = make(tmp_path, {"my_extra": 5, "folders": [{"path": "F:\\", "source": "local", "schedule": "daily 19:15"}]})
    d.col_net.setChecked(False)
    d.theme.setCurrentText("dark")
    d.font_size.setValue(12)
    d._add_row("Z:\\", "network", "weekly fri 19:30", False, True)
    d._save()
    out = json.loads(p.read_text())
    assert out["my_extra"] == 5
    assert out["columns"] == {"local": True, "network": False, "notes": True}
    assert out["theme"] == "dark" and out["font_size"] == 12
    assert [f["path"] for f in out["folders"]] == ["F:\\", "Z:\\"]
    assert out["folders"][1]["source"] == "network" and out["folders"][1]["read_text"] is False
    again = config.load_config(p)
    assert again["columns"]["network"] is False


def test_bad_schedule_and_no_columns_refused(qapp, tmp_path):
    d, p = make(tmp_path)
    d._add_row("Q:\\", "local", "whenever", True, True)
    with pytest.raises(ValueError):
        d.collect()
    d._remove_folder() if False else d.table.removeRow(d.table.rowCount() - 1)
    d.col_local.setChecked(False); d.col_net.setChecked(False); d.col_notes.setChecked(False)
    with pytest.raises(ValueError):
        d.collect()
    d._save()
    assert d.msg.text()


def test_font_default_plex(qapp, tmp_path):
    d, p = make(tmp_path)
    assert config.load_config(p)["font"] == "IBM Plex Sans"


def test_old_calibri_moves_to_plex_once(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"font": "Calibri", "config_version": 2, "theme": "dark"}))
    assert config.load_config(p)["font"] == "IBM Plex Sans"
    assert json.loads(p.read_text())["config_version"] == config.CONFIG_VERSION
    # Calibri picked again in Settings after the move is kept
    config.update_user_file({"font": "Calibri"}, p)
    assert config.load_config(p)["font"] == "Calibri"
    # another font chosen before 0.1.7 is left alone
    p.write_text(json.dumps({"font": "Segoe UI", "config_version": 2}))
    assert config.load_config(p)["font"] == "Segoe UI"


def test_picked_folders_and_new_options_round_trip(qapp, tmp_path):
    d, p = make(tmp_path, {"picked_folders": [{"path": "Z:\\Production\\WIP", "name": "WIP"}]})
    assert d.picked.rowCount() == 1 and d.picked.item(0, 1).text() == "Z:\\Production\\WIP"
    d._pick_row("Y:/Quality/Audits/", "")
    d._pick_row("z:\\production\\wip", "duplicate")  # same folder again is dropped
    d._pick_row("", "")  # empty row is ignored
    d.picked.setCurrentCell(1, 1); d._pick_move(-1)
    d.week_badge.setChecked(False); d.index_folders.setChecked(False); d.folder_rows.setValue(5)
    d._save()
    out = json.loads(p.read_text())
    assert out["picked_folders"] == [{"path": "Y:\\Quality\\Audits", "name": ""}, {"path": "Z:\\Production\\WIP", "name": "WIP"}]
    assert out["show_week_badge"] is False and out["index_folders"] is False and out["folder_rows"] == 5


def test_opens_on_named_tab(qapp, tmp_path):
    p = tmp_path / "config.json"; p.write_text("{}")
    d = SettingsDialog(config.load_config(p), p, tab="Picked folders")
    assert d.tabs.tabText(d.tabs.currentIndex()) == "Picked folders"


def test_watch_switches_and_single_shortcut(qapp, tmp_path):
    d, p = make(tmp_path, {"hotkey": "alt+space", "hotkey_fallback": "ctrl+alt+space", "folders": [
        {"path": "F:\\", "source": "local", "schedule": "daily 19:15"},
        {"path": "Z:\\", "source": "network", "schedule": "weekly fri 19:30", "watch": True}]})
    assert d.hotkey.text() == "win+1"
    watch_f = d.table.cellWidget(0, 5).findChild(type(d.watch_on))
    watch_z = d.table.cellWidget(1, 5).findChild(type(d.watch_on))
    assert watch_f.isChecked() and watch_f.isEnabled()
    assert not watch_z.isChecked() and not watch_z.isEnabled()  # network drives are never watched
    d.table.cellWidget(0, 2).setCurrentText("network")
    assert not watch_f.isChecked()
    d.table.cellWidget(0, 2).setCurrentText("local")
    assert watch_f.isChecked()  # back on as it was
    watch_f.setChecked(False)
    d.watch_on.setChecked(False)
    d.hotkey.setText("win+2")
    d._save()
    out = json.loads(p.read_text())
    assert out["folders"][0]["watch"] is False and out["folders"][1]["watch"] is False
    assert out["watch_changes"] is False and out["hotkey"] == "win+2" and "hotkey_fallback" not in out
    d.hotkey.setText("")
    with pytest.raises(ValueError):
        d.collect()
