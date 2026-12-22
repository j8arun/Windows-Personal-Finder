"""The 0.1.7 look: colours, line icons, file sheets, keycaps, drive tags and menus.

Quiet grey surfaces, one amber highlighter band on the matched text, colour only on the
folded corner of each file sheet, drive letters as small tags with a green dot when the
drive is watched live. Design pass made with unslop by @heydamir (CC BY 4.0).
Line icons are from Lucide (ISC licence). Fonts: IBM Plex Sans and Mono (SIL OFL), in fonts/.
"""
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QMenu, QProxyStyle, QSizePolicy, QStyle, QStyleFactory, QStyleOptionMenuItem, QWidget

log = logging.getLogger("look")

# ---------------------------------------------------------------- colours
# Solid colours (the mockup's see-through lines and bands, worked out on their background),
# because QPainter and Qt style sheets are happier with plain hex.
LIGHT = dict(
    name="light",
    win="#ffffff", chrome="#fafafa", raised="#f4f4f5", pop="#ffffff",
    line="#ebebeb", line2="#dcdcdc",
    t1="#171717", t2="#525252", t3="#737373",
    mark="#fbe5bf", accent="#b46a00", ring="#f3dfc2", live="#16a34a",
    pri="#171717", prihover="#2e2e2e", prifg="#ffffff", pricap="#3d3d3d",
    pptx="#c4502a", xlsx="#1e7a46", csv="#2f7d6f", docx="#2b5fb8", pdf="#c03a36", txt="#8a8a8f",
    danger="#c03a36",
)
DARK = dict(
    name="dark",
    win="#141415", chrome="#0f0f10", raised="#232325", pop="#1c1c1e",
    line="#252526", line2="#323233",
    t1="#ededed", t2="#a1a1a6", t3="#85858b",
    mark="#493a1e", accent="#f0b23c", ring="#3c3019", live="#4cc38a",
    pri="#ededed", prihover="#d6d6d6", prifg="#141415", pricap="#d3d3d3",
    pptx="#e8835c", xlsx="#5cc28a", csv="#5cb8a6", docx="#78a2e8", pdf="#e87a76", txt="#8e8e94",
    danger="#e87a76",
)
# names that older code (and the Settings page before 0.1.7) used, kept so nothing breaks
for _t in (LIGHT, DARK):
    _t.update(bg=_t["chrome"], surface=_t["win"], surface2=_t["raised"], fg=_t["t1"], muted=_t["t3"], field=_t["win"],
              btn=_t["pri"], btnhover=_t["prihover"], selsoft=_t["raised"], group=_t["win"], sel=_t["raised"],
              local=_t["t3"], net=_t["t3"], ppt=_t["pptx"], xls=_t["xlsx"], doc=_t["docx"], key=_t["accent"])


def file_colour(t, ext: str) -> str:
    ext = (ext or "").lower()
    if ext.startswith(".ppt"):
        return t["pptx"]
    if ext == ".csv":
        return t["csv"]
    if ext.startswith(".xl"):
        return t["xlsx"]
    if ext.startswith(".doc"):
        return t["docx"]
    if ext == ".pdf":
        return t["pdf"]
    return t["txt"]


# ---------------------------------------------------------------- fonts
SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"
_loaded = {"done": False, "families": set()}


def font_dirs():
    here = Path(__file__).resolve().parent
    dirs = [here.parent / "fonts"]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        dirs.insert(0, Path(base) / "fonts")
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "fonts")
    return dirs


def load_fonts():
    """Adds the bundled IBM Plex fonts for this run only. Nothing is installed in Windows."""
    if _loaded["done"]:
        return _loaded["families"]
    _loaded["done"] = True
    for d in font_dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.ttf")):
            fid = QFontDatabase.addApplicationFont(str(f))
            if fid >= 0:
                _loaded["families"].update(QFontDatabase.applicationFontFamilies(fid))
            else:
                log.warning("could not load font %s", f)
        if _loaded["families"]:
            break
    return _loaded["families"]


def has_family(name: str) -> bool:
    return name in QFontDatabase.families()


def mono_family() -> str:
    """Paths, dates and keycaps: IBM Plex Mono when bundled, else Consolas (on every Windows PC)."""
    load_fonts()
    return MONO if has_family(MONO) else "Consolas"


