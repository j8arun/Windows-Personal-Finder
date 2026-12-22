"""0.1.7 look: keycaps, drive tags, menus, file sheets and the bundled fonts."""
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRect
from PySide6.QtGui import QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from filefinder import look


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_parse_keys():
    assert look.parse_keys("Ctrl+D") == ["Ctrl", "D"]
    assert look.parse_keys("Ctrl+Enter") == ["Ctrl", "enter"]
    assert look.parse_keys("Del") == ["Del"]
    assert look.parse_keys("Z:\\Production\\WIP") is None
    assert look.parse_keys("Shared Planning") is None


def test_bundled_fonts_load(qapp):
    fams = look.load_fonts()
    assert look.SANS in fams and look.MONO in fams
    assert look.mono_family() == look.MONO
    assert look.medium(QFont(look.SANS)).weight() == QFont.Medium


def test_file_colours():
    t = look.LIGHT
    assert look.file_colour(t, ".pptx") == t["pptx"] and look.file_colour(t, ".xlsm") == t["xlsx"]
    assert look.file_colour(t, ".csv") == t["csv"] and look.file_colour(t, ".docx") == t["docx"]
    assert look.file_colour(t, ".pdf") == t["pdf"] and look.file_colour(t, ".txt") == t["txt"]


def test_no_blue_left_in_palettes():
    for t in (look.LIGHT, look.DARK):
        for key in ("pri", "accent", "mark", "ring", "win", "chrome", "raised"):
            c = t[key].lstrip("#")
            r, g, b = int(c[:2], 16), int(c[2:4], 16), int(c[4:], 16)
            assert not (b > r + 30 and b > g + 30), (t["name"], key)


def test_caps_and_icons_draw(qapp):
    img = QImage(200, 40, QImage.Format_ARGB32); img.fill(0)
    p = QPainter(img)
    caps = look.Caps(QFont(look.MONO, 8))
    w = caps.draw(p, 2, 20, ["Ctrl", "enter"], look.LIGHT)
    look.draw_icon(p, "folder", "#737373", QRect(150, 10, 18, 18))
    look.draw_svg(p, look.sheet_svg(look.LIGHT, "#c4502a"), QRect(175, 8, 20, 24))
    p.end()
    assert w == caps.width(["Ctrl", "enter"]) > 30
    assert img.pixelColor(152, 20).alpha() > 0 or img.pixelColor(159, 13).alpha() > 0


def test_cap_button_and_tag(qapp):
    b = look.CapButton("Copy path", ["Ctrl", "C"], None, "ghost", look.DARK)
    wide = b.sizeHint().width()
    b.setText("Copy")
    assert b.text() == "Copy" and b.sizeHint().width() < wide
    tag = look.DriveTag("F:", False, look.LIGHT)
    w0 = tag.sizeHint().width(); tag.set_live(True)
    assert tag.sizeHint().width() > w0 and tag.text() == "F:"


def test_menu_keycaps_render(qapp):
    from PySide6.QtWidgets import QMenu
    m = look.style_menu(QMenu(), look.LIGHT, QFont(look.SANS, 10))
    m.addAction("Copy path\tCtrl+C")
    sub = m.addMenu("Month"); sub.addAction("January")
    m.addSeparator(); m.addAction("WIP\tZ:\\Production\\WIP")
    m.popup(m.mapToGlobal(m.pos()))
    QApplication.processEvents()
    assert sub.style() is m.style()
    assert m.sizeHint().height() >= 3 * 32
    img = m.grab().toImage()
    assert img.width() > 160
    m.hide()