def medium(f: QFont) -> QFont:
    """Medium weight where the family has it (Plex); a bold face otherwise reads too heavy, so DemiBold."""
    f = QFont(f)
    styles = [s.lower() for s in QFontDatabase.styles(f.family())]
    f.setWeight(QFont.Medium if any("medium" in s for s in styles) else QFont.DemiBold)
    return f


def sized(f: QFont, pt: float, family: str = None) -> QFont:
    g = QFont(f)
    if family:
        g.setFamily(family)
    g.setPointSizeF(max(6.5, pt))
    return g


# ---------------------------------------------------------------- icons (Lucide, ISC licence)
ICONS = {
    "search": '<path d="m21 21-4.34-4.34"/><circle cx="11" cy="11" r="8"/>',
    "settings": '<path d="M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915"/><circle cx="12" cy="12" r="3"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "chevron-up": '<path d="m18 15-6-6-6 6"/>',
    "chevron-right": '<path d="m9 18 6-6-6-6"/>',
    "arrow-left": '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    "folder": '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "note": '<path d="M21 9a2.4 2.4 0 0 0-.706-1.706l-3.588-3.588A2.4 2.4 0 0 0 15 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2z"/><path d="M15 3v5a1 1 0 0 0 1 1h5"/>',
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "clipboard": '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>',
    "pin": '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    "enter": '<path d="M20 4v7a4 4 0 0 1-4 4H4"/><path d="m9 10-5 5 5 5"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
}
_renderers = {}


def _renderer(svg: str):
    r = _renderers.get(svg)
    if r is None:
        from PySide6.QtSvg import QSvgRenderer
        r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        _renderers[svg] = r
    return r


def icon_svg(name: str, colour: str, stroke=1.5) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def sheet_svg(t, colour: str) -> str:
    """A file sheet: neutral page, the folded corner and the first text line in the file type's colour."""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 24">'
            f'<path d="M2.75 2.75a2 2 0 0 1 2-2h7.5l5 5v15.5a2 2 0 0 1-2 2H4.75a2 2 0 0 1-2-2z" fill="{t["win"]}" '
            f'stroke="{t["line2"]}" stroke-width="1.5" transform="translate(0 .5)"/>'
            f'<path d="M12.25 1.25v4.25a1 1 0 0 0 1 1h4.25z" fill="{colour}"/>'
            f'<rect x="5.5" y="14" width="9" height="1.5" rx=".75" fill="{colour}" fill-opacity=".9"/>'
            f'<rect x="5.5" y="17.5" width="6" height="1.5" rx=".75" fill="{t["line2"]}"/></svg>')


def draw_svg(p: QPainter, svg: str, rect):
    _renderer(svg).render(p, QRectF(rect))


def draw_icon(p: QPainter, name: str, colour: str, rect, stroke=1.5):
    draw_svg(p, icon_svg(name, colour, stroke), rect)


def icon_pixmap(name: str, colour: str, size: int, dpr: float = 2.0, stroke=1.5) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    draw_icon(p, name, colour, QRectF(0, 0, size, size), stroke)
    p.end()
    return pm


def icon_file(name: str, colour: str, size: int = 12) -> str:
    """A small PNG of a line icon, for style sheets (combo box and spin box arrows). Kept in the temp folder."""
    import tempfile
    d = Path(tempfile.gettempdir()) / "filefinder-icons"
    d.mkdir(exist_ok=True)
    f = d / f"{name}-{colour.lstrip('#')}-{size}.png"
    if not f.exists():
        icon_pixmap(name, colour, size, dpr=3.0, stroke=2).save(str(f))
    return f.as_posix()


def icon(name: str, colour: str, size: int = 16):
    from PySide6.QtGui import QIcon
    return QIcon(icon_pixmap(name, colour, size))


# ---------------------------------------------------------------- keycaps
KEY_NAMES = {"enter": "enter", "return": "enter", "⏎": "enter", "↵": "enter", "control": "Ctrl", "ctrl": "Ctrl",
             "shift": "Shift", "alt": "Alt", "del": "Del", "delete": "Del", "esc": "Esc", "escape": "Esc",
             "win": "Win", "tab": "Tab", "space": "Space", "home": "Home", "end": "End"}


def parse_keys(text: str):
    """'Ctrl+Enter' -> ['Ctrl', 'enter']. None when the text is not a shortcut (like a folder path)."""
    text = (text or "").strip()
    if not text or len(text) > 24 or "\\" in text or "/" in text or " " in text.strip():
        return None
    out = []
    for part in text.split("+"):
        part = part.strip()
        if not part:
            return None
        low = part.lower()
        if low in KEY_NAMES:
            out.append(KEY_NAMES[low])
        elif len(part) == 1 or (low.startswith("f") and low[1:].isdigit()) or low in ("pgup", "pgdn"):
            out.append(part.upper() if len(part) == 1 else part)
        else:
            return None
    return out


class Caps:
    """Draws shortcuts as small keys: Ctrl S. Used by buttons, menus and result rows."""

    def __init__(self, font: QFont):
        self.font = QFont(font)
        self.fm = QFontMetrics(self.font)
        self.h = max(16, self.fm.height() + 3)
        self.gap = 2

    def _w(self, key):
        if key == "enter":
            return max(self.h, 18)
        return max(18, self.fm.horizontalAdvance(key) + 8)

    def width(self, keys) -> int:
        if not keys:
            return 0
        return sum(self._w(k) for k in keys) + self.gap * (len(keys) - 1)

    def draw(self, p: QPainter, x: int, cy: int, keys, t, on_primary=False) -> int:
        """Draws the keys with their left edge at x, centred on cy. Returns the width used."""
        if not keys:
            return 0
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font)
        y = int(cy - self.h / 2)
        x0 = x
        for k in keys:
            w = self._w(k)
            r = QRectF(x + 0.5, y + 0.5, w - 1, self.h - 1)
            if on_primary:
                p.setPen(Qt.NoPen); p.setBrush(QColor(t["pricap"]))
                p.drawRoundedRect(r, 4, 4)
                fg = t["prifg"]
            else:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(t["line2"]), 1)); p.drawRoundedRect(r, 4, 4)
                p.setPen(QPen(QColor(t["line"]), 1))
                p.drawLine(int(x + 3), y + self.h - 2, int(x + w - 3), y + self.h - 2)
                fg = t["t2"]
            if k == "enter":
                s = self.h - 7
                draw_icon(p, "enter", fg, QRectF(x + (w - s) / 2, y + (self.h - s) / 2, s, s), stroke=2)
            else:
                p.setPen(QColor(fg))
                p.drawText(QRect(x, y, w, self.h), Qt.AlignCenter, k)
            x += w + self.gap
        p.restore()
        return x - x0 - self.gap


# ---------------------------------------------------------------- small widgets
class CapButton(QAbstractButton):
    """A button that shows a label, an optional line icon and its shortcut as keycaps.
    kind: 'primary' (Send), 'ghost' (bottom bar actions), 'boxed' (Folders), 'icon' (gear)."""

    def __init__(self, text="", keys=None, icon_name=None, kind="ghost", t=None, parent=None):
        super().__init__(parent)
        self.t = t or LIGHT
        self.kind = kind
        self.keys = list(keys or [])
        self.compact = False  # True hides the keycaps when the bottom bar is short of space
        self.icon_name = icon_name
        self.caps = Caps(sized(self.font(), 8.25, mono_family()))
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def setText(self, text):
        super().setText(text)
        self.updateGeometry(); self.update()

    def set_compact(self, on):
        if bool(on) != self.compact:
            self.compact = bool(on); self.updateGeometry(); self.update()

    def _keys(self):
        return [] if self.compact else self.keys

    def set_keys(self, keys):
        self.keys = list(keys or []); self.updateGeometry(); self.update()

    def setFont(self, f):  # keeps the keycaps in step with the button's text size
        super().setFont(f)
        self.caps = Caps(sized(f, max(7.5, f.pointSizeF() * 0.75), mono_family()))
        self.updateGeometry()

    def _metrics(self):
        f = medium(self.font()) if self.kind == "primary" else self.font()
        return f, QFontMetrics(f)

    def sizeHint(self):
        f, fm = self._metrics()
        if self.kind == "icon":
            return QSize(40, 40)
        pad = 16 if self.kind == "primary" else 8
        w = pad * 2
        if self.icon_name:
            w += 14 + (8 if self.text() else 0)
        if self.text():
            w += fm.horizontalAdvance(self.text())
        if self._keys():
            w += (8 if self.text() or self.icon_name else 0) + self.caps.width(self._keys())
        h = 40 if self.kind == "primary" else 32
        return QSize(w, h)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, ev):
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hover = self.underMouse() and self.isEnabled()
        down = self.isDown()
        if self.kind == "primary":
            p.setPen(Qt.NoPen); p.setBrush(QColor(t["prihover"] if hover and not down else t["pri"]))
            p.drawRoundedRect(r, 10, 10)
            fg = t["prifg"]
        elif self.kind == "icon":
            p.setPen(QPen(QColor(t["line"]), 1)); p.setBrush(QColor(t["line"] if down else t["raised"]))
            p.drawRoundedRect(r, 10, 10)
            fg = t["t1"] if hover else t["t2"]
        elif self.kind == "boxed":
            p.setPen(QPen(QColor(t["line2"]), 1))
            p.setBrush(QColor(t["raised"] if (hover or down) else (t["win"] if t["name"] == "light" else t["raised"])))
            p.drawRoundedRect(r, 8, 8)
            fg = t["t1"]
        else:
            if hover or down:
                p.setPen(Qt.NoPen); p.setBrush(QColor(t["line"] if down else t["raised"]))
                p.drawRoundedRect(r, 8, 8)
            fg = t["t1"] if hover else t["t2"]
        if not self.isEnabled():
            fg = t["t3"]
        cy = self.height() / 2
        if self.kind == "icon":
            s = 18
            draw_icon(p, self.icon_name or "settings", fg, QRectF((self.width() - s) / 2, cy - s / 2, s, s))
            p.end(); return
        f, fm = self._metrics()
        x = 16 if self.kind == "primary" else 8
        if self.icon_name:
            draw_icon(p, self.icon_name, t["t3"] if self.kind != "primary" else fg, QRectF(x, cy - 7, 14, 14))
            x += 14 + (8 if self.text() else 0)
        if self.text():
            p.setFont(f); p.setPen(QColor(fg))
            tw = fm.horizontalAdvance(self.text())
            p.drawText(QRect(int(x), 0, tw + 2, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
            x += tw + 8
        if self._keys():
            self.caps.draw(p, int(x), int(cy), self._keys(), t, on_primary=self.kind == "primary")
        p.end()


class DriveTag(QWidget):
    """A drive letter (F:) or the week (W51) in a small outlined tag; a green dot when the drive is live."""

    def __init__(self, text="", live=False, t=None, parent=None):
        super().__init__(parent)
        self.t = t or LIGHT
        self._text = text
        self.live = live
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._font = sized(self.font(), 8.25, mono_family())

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text; self.updateGeometry(); self.update()

    def set_live(self, on):
        if bool(on) != self.live:
            self.live = bool(on); self.updateGeometry(); self.update()

    def set_point_size(self, pt):
        self._font = sized(self._font, pt); self.updateGeometry()

    def sizeHint(self):
        fm = QFontMetrics(self._font)
        w = fm.horizontalAdvance(self._text) + 10 + (10 if self.live else 0)
        return QSize(w, max(18, fm.height() + 3))

    def minimumSizeHint(self):
        # a long folder name (not just F:) may shrink and end in …, so it never widens the window
        hint = self.sizeHint()
        return QSize(min(hint.width(), 40 + (10 if self.live else 0)), hint.height())

    def paintEvent(self, ev):
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.sizeHint().height()
        y = (self.height() - h) / 2
        p.setPen(QPen(QColor(t["line2"]), 1)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, y + 0.5, self.width() - 1, h - 1), 4, 4)
        x = 5
        if self.live:
            p.setPen(Qt.NoPen); p.setBrush(QColor(t["live"]))
            p.drawEllipse(QRectF(x, y + h / 2 - 3, 6, 6))
            x += 10
        p.setFont(self._font); p.setPen(QColor(t["t2"]))
        room = self.width() - int(x) - 4
        shown = QFontMetrics(self._font).elidedText(self._text, Qt.ElideMiddle, room)
        p.drawText(QRect(int(x), int(y), room + 2, int(h)), Qt.AlignVCenter | Qt.AlignLeft, shown)
        p.end()


# ---------------------------------------------------------------- menus
class MenuStyle(QProxyStyle):
    """Draws menus the 0.1.7 way: rounded panel, quiet grey hover, shortcuts as keycaps,
    folder paths (the text after a tab that is not a shortcut) in small grey mono."""

    def __init__(self, t, font: QFont):
        super().__init__(QStyleFactory.create("Fusion"))
        self.t = t
        self.font = QFont(font)
        self.caps = Caps(sized(font, max(7.5, font.pointSizeF() * 0.75), mono_family()))
        self.side = sized(font, max(7.5, font.pointSizeF() * 0.82), mono_family())

    def pixelMetric(self, m, opt=None, w=None):
        if m in (QStyle.PM_MenuPanelWidth,):
            return 1
        if m in (QStyle.PM_MenuHMargin, QStyle.PM_MenuVMargin):
            return 4
        if m == QStyle.PM_SmallIconSize:
            return 16
        return super().pixelMetric(m, opt, w)

    def drawPrimitive(self, el, opt, p, w=None):
        if el == QStyle.PE_PanelMenu:
            t = self.t
            p.save(); p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(t["line2"]), 1)); p.setBrush(QColor(t["pop"]))
            p.drawRoundedRect(QRectF(opt.rect).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
            p.restore(); return
        if el == QStyle.PE_FrameMenu:
            return
        super().drawPrimitive(el, opt, p, w)

    def _split(self, text):
        label, _, side = (text or "").partition("\t")
        return label, side, parse_keys(side) if side else None

    def sizeFromContents(self, ct, opt, size, w=None):
        if ct == QStyle.CT_MenuItem and isinstance(opt, QStyleOptionMenuItem):
            if opt.menuItemType == QStyleOptionMenuItem.Separator:
                return QSize(size.width(), 9)
            label, side, keys = self._split(opt.text)
            fm = QFontMetrics(self.font)
            wdt = 8 + fm.horizontalAdvance(label) + 8
            if not opt.icon.isNull():
                wdt += 16 + 12
            if keys:
                wdt += 32 + self.caps.width(keys)
            elif side:
                wdt += 32 + min(340, QFontMetrics(self.side).horizontalAdvance(side))
            if opt.menuItemType == QStyleOptionMenuItem.SubMenu:
                wdt += 24
            return QSize(max(wdt, 160), 32)
        return super().sizeFromContents(ct, opt, size, w)

    def drawControl(self, el, opt, p, w=None):
        if el != QStyle.CE_MenuItem or not isinstance(opt, QStyleOptionMenuItem):
            return super().drawControl(el, opt, p, w)
        t = self.t
        r = opt.rect
        p.save(); p.setRenderHint(QPainter.Antialiasing)
        if opt.menuItemType == QStyleOptionMenuItem.Separator:
            p.setPen(QPen(QColor(t["line"]), 1))
            y = r.center().y()
            p.drawLine(r.left() + 8, y, r.right() - 8, y)
            p.restore(); return
        enabled = bool(opt.state & QStyle.State_Enabled)
        sel = bool(opt.state & QStyle.State_Selected) and enabled
        if sel:
            p.setPen(Qt.NoPen); p.setBrush(QColor(t["raised"]))
            p.drawRoundedRect(QRectF(r).adjusted(0, 0, 0, 0), 8, 8)
        label, side, keys = self._split(opt.text)
        x = r.left() + 8
        if not opt.icon.isNull():
            opt.icon.paint(p, QRect(x, r.center().y() - 8, 16, 16))
            x += 16 + 12
        right = r.right() - 8
        if opt.menuItemType == QStyleOptionMenuItem.SubMenu:
            draw_icon(p, "chevron-right", t["t3"], QRectF(right - 14, r.center().y() - 7, 14, 14))
            right -= 22
        if keys:
            cw = self.caps.width(keys)
            self.caps.draw(p, right - cw, r.center().y(), keys, t)
            right -= cw + 16
        elif side:
            fm2 = QFontMetrics(self.side)
            shown = fm2.elidedText(side, Qt.ElideMiddle, 340)
            sw = fm2.horizontalAdvance(shown)
            p.setFont(self.side); p.setPen(QColor(t["t3"]))
            p.drawText(QRect(right - sw, r.top(), sw + 1, r.height()), Qt.AlignVCenter | Qt.AlignRight, shown)
            right -= sw + 16
        p.setFont(self.font)
        p.setPen(QColor(t["t1"] if enabled else t["t3"]))
        fm = QFontMetrics(self.font)
        p.drawText(QRect(x, r.top(), max(10, right - x), r.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   fm.elidedText(label.replace("&&", "&"), Qt.ElideRight, max(10, right - x)))
        p.restore()


_menu_styles = []  # keeps the styles alive as long as the menus


def style_menu(menu: QMenu, t, font: QFont) -> QMenu:
    """Gives a menu, and its submenus, the 0.1.7 look."""
    st = MenuStyle(t, font)
    _menu_styles.append(st)
    del _menu_styles[:-40]

    def apply(m):
        m.setStyle(st)
        m.setFont(font)
        m.setWindowFlags(m.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        m.setAttribute(Qt.WA_TranslucentBackground, True)
        m.setStyleSheet("")
        pal = m.palette()
        pal.setColor(QPalette.Window, QColor(t["pop"])); pal.setColor(QPalette.WindowText, QColor(t["t1"]))
        m.setPalette(pal)
        for sub in m.findChildren(QMenu):
            if sub.style() is not st:
                apply(sub)
    apply(menu)
    menu.aboutToShow.connect(lambda: [apply(s) for s in menu.findChildren(QMenu) if s.style() is not st])
    return menu


def quiet_palette(widget: QWidget, t):
    """Native check boxes, combo lists and text selection in the near-black (light) or off-white (dark)
    instead of Windows' blue."""
    pal = widget.palette()
    for role, key in ((QPalette.Highlight, "pri"), (QPalette.HighlightedText, "prifg"), (QPalette.Window, "win"),
                      (QPalette.Base, "win"), (QPalette.AlternateBase, "chrome"), (QPalette.Text, "t1"),
                      (QPalette.WindowText, "t1"), (QPalette.Button, "raised"), (QPalette.ButtonText, "t1"),
                      (QPalette.PlaceholderText, "t3"), (QPalette.ToolTipBase, "pop"), (QPalette.ToolTipText, "t1"),
                      (QPalette.Link, "accent")):
        pal.setColor(role, QColor(t[key]))
    try:
        pal.setColor(QPalette.Accent, QColor(t["pri"]))  # Qt 6.6+: the Windows 11 style's check boxes and switches
    except AttributeError:
        pass
    widget.setPalette(pal)


class StatusText(QWidget):
    """The status line text. Parts are joined by a quiet dot, and the end is cut with … when space is short,
    so a narrow window never grows to fit the bottom bar."""

    def __init__(self, t=None, parent=None):
        super().__init__(parent)
        self.t = t or LIGHT
        self._text = ""
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def text(self):
        return self._text

    def setText(self, text):
        self._text = str(text or ""); self.updateGeometry(); self.update()

    def _parts(self):
        return [p for p in self._text.split(" · ") if p]

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        parts = self._parts()
        w = sum(fm.horizontalAdvance(p) for p in parts) + max(0, len(parts) - 1) * fm.horizontalAdvance("  ·  ")
        return QSize(w + 2, fm.height() + 4)

    def minimumSizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(min(self.sizeHint().width(), fm.horizontalAdvance("0000000…")), fm.height() + 4)

    def paintEvent(self, ev):
        p = QPainter(self)
        fm = QFontMetrics(self.font())
        p.setFont(self.font())
        x, room = 0, self.width()
        dot = "  ·  "
        for i, part in enumerate(self._parts()):
            if i:
                dw = fm.horizontalAdvance(dot)
                if dw >= room:
                    break
                p.setPen(QColor(self.t["line2"])); p.drawText(QRect(x, 0, dw, self.height()), Qt.AlignVCenter | Qt.AlignLeft, dot)
                x += dw; room -= dw
            shown = fm.elidedText(part, Qt.ElideRight, room)
            w = fm.horizontalAdvance(shown)
            p.setPen(QColor(self.t["t3"])); p.drawText(QRect(x, 0, w + 1, self.height()), Qt.AlignVCenter | Qt.AlignLeft, shown)
            x += w; room -= w
            if shown != part or room <= 0:
                break
        p.end()
