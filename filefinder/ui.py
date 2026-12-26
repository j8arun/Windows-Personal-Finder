"""The pop-up window. Focus always stays in the search box, so every key works
at any time: arrows move through results, Tab changes column, Enter opens."""
import datetime as dt
import logging
import os
import re
import time

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget, QGraphicsDropShadowEffect,
)

from . import config, daterange, look, search, winutil
from .look import Caps, CapButton, DriveTag, StatusText, medium, sized
from .search import TYPE_EXTS

log = logging.getLogger("ui")

SHADOW = 22  # transparent margin that holds the drop shadow

# 0.1.7: colours, icons, keycaps and drive tags live in look.py (design pass with unslop by @heydamir, CC BY 4.0)
from .look import DARK, LIGHT  # noqa: E402  (kept importable from ui for older code)


FORCE = {"mode": "auto"}


def theme():
    if FORCE["mode"] == "dark":
        return DARK
    if FORCE["mode"] == "light":
        return LIGHT
    try:
        dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        dark = False
    return DARK if dark else LIGHT


def make_icon(size=64) -> QIcon:
    """Tray icon: a dark sheet with an amber highlighter band, the same in both themes."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen); p.setBrush(QColor("#171717"))
    p.drawRoundedRect(QRect(2, 2, size - 4, size - 4), size * 0.2, size * 0.2)
    p.setBrush(QColor("#f0b23c"))
    p.drawRoundedRect(QRect(int(size * 0.2), int(size * 0.56), int(size * 0.6), int(size * 0.16)), size * 0.04, size * 0.04)
    p.setBrush(QColor("#ededed"))
    for i, w in enumerate((0.6, 0.42)):
        p.drawRoundedRect(QRect(int(size * 0.2), int(size * (0.24 + i * 0.16)), int(size * w), int(size * 0.08)), size * 0.04, size * 0.04)
    p.end()
    return QIcon(pm)


def folder_icon(color: str, size=16) -> QIcon:
    return look.icon("folder", color, size)


def leaf(path: str) -> str:
    """Last part of a Windows or Linux path: 'Z:\\Prod\\WIP' -> 'WIP', 'Z:\\' -> 'Z:\\'."""
    parts = re.split(r"[\\/]", (path or "").rstrip("\\/"))
    return parts[-1] if parts and parts[-1] and not parts[-1].endswith(":") else path


def week_label(cfg, today=None):
    """('W51', 'Week 51: 14 Dec to 20 Dec 2026') for the bottom bar."""
    today = today or dt.date.today()
    wso = cfg.get("week_starts_on", "monday")
    n = daterange.week_number(today, wso)
    start = daterange._week_start(today, wso)
    end = start + dt.timedelta(days=6)
    kind = "ISO week" if wso == "monday" else "Week"
    return f"W{n}", f"{kind} {n}: {start:%d %b} to {end:%d %b %Y}"


def fmt_date(ts) -> str:
    if not ts:
        return ""
    d = dt.datetime.fromtimestamp(ts)
    today = dt.date.today()
    if d.date() == today:
        return "Today " + d.strftime("%H:%M")
    if d.date() == today - dt.timedelta(days=1):
        return "Yesterday"
    # 0.1.7: one date style, "5 Dec" (no leading zero), the year only when it is not this year
    return f"{d.day} {d:%b}" if d.year == today.year else f"{d.day} {d:%b %Y}"


def fmt_size(n) -> str:
    n = n or 0
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def terms_of(q) -> list:
    out = list(q.words)
    for pat in q.patterns:
        out += [c for c in re.split(r"[*?]+", pat) if c]
    return [t for t in out if t]


def spans(text: str, terms):
    low = text.lower()
    mask = [False] * len(text)
    for t in terms:
        t = t.lower()
        i = low.find(t)
        while i != -1:
            for j in range(i, i + len(t)):
                mask[j] = True
            i = low.find(t, i + len(t))
    out, cur, flag = [], "", None
    for ch, m in zip(text, mask):
        if flag is None or m == flag:
            cur += ch
        else:
            out.append((cur, flag)); cur = ch
        flag = m
    if cur:
        out.append((cur, flag))
    return out


class ResultDelegate(QStyledItemDelegate):
    """One result row, as in the 0.1.7 mockup: a line icon or file sheet, the name with an amber
    highlighter band on the matched text, the date in mono on the right, the folder path in mono below."""

    def __init__(self, t, parent=None):
        super().__init__(parent)
        self.t = t
        self.terms = []
        self.revealed = {}
        self.mono = look.mono_family()
        self._caps = None

    def sizeHint(self, option, index):
        e = index.data(Qt.UserRole)
        return QSize(option.rect.width(), 36 if e and e.get("type") == "more" else 56)

    def _marked(self, p, rect, text, font, colour, terms):
        """Draws text left-aligned in rect, with the matched parts on an amber band. Returns the width."""
        fm = QFontMetrics(font)
        p.setFont(font)
        x = rect.left()
        bh = min(rect.height(), fm.height() + 1)
        by = rect.top() + (rect.height() - bh) / 2
        for seg, hit in spans(text, terms):
            w = fm.horizontalAdvance(seg)
            if hit and seg.strip():
                p.setPen(Qt.NoPen); p.setBrush(QColor(self.t["mark"]))
                p.drawRoundedRect(QRectF(x - 1, by, w + 2, bh), 3, 3)
            p.setPen(QColor(colour))
            p.drawText(QRect(int(x), rect.top(), w + 2, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, seg)
            x += w
        return x - rect.left()

    def paint(self, p, opt, idx):
        e = idx.data(Qt.UserRole)
        if not e:
            return
        t = self.t
        r = opt.rect
        sel = bool(opt.state & QStyle.State_Selected)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        base = QFont(opt.font)
        pt = base.pointSizeF() if base.pointSizeF() > 0 else 11
        small = sized(base, pt * 0.82, self.mono)
        if self._caps is None or self._caps.font.pointSizeF() != round(max(7.5, pt * 0.75), 2):
            self._caps = Caps(sized(base, max(7.5, pt * 0.75), self.mono))
        if sel:
            p.setPen(QPen(QColor(t["line"]), 1)); p.setBrush(QColor(t["raised"]))
            p.drawRoundedRect(QRectF(r.left() + 8.5, r.top() + 0.5, r.width() - 17, r.height() - 1), 8, 8)
        if e["type"] == "more":
            f = sized(base, pt * 0.88)
            p.setFont(f); p.setPen(QColor(t["t2"]))
            label = f"+ {e['count']} more"
            w = QFontMetrics(f).horizontalAdvance(label)
            x = r.left() + 20
            p.drawText(QRect(x, r.top(), w + 2, r.height()), Qt.AlignVCenter | Qt.AlignLeft, label)
            x += w + 10
            x += self._caps.draw(p, x, r.center().y() + 1, ["enter"], t) + 6
            p.setPen(QColor(t["t3"]))
            p.drawText(QRect(x, r.top(), r.right() - x, r.height()), Qt.AlignVCenter | Qt.AlignLeft, "show all")
            p.restore(); return

        # icon: line icon for folders and notes, a file sheet with a coloured fold for files
        box = QRectF(r.left() + 20, r.top() + 14, 24, 28)
        if e["type"] == "folder":
            look.draw_icon(p, "folder", t["t3"], QRectF(box.left() + 3, box.top() + 5, 18, 18))
        elif e["type"] == "file":
            look.draw_svg(p, look.sheet_svg(t, look.file_colour(t, e.get("ext", ""))), QRectF(box.left() + 2, box.top() + 2, 20, 24))
        else:
            name = {"secret": "lock", "clip": "clipboard"}.get(e.get("kind"), "note")
            look.draw_icon(p, name, t["t3"], QRectF(box.left() + 3, box.top() + 5, 18, 18))

        x0, x1 = r.left() + 56, r.right() - 20
        l1 = QRect(x0, r.top() + 8, x1 - x0, 22)
        l2 = QRect(x0, r.top() + 30, x1 - x0, 18)
        # date, top right
        p.setFont(small); p.setPen(QColor(t["t3"]))
        date = fmt_date(e.get("mtime") if e["type"] in ("file", "folder") else e.get("updated"))
        dw = QFontMetrics(small).horizontalAdvance(date)
        p.drawText(QRect(x1 - dw, l1.top(), dw + 1, l1.height()), Qt.AlignRight | Qt.AlignVCenter, date)
        # name
        title = e["name"] if e["type"] in ("file", "folder") else e["title"]
        fm = QFontMetrics(base)
        shown = fm.elidedText(title or "", Qt.ElideRight, max(20, l1.width() - dw - 12))
        self._marked(p, QRect(x0, l1.top(), l1.width() - dw - 12, l1.height()), shown, base, t["t1"], self.terms)
        # second line
        if e["type"] in ("file", "folder"):
            meta, pin = "", False
            if e["type"] == "folder":
                meta, pin = ("picked", True) if e.get("picked") else ("folder", False)
            else:
                bits = []
                if e.get("version", 1) > 1:
                    bits.append(f"v{e['version']}")
                if e.get("older"):
                    bits.append(f"+{e['older']} older")
                meta = "  ".join(bits)
            fms = QFontMetrics(small)
            mw = (fms.horizontalAdvance(meta) if meta else 0) + (16 if pin else 0)
            folder = e.get("folder") or ""
            sep = "\\" if ("\\" in folder or folder[1:2] == ":") else os.sep
            path = folder if folder.endswith(("\\", "/")) else folder + sep
            line = fms.elidedText(path, Qt.ElideMiddle, max(20, l2.width() - mw - 12))
            self._marked(p, QRect(x0, l2.top(), l2.width() - mw - 12, l2.height()), line, small, t["t3"], self.terms)
            if meta:
                p.setFont(small); p.setPen(QColor(t["t3"]))
                tw = fms.horizontalAdvance(meta)
                p.drawText(QRect(x1 - tw, l2.top(), tw + 1, l2.height()), Qt.AlignRight | Qt.AlignVCenter, meta)
                if pin:
                    look.draw_icon(p, "pin", t["t3"], QRectF(x1 - tw - 16, l2.center().y() - 6, 12, 12))
        else:
            if e["kind"] == "secret":
                shown_body = e.get("revealed")
                body = shown_body if shown_body is not None else "••••••••••"
            else:
                body = (e.get("preview") or "").replace("\n", " ")
            extra = []
            if e.get("tags"):
                extra.append(e["tags"])
            if e["kind"] == "clip" and e.get("source_app"):
                extra.append("from " + e["source_app"])
            line = body + (("   " + "  ".join(extra)) if extra else "")
            nf = sized(base, pt * 0.86)
            line = QFontMetrics(nf).elidedText(line, Qt.ElideRight, l2.width())
            self._marked(p, l2, line, nf, t["t3"], self.terms if e["kind"] != "secret" else [])
        p.restore()


class Column(QFrame):
    selected = Signal(object)
    activated = Signal(object)
    context = Signal(object, object)

    def __init__(self, role, title, drives, t, delegate):
        super().__init__()
        self.role, self.t = role, t
        self.full = []
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        head = QWidget(); head.setObjectName("colHead"); head.setFixedHeight(40)
        hl = QHBoxLayout(head); hl.setContentsMargins(20, 0, 20, 0); hl.setSpacing(8)
        self.title = QLabel(title); self.title.setObjectName("colTitle")
        # 0.1.7: the folders of this column as drive tags (F:, Z:, Y:), green dot = watched live
        self.sub = QWidget(); sl = QHBoxLayout(self.sub); sl.setContentsMargins(0, 0, 0, 0); sl.setSpacing(4)
        self.tags = []
        for d in drives:
            tag = DriveTag(d, False, t); tag.setToolTip(d); self.tags.append(tag); sl.addWidget(tag)
        self.count = QLabel("0"); self.count.setObjectName("colCount")
        self.back = CapButton("Back", ["Esc"], "arrow-left", "ghost", t); self.back.hide()
        hl.addWidget(self.title); hl.addWidget(self.sub); hl.addStretch(1); hl.addWidget(self.back); hl.addWidget(self.count)
        self.head = head
        self.big = QLabel("0"); self.big.setObjectName("big"); self.big.hide()
        self.hint = QLabel("Tab to open"); self.hint.setObjectName("colHint"); self.hint.hide()
        self.list = QListWidget(); self.list.setFocusPolicy(Qt.NoFocus); self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel); self.list.setItemDelegate(delegate)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # rows elide long names instead
        self.list.setSelectionMode(QAbstractItemView.SingleSelection); self.list.setUniformItemSizes(False)
        self.list.itemClicked.connect(lambda it: self.selected.emit(self))
        self.list.itemDoubleClicked.connect(lambda it: self.activated.emit(it.data(Qt.UserRole)))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(lambda pos: self.context.emit(self, pos))
        self.empty = QLabel(""); self.empty.setObjectName("empty"); self.empty.setWordWrap(True); self.empty.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.list.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(head); lay.addWidget(self.big); lay.addWidget(self.hint); lay.addWidget(self.list, 1); lay.addWidget(self.empty, 1)
        self.empty.hide()

    def set_live(self, roots):
        """roots: watched folders like 'F:' or 'F:\\Projects'. A tag gets the green dot when its folder is watched."""
        keys = [r.rstrip("\\/").lower() for r in roots]
        for tag in self.tags:
            p = tag.text().rstrip("\\/").lower()
            tag.set_live(any(p == k or p.startswith(k + "\\") or p.startswith(k + "/") or k.startswith(p + "\\") for k in keys if k))

    def set_collapsed(self, on: bool):
        self.list.setVisible(not on and bool(self.list.count()))
        self.empty.setVisible(not on and not self.list.count())
        self.big.setVisible(on); self.hint.setVisible(on)
        self.sub.setVisible(not on); self.count.setVisible(not on)
        self.title.setVisible(True)
        if on:
            self.big.setText(str(len(self.full)))
            self.setFixedWidth(96)
        else:
            self.setMinimumWidth(0); self.setMaximumWidth(16777215)

    def fill(self, items, total, empty_text):
        self.list.clear()
        for e in items:
            it = QListWidgetItem(); it.setData(Qt.UserRole, e); self.list.addItem(it)
        self.count.setText(str(total))
        self.empty.setText(empty_text)
        self.list.setVisible(bool(items)); self.empty.setVisible(not items)

    def entry(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None


class SavePanel(QFrame):
    saved = Signal(dict)
    cancelled = Signal()

    def __init__(self, t=None):
        super().__init__()
        self.setObjectName("savePanel")
        t = t or LIGHT
        lay = QVBoxLayout(self); lay.setContentsMargins(16, 10, 16, 12); lay.setSpacing(8)
        def row(label, w):
            h = QHBoxLayout(); l = QLabel(label); l.setFixedWidth(64); l.setObjectName("colSub"); h.addWidget(l); h.addWidget(w, 1); lay.addLayout(h)
        self.title = QLineEdit(); self.title.setPlaceholderText("Title (optional, taken from the first line)")
        self.body = QPlainTextEdit(); self.body.setFixedHeight(76); self.body.setTabChangesFocus(True)
        self.tags = QLineEdit(); self.tags.setPlaceholderText("Tags, separated by spaces")
        row("Title", self.title); row("Content", self.body); row("Tags", self.tags)
        h = QHBoxLayout()
        self.secret = QCheckBox("Secret: encrypt the content, search by title and tags only")
        self.save_btn = CapButton("Save", ["Ctrl", "S"], None, "primary", t)
        self.cancel_btn = CapButton("Cancel", ["Esc"], None, "ghost", t)
        h.addWidget(self.secret); h.addStretch(1); h.addWidget(self.cancel_btn); h.addWidget(self.save_btn)
        lay.addLayout(h)
        self.save_btn.clicked.connect(self.submit); self.cancel_btn.clicked.connect(self.cancelled.emit)
        for w in (self.title, self.tags):
            w.returnPressed.connect(self.submit)
        self.hide()

    def open_with(self, text: str):
        self.title.clear(); self.tags.clear(); self.secret.setChecked(False)
        self.body.setPlainText(text)
        self.show(); self.title.setFocus()

    def submit(self):
        body = self.body.toPlainText()
        if not body.strip():
            self.body.setFocus(); return
        self.saved.emit({"body": body, "title": self.title.text(), "tags": self.tags.text(), "secret": self.secret.isChecked()})

    def keyPressEvent(self, ev):
        k, m = ev.key(), ev.modifiers()
        if k == Qt.Key_Escape:
            self.cancelled.emit(); return
        if (k == Qt.Key_S and m & Qt.ControlModifier) or (k in (Qt.Key_Return, Qt.Key_Enter) and m & Qt.ControlModifier):
            self.submit(); return
        super().keyPressEvent(ev)

    def eventFilter(self, obj, ev):
        return False


class SearchRunner(QObject):
    """Runs searches on one background thread with its own database connection.
    A newer query cancels the older one, so typing never waits for a slow search."""
    done = Signal(int, object)

    def __init__(self, cfg, notes):
        super().__init__()
        from concurrent.futures import ThreadPoolExecutor
        from . import db as _db
        self.cfg, self.notes = cfg, notes
        self._db = _db
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="search")
        self.conn = None
        self.seq = 0

    def submit(self, text, mode):
        self.seq += 1
        seq = self.seq
        if self.conn is not None:
            try:
                self.conn.interrupt()
            except Exception:
                pass
        self.pool.submit(self._run, seq, text, mode)
        return seq

    def _run(self, seq, text, mode):
        if seq != self.seq:
            return
        t0 = time.time()
        try:
            if self.conn is None:
                self.conn = self._db.connect(self.cfg["index_db"])
            q = search.parse_query(text, self.cfg)
            rows = []
            if mode not in ("notes", "clip"):
                rows = search.search_files(self.conn, q, self.cfg, type_filter=mode if mode in TYPE_EXTS else "", recent_only=(mode == "recent"))
            entries = search.group_versions(rows, self.cfg["group_across_folders"])
            for e in entries:
                e["type"] = "file"
            folders = []
            if mode not in ("notes", "clip"):
                folders = search.search_folders(self.conn, q, self.cfg, type_filter=mode if mode in TYPE_EXTS else "", recent_only=(mode == "recent"))
                picked = {config.norm_folder(f.get("path", "")).lower() for f in self.cfg.get("picked_folders", [])}
                for f in folders:
                    f["type"] = "folder"
                    f["picked"] = config.norm_folder(f["path"]).lower() in picked
            local, net = search.split_columns(search.merge_folders(folders, entries))
            notes = []
            if mode not in TYPE_EXTS and not q.exts:
                kinds = {"notes": ("note", "secret"), "clip": ("clip",)}.get(mode, ("note", "secret", "clip"))
                notes = self.notes.search(text, self.cfg, kinds)
                for n in notes:
                    n["type"] = "note"
            ms = (time.time() - t0) * 1000
            if ms > 300:
                log.warning("slow search %.0f ms for %r", ms, text)
            self.done.emit(seq, {"q": q, "full": [local, net, notes], "ms": ms})
        except Exception as ex:
            if "interrupted" not in str(ex):
                log.exception("search failed")


class ClipboardWatcher(QObject):
    captured = Signal()

    def __init__(self, notes, cfg):
        super().__init__()
        self.notes, self.c = notes, cfg["clipboard"]
        self.paused_until = 0.0
        self._suppress_until = 0.0
        self.cb = QGuiApplication.clipboard()
        self.cb.dataChanged.connect(self._changed)

    @property
    def active(self):
        return self.c.get("enabled", True) and time.time() >= self.paused_until

    def suppress(self, seconds=1.2):
        self._suppress_until = time.time() + seconds

    def pause(self, minutes=60):
        self.paused_until = time.time() + minutes * 60

    def resume(self):
        self.paused_until = 0.0

    def _changed(self):
        if self.active and time.time() >= self._suppress_until:
            QTimer.singleShot(200, self._read)

    def _read(self):
        try:
            if time.time() < self._suppress_until or not self.active:
                return
            md = self.cb.mimeData()
            if not md or not md.hasText():
                return
            text = md.text()
            if len(text.strip()) < self.c["min_chars"] or len(text) > self.c["max_chars"]:
                return
            if winutil.clipboard_is_private():
                return
            app = winutil.clipboard_owner_app()
            if app.lower() in [a.lower() for a in self.c["skip_apps"]]:
                return
            self.notes.add_clip(text, app)
            self.captured.emit()
        except Exception:
            log.exception("clipboard capture failed")


CHIPS = [("all", "All"), ("recent", "Recent"), ("ppt", "PPT"), ("excel", "Excel"), ("word", "Word"), ("pdf", "PDF"), ("notes", "Notes"), ("clip", "Clipboard")]
ALT_KEYS = ["all", "recent", "date", "ppt", "excel", "word", "pdf", "notes", "clip"]


class FinderWindow(QWidget):
    settings_requested = Signal()

    def __init__(self, cfg, conn, notes, watcher):
        super().__init__()
        self.cfg, self.conn, self.notes, self.watcher = cfg, conn, notes, watcher
        self.full = [[], [], []]
        self.last_ms = 0.0
        self._want_row = None
        FORCE["mode"] = str(cfg.get("theme", "auto")).lower()
        self.t = theme()
        cc = cfg.get("columns", {})
        self.col_on = [bool(cc.get(k, True)) for k in ("local", "network", "notes")]
        if not any(self.col_on):
            self.col_on = [True, True, True]
        self.mode = "all"
        self.cur = self.col_on.index(True)
        self.expanded = None
        self._modal = False
        self._del_armed = None
        self.settings_tab = None  # which Settings tab to open next, e.g. "Picked folders"
        self.q = search.Query()
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("File finder")
        self.setWindowIcon(make_icon())
        self.resize(cfg["window"]["width"] + 2 * SHADOW, cfg["window"]["height"] + 2 * SHADOW)
        self._build()
        self._style()
        self.runner = SearchRunner(cfg, notes)
        self.runner.done.connect(self._search_done)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(70); self.timer.timeout.connect(self.run_search)
        self.edit.textChanged.connect(lambda _: self.timer.start())
        self.edit.installEventFilter(self)
        self.watcher.captured.connect(self._clip_captured)
        self.index_status = ""

    # ---- layout
    def _build(self):
        t = self.t
        look.load_fonts()
        self.mono = look.mono_family()
        outer = QVBoxLayout(self); outer.setContentsMargins(SHADOW, SHADOW - 6, SHADOW, SHADOW + 6); outer.setSpacing(0)
        self.card = QFrame(); self.card.setObjectName("card")
        sh = QGraphicsDropShadowEffect(self.card); sh.setBlurRadius(SHADOW * 1.8); sh.setOffset(0, 10)
        sh.setColor(QColor(0, 0, 0, 120 if t is DARK else 34))
        self.card.setGraphicsEffect(sh)
        outer.addWidget(self.card)
        root = QVBoxLayout(self.card); root.setContentsMargins(1, 1, 1, 1); root.setSpacing(0)

        # search row: the field (amber edge, soft amber ring), Send with its keys, the gear
        topw = QWidget(); topw.setObjectName("topRow")
        top = QHBoxLayout(topw); top.setContentsMargins(16, 12, 16, 12); top.setSpacing(8)
        ring = QFrame(); ring.setObjectName("ring")
        rl = QHBoxLayout(ring); rl.setContentsMargins(0, 0, 0, 0)
        field = QFrame(); field.setObjectName("field")
        fl = QHBoxLayout(field); fl.setContentsMargins(12, 0, 8, 0); fl.setSpacing(10)
        mag = QLabel(); mag.setPixmap(look.icon_pixmap("search", t["t3"], 18)); mag.setFixedSize(18, 18)
        self.edit = QLineEdit(); self.edit.setObjectName("search")
        self.edit.setPlaceholderText("Search files and notes. Use * and ?   e.g. WIP*.pptx q3")
        fl.addWidget(mag); fl.addWidget(self.edit, 1)
        rl.addWidget(field)
        self.send = CapButton("Send", ["Ctrl", "S"], None, "primary", t)
        self.send.setToolTip("Save what you typed, or the clipboard, as a note")
        self.send.clicked.connect(self.begin_save)
        self.gear = CapButton("", None, "settings", "icon", t)
        self.gear.setToolTip("Settings  Ctrl+,"); self.gear.clicked.connect(self.settings_requested.emit)
        top.addWidget(ring, 1); top.addWidget(self.send); top.addWidget(self.gear)
        root.addWidget(topw)

        self.panel = SavePanel(t); self.panel.saved.connect(self._save_note); self.panel.cancelled.connect(self.close_panel)
        root.addWidget(self.panel)

        # filters in three groups: time | file type | source
        chips = QHBoxLayout(); chips.setContentsMargins(16, 0, 16, 8); chips.setSpacing(4)
        self.chip_btns = {}

        def sep():
            f = QFrame(); f.setObjectName("groupSep"); f.setFixedSize(1, 16)
            chips.addSpacing(8); chips.addWidget(f); chips.addSpacing(8)
        for key, label in CHIPS:
            if key in ("ppt", "notes"):
                sep()
            b = QPushButton(label); b.setObjectName("chip"); b.setCheckable(True); b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            self.chip_btns[key] = b; chips.addWidget(b)
            if key == "recent":
                self.date_btn = QToolButton(); self.date_btn.setObjectName("chip"); self.date_btn.setText("Date")
                self.date_btn.setIcon(look.icon("chevron-down", t["t3"], 14)); self.date_btn.setIconSize(QSize(14, 14))
                self.date_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); self.date_btn.setLayoutDirection(Qt.RightToLeft)
                self.date_btn.setPopupMode(QToolButton.InstantPopup); self.date_btn.setFocusPolicy(Qt.NoFocus)
                self.date_btn.setCursor(Qt.PointingHandCursor)
                self.date_menu = self._date_menu()
                self.date_btn.setMenu(self.date_menu); chips.addWidget(self.date_btn)
        chips.addStretch(1)
        self.chip_btns["all"].setChecked(True)
        chipw = QWidget(); chipw.setLayout(chips); chipw.setObjectName("chipRow"); chipw.setFixedHeight(44)
        root.addWidget(chipw)

        self.delegate = ResultDelegate(t)
        locs = [f["path"].rstrip("\\/") or f["path"] for f in self.cfg["folders"] if f.get("enabled", True) and f.get("source", "local") != "network"]
        nets = [f["path"].rstrip("\\/") or f["path"] for f in self.cfg["folders"] if f.get("enabled", True) and f.get("source") == "network"]
        self.cols = [
            Column("local", "Local", locs, t, self.delegate),
            Column("network", "Network", nets, t, self.delegate),
            Column("notes", "Notes", [], t, self.delegate),
        ]
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0)
        visible = [c for i, c in enumerate(self.cols) if self.col_on[i]]
        for i, c in enumerate(self.cols):
            c.setVisible(self.col_on[i])
            c.setProperty("last", "true" if visible and c is visible[-1] else "false")
            c.selected.connect(self._clicked); c.activated.connect(lambda e: self.act_primary())
            c.back.clicked.connect(self.collapse)
            body.addWidget(c, 2 if i == 2 else 3)  # 0.1.7: Notes holds few rows, so it is narrower
        self.colbox = QWidget(); self.colbox.setLayout(body); self.colbox.setObjectName("colbox")
        root.addWidget(self.colbox, 1)
        for c in self.cols:
            c.context.connect(self._context_menu)

        # bottom bar: Folders, the actions with their keys, then the status line
        foot = QHBoxLayout(); foot.setContentsMargins(12, 0, 12, 0); foot.setSpacing(2)
        self.picked_btn = CapButton("Folders", ["Ctrl", "G"], "chevron-up", "boxed", t)
        self.picked_btn.setToolTip("Your picked folders  Ctrl+G")
        self.picked_btn.clicked.connect(self.show_picked_menu)
        foot.addWidget(self.picked_btn)
        sep2 = QFrame(); sep2.setObjectName("groupSep"); sep2.setFixedSize(1, 16)
        foot.addSpacing(8); foot.addWidget(sep2); foot.addSpacing(8)
        self.actions = QHBoxLayout(); self.actions.setSpacing(2)
        self.btns = {}
        for key, label, keys in [("open", "Open", ["enter"]), ("folder", "Open folder", ["Ctrl", "enter"]), ("copy", "Copy path", ["Ctrl", "C"]),
                                 ("versions", "Versions", ["Ctrl", "H"]), ("pick", "Pick folder", ["Ctrl", "D"]), ("reveal", "Reveal", ["Ctrl", "R"]),
                                 ("pin", "Keep forever", ["Ctrl", "P"]), ("delete", "Delete", ["Del"])]:
            b = CapButton(label, keys, None, "ghost", t)
            self.btns[key] = b; self.actions.addWidget(b)
        self.btns["open"].clicked.connect(self.act_primary); self.btns["folder"].clicked.connect(self.act_folder)
        self.btns["copy"].clicked.connect(self.act_copy); self.btns["versions"].clicked.connect(self.show_versions)
        self.btns["reveal"].clicked.connect(self.toggle_reveal); self.btns["pin"].clicked.connect(self.act_pin)
        self.btns["delete"].clicked.connect(self.act_delete); self.btns["pick"].clicked.connect(self.act_pick)
        foot.addLayout(self.actions); foot.addStretch(1)

        sbox = QHBoxLayout(); sbox.setSpacing(8); sbox.setContentsMargins(8, 0, 4, 0)
        self.status = StatusText(t)
        self.live_dot = QLabel("·"); self.live_dot.setObjectName("statusSep")
        self.live_box = QWidget(); lb = QHBoxLayout(self.live_box); lb.setContentsMargins(0, 0, 0, 0); lb.setSpacing(4)
        self.live_lay = lb
        self.live_tags = []
        self.clip_dot = QLabel("·"); self.clip_dot.setObjectName("statusSep")
        self.clip = QLabel(""); self.clip.setObjectName("status")
        self.week = DriveTag("", False, t)
        for w in (self.status, self.live_dot, self.live_box, self.clip_dot, self.clip, self.week):
            sbox.addWidget(w)
        self.live_dot.hide(); self.live_box.hide()
        foot.addLayout(sbox)
        self.week.setVisible(bool(self.cfg.get("show_week_badge", True)))
        self._update_week()
        self.footw = QWidget(); self.footw.setLayout(foot); self.footw.setObjectName("foot"); self.footw.setFixedHeight(48)
        # the bottom bar never makes the window wider than its set size: _fit_footer drops extras instead
        self.footw.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); self.footw.setMinimumWidth(0)
        self.footw.installEventFilter(self)
        root.addWidget(self.footw)

    def set_live(self, labels):
        """labels from the watcher, like ['F:', 'D: (USN)']. Shown as drive tags with a green dot,
        in the column heads and in the status line ('live [F:] USN')."""
        roots = [lb.replace("(USN)", "").strip() for lb in (labels or [])]
        for c in self.cols:
            c.set_live(roots)
        while self.live_lay.count():
            it = self.live_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not labels:
            self.live_dot.hide(); self.live_box.hide(); return
        word = QLabel("live"); word.setObjectName("status"); self.live_lay.addWidget(word)
        for lb in labels:
            root = lb.replace("(USN)", "").strip()
            self.live_lay.addWidget(DriveTag(root, True, self.t))
            if "(USN)" in lb:
                u = QLabel("USN"); u.setObjectName("status"); u.setToolTip("Live through the Windows change journal (USN)")
                self.live_lay.addWidget(u)
        self.live_dot.show(); self.live_box.show()
        self._fit_footer_soon()

    def _style(self):
        t = self.t
        fam = str(self.cfg.get("font", "Calibri")).replace("'", "")
        fs = float(self.cfg.get("font_size", 11))
        small = max(7.5, round(fs * 0.82, 1))
        self.setFont(QFont(fam, int(round(fs))))
        look.quiet_palette(self, t)
        mono = self.mono
        for b in [self.send, self.gear, self.picked_btn] + list(self.btns.values()) + [c.back for c in self.cols] + [self.panel.save_btn, self.panel.cancel_btn]:
            b.setFont(sized(QFont(fam), fs * (0.95 if b.kind == "primary" else 0.88)))
        for tag in [self.week] + [tg for c in self.cols for tg in c.tags]:
            tag.set_point_size(max(7.5, fs * 0.75))
        self.setStyleSheet(f"""
        FinderWindow {{ background:transparent; }}
        QFrame#card {{ background:{t['win']}; border:1px solid {t['line2']}; border-radius:16px; }}
        QWidget {{ color:{t['t1']}; font-family:'{fam}','Segoe UI Variable Text','Segoe UI'; font-size:{fs}pt; }}
        QToolTip {{ background:{t['pop']}; color:{t['t1']}; border:1px solid {t['line2']}; border-radius:6px; padding:4px 8px; }}
        QWidget#topRow {{ background:{t['chrome']}; border-top-left-radius:15px; border-top-right-radius:15px; }}
        QFrame#ring {{ background:{t['ring']}; border:0; border-radius:13px; padding:3px; }}
        QFrame#field {{ background:{t['win']}; border:1px solid {t['accent']}; border-radius:10px; min-height:38px; max-height:38px; }}
        QLineEdit#search {{ background:transparent; border:0; padding:0; font-size:{fs + 1}pt;
                            selection-background-color:{t['mark']}; selection-color:{t['t1']}; }}
        QWidget#chipRow {{ background:{t['chrome']}; border:0; border-bottom:1px solid {t['line']}; }}
        QPushButton#chip, QToolButton#chip {{ background:transparent; border:1px solid transparent; border-radius:6px; padding:0 10px;
                                              min-height:26px; max-height:26px; color:{t['t2']}; font-size:{fs * 0.93:.1f}pt; }}
        QToolButton#chip {{ padding:0 8px 0 10px; }}
        QPushButton#chip:hover, QToolButton#chip:hover {{ background:{t['raised']}; color:{t['t1']}; }}
        QPushButton#chip:checked {{ background:{t['win'] if t is LIGHT else t['raised']}; border:1px solid {t['line2']}; color:{t['t1']}; font-weight:500; }}
        QToolButton#chip::menu-indicator {{ image:none; width:0; }}
        QToolButton#chip[active="true"] {{ background:{t['win'] if t is LIGHT else t['raised']}; border:1px solid {t['line2']}; color:{t['accent']}; font-weight:500; }}
        QFrame#groupSep {{ background:{t['line2']}; border:0; }}
        QFrame {{ background:transparent; }}
        QWidget#colbox {{ background:{t['win']}; }}
        Column {{ border:0; border-right:1px solid {t['line']}; }}
        Column[last="true"] {{ border-right:0; }}
        QLabel#colTitle {{ font-weight:500; font-size:{fs * 0.93:.1f}pt; }}
        QLabel#colCount {{ font-family:'{mono}'; font-size:{small}pt; color:{t['t3']}; }}
        QLabel#colHint {{ font-size:{small}pt; color:{t['t3']}; padding:0 20px; }}
        QLabel#big {{ font-family:'{mono}'; font-size:16pt; padding:0 20px; color:{t['t2']}; }}
        QLabel#empty {{ color:{t['t3']}; padding:12px 20px; }}
        QLabel#status {{ color:{t['t3']}; font-size:{small}pt; }}
        StatusText {{ font-size:{small}pt; }}
        QLabel#statusSep {{ color:{t['line2']}; font-size:{small}pt; }}
        QWidget#foot {{ background:{t['chrome']}; border-top:1px solid {t['line']}; border-bottom-left-radius:15px; border-bottom-right-radius:15px; }}
        QFrame#savePanel {{ background:{t['chrome']}; border-bottom:1px solid {t['line']}; }}
        QFrame#savePanel QLabel {{ color:{t['t3']}; font-size:{small}pt; }}
        QFrame#savePanel QLineEdit, QFrame#savePanel QPlainTextEdit {{ background:{t['win']}; border:1px solid {t['line2']}; border-radius:8px; padding:5px 9px;
                                                                     selection-background-color:{t['mark']}; selection-color:{t['t1']}; }}
        QFrame#savePanel QLineEdit:focus, QFrame#savePanel QPlainTextEdit:focus {{ border:1px solid {t['accent']}; }}
        QFrame#savePanel QCheckBox {{ color:{t['t2']}; font-size:{fs * 0.9:.1f}pt; }}
        QCheckBox::indicator {{ width:14px; height:14px; border:1px solid {t['line2']}; border-radius:4px; background:{t['win']}; }}
        QCheckBox::indicator:hover {{ border:1px solid {t['t3']}; }}
        QCheckBox::indicator:checked {{ background:{t['pri']}; border:1px solid {t['pri']}; image:url({look.icon_file("check", t["prifg"], 12)}); }}
        QCheckBox::indicator:disabled {{ background:{t['chrome']}; border:1px solid {t['line']}; }}
        QCheckBox::indicator:checked:disabled {{ background:{t['line2']}; border:1px solid {t['line2']}; }}
        QListWidget {{ background:transparent; outline:0; border:0; }}
        QScrollBar:vertical {{ width:8px; background:transparent; margin:2px; }}
        QScrollBar::handle:vertical {{ background:{t['line2']}; border-radius:3px; min-height:30px; }}
        QScrollBar::handle:vertical:hover {{ background:{t['t3']}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
        """)
        self.delegate.mono = mono

    def _menu(self):
        """A menu with the 0.1.7 look: rounded, quiet hover, shortcuts as keycaps."""
        fam = str(self.cfg.get("font", "Calibri")).replace("'", "")
        f = sized(QFont(fam), float(self.cfg.get("font_size", 11)) * 0.93)
        return look.style_menu(QMenu(), self.t, f)

    def _date_menu(self):
        m = self._menu()
        def add(menu, label, token):
            menu.addAction(label, lambda: self.insert_token(token))
        for label, tok in [("Today", "d:today"), ("Yesterday", "d:yesterday"), ("This week", "d:week"), ("Last week", "d:lastweek"), ("Last 30 days", "d:30d")]:
            add(m, label, tok)
        m.addSeparator()
        m.addAction("Week number…  (type the number after wk:)", lambda: self.insert_token("wk:", cursor_after=True))
        mm = m.addMenu("Month")
        for i, name in enumerate(daterange.MONTHS):
            add(mm, name.capitalize(), f"m:{name}")
        qm = m.addMenu("Quarter")
        for i in range(1, 5):
            add(qm, f"Q{i}", f"q{i}")
        hm = m.addMenu("Half year")
        add(hm, "H1", "h1"); add(hm, "H2", "h2")
        yr = dt.date.today().year
        ym = m.addMenu("Year")
        for y in range(yr, yr - 5, -1):
            add(ym, str(y), str(y))
        m.addSeparator()
        m.addAction("Clear date filter", self.clear_date)
        m.aboutToShow.connect(lambda: setattr(self, "_modal", True))
        m.aboutToHide.connect(lambda: (setattr(self, "_modal", False), self.edit.setFocus()))
        return m

    # ---- date tokens live in the search text
    def _date_tokens(self):
        return [t for t in search.tokenize(self.edit.text()) if daterange._classify(t)]

    def insert_token(self, token, cursor_after=False):
        toks = [t for t in search.tokenize(self.edit.text()) if not daterange._classify(t) or token.endswith(":")]
        toks = [t for t in search.tokenize(self.edit.text()) if not daterange._classify(t)]
        toks.append(token)
        self.edit.setText(" ".join(toks) + (" " if not cursor_after else ""))
        self.edit.setFocus(); self.edit.setCursorPosition(len(self.edit.text()))

    def clear_date(self):
        toks = [t for t in search.tokenize(self.edit.text()) if not daterange._classify(t)]
        self.edit.setText(" ".join(toks))

    # ---- showing
    def show_finder(self):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        w, h = self.width(), self.height()
        self.move(g.left() + (g.width() - w) // 2, g.top() + int(g.height() * 0.12))
        self._update_week()
        self.run_search()
        self.show(); self.raise_(); self.activateWindow()
        winutil.force_foreground(int(self.winId()))
        self.edit.setFocus(); self.edit.selectAll()

    def toggle(self):
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.show_finder()

    def hideEvent(self, ev):
        self.panel.hide(); self.collapse(redraw=False)
        super().hideEvent(ev)

    def changeEvent(self, ev):
        if ev.type() == QEvent.ActivationChange and not self.isActiveWindow() and not self._modal:
            QTimer.singleShot(180, self._maybe_hide)
        super().changeEvent(ev)

    def _maybe_hide(self):
        if self.isVisible() and not self.isActiveWindow() and not self._modal and QApplication.activePopupWidget() is None:
            self.hide()

    # ---- searching
    def set_mode(self, key):
        self.mode = key
        for k, b in self.chip_btns.items():
            b.setChecked(k == key)
        if key == "notes":
            self.expand(2)
        elif key == "clip":
            self.expand(2)
        elif self.expanded == 2 and key not in ("notes", "clip"):
            self.collapse(redraw=False)
        self.run_search()
        self.edit.setFocus()

    def run_search(self, sync=False):
        self.last_seq = self.runner.submit(self.edit.text(), self.mode)
        if sync:  # used by tests
            self.runner.pool.shutdown(wait=True)
            from concurrent.futures import ThreadPoolExecutor
            self.runner.pool = ThreadPoolExecutor(max_workers=1)
            QApplication.processEvents()

    def _search_done(self, seq, res):
        if seq != self.runner.seq:
            return  # a newer search is already running
        q = res["q"]
        self.q = q
        self.delegate.terms = terms_of(q)
        self.full = res["full"]
        self.populate()
        self.date_btn.setText(("Date: " + q.date[2]) if q.date else "Date")
        self.date_btn.setProperty("active", "true" if q.date else "false")
        self.date_btn.style().unpolish(self.date_btn); self.date_btn.style().polish(self.date_btn)
        self.last_ms = res["ms"]
        if self._want_row is not None:
            self._select(self.cur, self._want_row); self._want_row = None
        self._update_status()

    def populate(self, keep_col=False):
        cap = self.cfg["rows_per_column"]
        empties = ["No matching files.", "No matching files.", "No matching notes. Press Ctrl+S to save what you type."]
        if not self.q.empty or self.mode != "all":
            pass
        for i, c in enumerate(self.cols):
            data = self.full[i]
            c.full = data
            if self.expanded == i:
                shown = data[:self.cfg["rows_expanded"]]
            else:
                fcap = max(0, int(self.cfg.get("folder_rows", 3)))
                dirs = [e for e in data if e.get("type") == "folder"][:min(fcap, cap)]
                rest = [e for e in data if e.get("type") != "folder"][:cap - len(dirs)]
                shown = dirs + rest
            items = list(shown)
            if len(data) > len(shown):
                items.append({"type": "more", "count": len(data) - len(shown)})
            empty = empties[i] if (self.q.raw.strip() or self.mode != "all") else ("Nothing recent yet." if i < 2 else "Notes and clipboard items appear here.")
            c.fill(items, len(data), empty)
            c.set_collapsed(self.expanded is not None and self.expanded != i)
            c.back.setVisible(self.expanded == i)
        if not keep_col:
            if self.expanded is not None:
                self.cur = self.expanded
            elif not self.full[self.cur]:
                self.cur = next((i for i in range(3) if self.col_on[i] and self.full[i]), self.col_on.index(True))
        self._select(self.cur, 0)

    # ---- selection
    def _select(self, col, row):
        self.cur = col
        for i, c in enumerate(self.cols):
            if i != col:
                c.list.clearSelection(); c.list.setCurrentRow(-1)
        c = self.cols[col]
        if c.list.count():
            row = max(0, min(row, c.list.count() - 1))
            c.list.setCurrentRow(row)
            c.list.scrollToItem(c.list.item(row))
        self._update_actions()

    def _clicked(self, col):
        self.cur = self.cols.index(col)
        self._select(self.cur, col.list.currentRow())
        e = col.entry()
        if e and e["type"] == "more":
            self.expand(self.cur)
        self.edit.setFocus()

    def step_row(self, delta):
        c = self.cols[self.cur]
        n = c.list.count()
        if not n:
            return
        row = c.list.currentRow()
        self._select(self.cur, row + delta if row >= 0 else 0)

    def move_to(self, which):
        c = self.cols[self.cur]
        if c.list.count():
            self._select(self.cur, 0 if which == 0 else c.list.count() - 1)

    def step_col(self, d):
        nxt = self.cur
        for step in range(1, 4):
            cand = (self.cur + d * step) % 3
            if not self.col_on[cand]:
                continue
            nxt = cand
            if self.full[cand]:
                break
        if self.expanded is not None:
            self.expand(nxt)
        else:
            self._select(nxt, 0)

    def set_col(self, i):
        if not (0 <= i < 3) or not self.col_on[i]:
            return
        if self.expanded is not None:
            self.expand(i)
        else:
            self._select(i, 0)

    def alt_filter(self, i):
        key = ALT_KEYS[i]
        if key == "date":
            self.date_btn.showMenu()
        else:
            self.set_mode(key)

    def expand(self, i):
        self.expanded = i
        self.cur = i
        self.populate(keep_col=True)
        self._select(i, 0)

    def collapse(self, redraw=True):
        if self.expanded is None:
            return
        self.expanded = None
        if redraw:
            self.populate(keep_col=True)
            self._select(self.cur, 0)

    def escape(self):
        if self.panel.isVisible():
            self.close_panel()
        elif self.expanded is not None and self.mode not in ("notes", "clip"):
            self.collapse()
        elif self.mode in ("notes", "clip"):
            self.set_mode("all")
        elif self.edit.text():
            self.edit.clear()
        else:
            self.hide()

    # ---- keys
    def _key(self, ev) -> bool:
        k, m = ev.key(), ev.modifiers()
        ctrl, alt, shift = bool(m & Qt.ControlModifier), bool(m & Qt.AltModifier), bool(m & Qt.ShiftModifier)
        if k == Qt.Key_Escape:
            self.escape(); return True
        if k in (Qt.Key_Down, Qt.Key_Up) and not (ctrl or alt):
            self.step_row(1 if k == Qt.Key_Down else -1); return True
        if k in (Qt.Key_PageDown, Qt.Key_PageUp):
            self.step_row(8 if k == Qt.Key_PageDown else -8); return True
        # Home and End (and Shift + Home/End) belong to the search box, like any text field.
        # Ctrl + Home and Ctrl + End jump to the first and last result.
        if k == Qt.Key_Home and ctrl and not shift:
            self.move_to(0); return True
        if k == Qt.Key_End and ctrl and not shift:
            self.move_to(-1); return True
        if ctrl and k == Qt.Key_Comma:
            self.settings_requested.emit(); return True
        if k == Qt.Key_Tab:
            self.step_col(1); return True
        if k == Qt.Key_Backtab:
            self.step_col(-1); return True
        if ctrl and Qt.Key_1 <= k <= Qt.Key_3:
            self.set_col(k - Qt.Key_1); return True
        if alt and Qt.Key_1 <= k <= Qt.Key_9:
            self.alt_filter(k - Qt.Key_1); return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.act_folder() if ctrl else self.act_primary(); return True
        if ctrl and not shift:
            if k == Qt.Key_E: self.act_reveal_explorer(); return True
            if k == Qt.Key_C and not self.edit.hasSelectedText(): self.act_copy(); return True
            if k == Qt.Key_H: self.show_versions(); return True
            if k == Qt.Key_S: self.begin_save(); return True
            if k == Qt.Key_P: self.act_pin(); return True
            if k == Qt.Key_R: self.toggle_reveal(); return True
            if k == Qt.Key_L: self.edit.setFocus(); self.edit.selectAll(); return True
            if k == Qt.Key_D: self.act_pick(); return True
            if k == Qt.Key_G: self.show_picked_menu(); return True
            if k == Qt.Key_Right:
                self.expand(self.cur); return True
        if k == Qt.Key_Delete:
            if ctrl and shift:
                self.erase_last_clip(); return True
            if self.edit.cursorPosition() >= len(self.edit.text()) and not self.edit.hasSelectedText():
                self.act_delete(); return True
        return False

    # ---- actions
    def entry(self):
        return self.cols[self.cur].entry()

    def toast(self, text, ms=3000):
        self._show_status(text)
        QTimer.singleShot(ms, self._update_status)

    def _show_status(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self._fit_footer_soon()

    def _update_status(self):
        self._show_status(self.index_status)
        self.clip_dot.setVisible(bool(self.index_status) or self.live_box.isVisibleTo(self))
        self.clip.setText("Clipboard on" if self.watcher.active else "Clipboard paused")
        self._fit_footer_soon()

    def _fit_footer_soon(self):
        if not getattr(self, "_fit_pending", False):
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_footer)

    def _fit_footer(self):
        """Fits the bottom bar into the window: first the clipboard note goes, then the keycaps on the
        action buttons, then the live drives. The status text takes what is left and ends in … if needed."""
        self._fit_pending = False
        if not hasattr(self, "footw"):
            return
        avail = self.footw.width() - 24
        acts = [b for b in self.btns.values() if not b.isHidden()]
        clip_on = bool(self.clip.text())
        live_on = bool(self.live_lay.count())
        status_full = self.status.sizeHint().width() if self.status.text() else 0
        status_min = self.status.minimumSizeHint().width() if self.status.text() else 0

        def need(compact, clip, live, full=False):
            for b in acts + [self.picked_btn]:
                b.set_compact(compact)
            w = self.picked_btn.sizeHint().width() + 17 + sum(b.sizeHint().width() + 2 for b in acts) + 16
            w += status_full if full else status_min
            if live:
                w += self.live_box.sizeHint().width() + 16
            if clip:
                w += self.clip.sizeHint().width() + 16
            if self.week.isVisibleTo(self):
                w += self.week.sizeHint().width() + 8
            return w
        plan = (False, clip_on, live_on)
        for cand in ((False, clip_on, live_on, True), (False, False, live_on, True), (True, False, live_on, True),
                     (True, False, live_on, False), (True, False, False, False)):
            plan = cand
            if need(*cand) <= avail:
                break
        compact, clip, live, _ = plan
        need(compact, clip, live)
        self.clip.setVisible(clip); self.clip_dot.setVisible(clip and (bool(self.status.text()) or live))
        self.live_box.setVisible(live); self.live_dot.setVisible(live and bool(self.status.text()))

    def eventFilter(self, obj, ev):  # noqa: F811  (the bottom bar's resize, then the search box keys)
        if obj is getattr(self, "footw", None) and ev.type() == QEvent.Resize:
            self._fit_footer_soon()
            return False
        if obj is self.edit and ev.type() == QEvent.KeyPress and self._key(ev):
            return True
        return QWidget.eventFilter(self, obj, ev)

    def set_index_status(self, text):
        self.index_status = text
        self._update_status()

    def _update_actions(self):
        e = self.entry()
        show = {k: False for k in self.btns}
        if e and e["type"] == "file":
            show.update(open=True, folder=True, copy=True, versions=True, pick=True)
        elif e and e["type"] == "folder":
            show.update(open=True, folder=True, copy=True, pick=True)
        elif e and e["type"] == "note":
            show.update(open=True, delete=True)
            if e["kind"] == "secret": show["reveal"] = True
            if e["kind"] == "clip": show["pin"] = True
        elif e and e["type"] == "more":
            show["open"] = True
        for k, b in self.btns.items():
            b.setVisible(show[k])
        if e and e["type"] == "note":
            self.btns["open"].setText("Copy")
        elif e and e["type"] == "more":
            self.btns["open"].setText("Show all")
        elif e and e["type"] == "folder":
            self.btns["open"].setText("Open in Explorer")
        else:
            self.btns["open"].setText("Open")
        if e and e["type"] == "folder":
            self.btns["folder"].setText("Show in parent")
        else:
            self.btns["folder"].setText("Open folder")
        target = self.pick_target(e)
        self.btns["pick"].setText("Unpick folder" if target and self.is_picked(target) else "Pick folder")
        self._fit_footer_soon()

    def set_clipboard(self, text, private=False):
        self.watcher.suppress(1.5)
        md = QMimeData(); md.setText(text)
        if private:
            try:
                md.setData('application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"', b"1")
            except Exception:
                pass
        QGuiApplication.clipboard().setMimeData(md)

    def act_primary(self):
        e = self.entry()
        if not e:
            return
        if e["type"] == "more":
            self.expand(self.cur); return
        if e["type"] == "folder":
            self.open_folder_path(e["path"], mark=True); return
        if e["type"] == "file":
            if not os.path.exists(e["path"]):
                self.toast("File not found. Is the drive connected?"); return
            try:
                winutil.open_path(e["path"])
                search.mark_opened(self.conn, e["path"])
                self.hide()
            except OSError as ex:
                self.toast(f"Could not open: {ex}")
            return
        try:
            body = self.notes.body_of(e["id"])
        except OSError as ex:
            self.toast(str(ex)); return
        secret = e["kind"] == "secret"
        self.set_clipboard(body, private=secret)
        if secret:
            secs = int(self.cfg["secret_clipboard_seconds"])
            self.toast(f"Copied. Clipboard clears in {secs} s")
            QTimer.singleShot(secs * 1000, lambda b=body: self._clear_if_same(b))
        else:
            self.toast("Copied")

    def _clear_if_same(self, body):
        cb = QGuiApplication.clipboard()
        if cb.text() == body:
            self.watcher.suppress(1.5)
            cb.clear()

    def act_folder(self):
        e = self.entry()
        if e and e["type"] == "folder":
            winutil.reveal_in_explorer(e["path"]); self.hide(); return
        if e and e["type"] == "file":
            try:
                winutil.open_folder(e["path"]); self.hide()
            except OSError as ex:
                self.toast(f"Could not open folder: {ex}")

    def act_reveal_explorer(self):
        e = self.entry()
        if e and e["type"] in ("file", "folder"):
            winutil.reveal_in_explorer(e["path"]); self.hide()

    def act_copy(self):
        e = self.entry()
        if not e:
            return
        if e["type"] in ("file", "folder"):
            self.set_clipboard(e["path"]); self.toast("Path copied")
        elif e["type"] == "note":
            self.act_primary()

    def act_pin(self):
        e = self.entry()
        if e and e["type"] == "note" and e["kind"] == "clip":
            self.notes.pin(e["id"]); self.toast("Kept as a note"); self.run_search()

    def toggle_reveal(self):
        e = self.entry()
        if not e or e["type"] != "note" or e["kind"] != "secret":
            return
        item = self.cols[self.cur].list.currentItem()
        if e.get("revealed") is not None:
            e["revealed"] = None
        else:
            try:
                e["revealed"] = self.notes.body_of(e["id"]).replace("\n", " ")
            except OSError as ex:
                self.toast(str(ex)); return
        item.setData(Qt.UserRole, e)
        self.cols[self.cur].list.viewport().update()

    def act_delete(self):
        e = self.entry()
        if not e or e["type"] != "note":
            if e and e["type"] in ("file", "folder"):
                self.toast("Files and folders are never deleted from here")
            return
        if e["kind"] == "clip" or self._del_armed == e["id"]:
            self.notes.delete(e["id"]); self._del_armed = None
            self._want_row = self.cols[self.cur].list.currentRow()
            self.run_search(); self.toast("Deleted")
        else:
            self._del_armed = e["id"]
            self.toast("Press Del again to delete this note")
            QTimer.singleShot(3500, lambda: setattr(self, "_del_armed", None))

    def erase_last_clip(self):
        if self.notes.delete_last_clip():
            self.run_search(); self.toast("Last clipboard item erased")
        else:
            self.toast("No clipboard items")

    def show_versions(self):
        e = self.entry()
        if not e or e["type"] != "file":
            return
        menu = self._menu()
        hist = search.file_history(self.conn, e["id"])
        head = menu.addAction(f"History of {e['name']}"); head.setEnabled(False)
        for h in hist[:12]:
            a = menu.addAction(f"v{h['version']}   {dt.datetime.fromtimestamp(h['mtime']):%d %b %Y %H:%M}   {fmt_size(h['size'])}"); a.setEnabled(False)
        sims = search.similar_files(self.conn, e)
        if sims:
            menu.addSeparator()
            s = menu.addAction("Similar files, newest first"); s.setEnabled(False)
            for f in sims:
                label = f"{dt.datetime.fromtimestamp(f['mtime']):%d %b %Y}   {f['name']}   {os.path.dirname(f['path'])}"
                menu.addAction(label, lambda p=f["path"]: self._open_path(p))
        self._modal = True
        c = self.cols[self.cur]
        rect = c.list.visualItemRect(c.list.currentItem())
        menu.exec(c.list.viewport().mapToGlobal(QPoint(rect.left() + 40, rect.bottom())))
        self._modal = False
        self.edit.setFocus()

    def _open_path(self, p):
        try:
            winutil.open_path(p); search.mark_opened(self.conn, p); self.hide()
        except OSError as ex:
            self.toast(str(ex))

    # ---- week badge
    def _update_week(self):
        text, tip = week_label(self.cfg)
        self.week.setText(text); self.week.setToolTip(tip)

    # ---- picked folders: a short list you choose yourself, saved in config.json
    def picked(self):
        out = []
        for f in self.cfg.get("picked_folders", []) or []:
            if isinstance(f, str):
                f = {"path": f}
            path = config.norm_folder(f.get("path", ""))
            if path:
                out.append({"path": path, "name": (f.get("name") or "").strip()})
        return out

    def is_picked(self, path):
        key = config.norm_folder(path).lower()
        return any(f["path"].lower() == key for f in self.picked())

    def pick_target(self, e):
        """The folder that Ctrl+D picks: a folder row itself, or the folder a file is in."""
        if not e:
            return None
        if e.get("type") == "folder":
            return e["path"]
        if e.get("type") == "file":
            return e.get("folder") or os.path.dirname(e["path"])
        return None

    def _save_picked(self, items):
        self.cfg["picked_folders"] = items
        try:
            config.update_user_file({"picked_folders": items}, config.config_path_of(self.cfg))
        except OSError as ex:
            self.toast(f"Could not save picked folders: {ex}")
            return False
        return True

    def toggle_pick(self, path):
        path = config.norm_folder(path)
        if not path:
            return
        items = self.picked()
        if self.is_picked(path):
            items = [f for f in items if f["path"].lower() != path.lower()]
            if self._save_picked(items):
                self.toast(f"Removed from picked folders: {path}")
        else:
            items.append({"path": path, "name": ""})
            if self._save_picked(items):
                self.toast(f"Picked: {path}   ·   Ctrl+G opens the list")
        self._refresh_picked_marks()
        self._update_actions()

    def _refresh_picked_marks(self):
        for c in self.cols:
            for i in range(c.list.count()):
                it = c.list.item(i); e = it.data(Qt.UserRole)
                if e and e.get("type") == "folder":
                    e["picked"] = self.is_picked(e["path"]); it.setData(Qt.UserRole, e)
            c.list.viewport().update()

    def act_pick(self):
        target = self.pick_target(self.entry())
        if target:
            self.toggle_pick(target)
        else:
            self.toast("Select a file or folder first")

    def _is_network(self, path):
        low = path.lower()
        if low.startswith(("\\\\", "//")):
            return True
        for f in self.cfg.get("folders", []):
            root = config.norm_folder(f.get("path", "")).lower()
            if f.get("source") == "network" and root and low.startswith(root):
                return True
        return False

    def build_picked_menu(self):
        t = self.t
        m = self._menu()
        items = self.picked()
        if not items:
            a = m.addAction("No picked folders yet"); a.setEnabled(False)
        fm = QFontMetrics(m.font())
        icons = {False: folder_icon(t["t3"]), True: folder_icon(t["t3"])}
        for f in items:
            name = f["name"] or leaf(f["path"])
            shown = fm.elidedText(f["path"], Qt.ElideMiddle, 320)
            a = m.addAction(icons[self._is_network(f["path"])], f"{name}\t{shown}")
            a.setToolTip(f["path"])
            a.triggered.connect(lambda _=False, p=f["path"]: self.open_folder_path(p))
        m.addSeparator()
        target = self.pick_target(self.entry())
        if target:
            label = ("Unpick " if self.is_picked(target) else "Pick ") + leaf(target)
            m.addAction(label + "\tCtrl+D", lambda p=target: self.toggle_pick(p))
        m.addAction("Manage picked folders…", self.open_picked_settings)
        m.aboutToShow.connect(lambda: setattr(self, "_modal", True))
        m.aboutToHide.connect(lambda: (setattr(self, "_modal", False), self.edit.setFocus()))
        return m

    def show_picked_menu(self):
        m = self.build_picked_menu()
        self._picked_menu = m  # kept for tests
        b = self.picked_btn
        h = m.sizeHint().height()
        pos = b.mapToGlobal(QPoint(0, -h - 4))
        if pos.y() < 0:
            pos = b.mapToGlobal(QPoint(0, b.height() + 4))
        m.popup(pos)

    def open_picked_settings(self):
        self.settings_tab = "Picked folders"
        self.settings_requested.emit()

    def open_folder_path(self, path, mark=False):
        """Opens a folder in Explorer (or the default file manager). Works for Z:, Y: and \\\\server paths."""
        try:
            winutil.open_path(path)
        except OSError:
            self.toast("Folder not reachable. Is the drive connected?"); return
        if mark:
            search.mark_opened(self.conn, path)
        self.hide()

    # ---- right-click on a result
    def _context_menu(self, col, pos):
        it = col.list.itemAt(pos)
        if it is None:
            return
        col.list.setCurrentItem(it)
        self.cur = self.cols.index(col)
        self._select(self.cur, col.list.row(it))
        m = self.build_context_menu(it.data(Qt.UserRole))
        if m is None:
            return
        self._modal = True
        m.exec(col.list.viewport().mapToGlobal(pos))
        self._modal = False
        self.edit.setFocus()

    def build_context_menu(self, e):
        if not e or e.get("type") == "more":
            return None
        m = self._menu()
        if e["type"] == "folder":
            m.addAction("Open in Explorer\tEnter", self.act_primary)
            m.addAction("Show in parent folder\tCtrl+Enter", self.act_folder)
            m.addAction("Copy path\tCtrl+C", self.act_copy)
        elif e["type"] == "file":
            m.addAction("Open\tEnter", self.act_primary)
            m.addAction("Open folder\tCtrl+Enter", self.act_folder)
            m.addAction("Show in Explorer\tCtrl+E", self.act_reveal_explorer)
            m.addAction("Copy path\tCtrl+C", self.act_copy)
            m.addAction("Versions and similar\tCtrl+H", self.show_versions)
        else:
            m.addAction("Copy\tEnter", self.act_primary)
            if e["kind"] == "clip":
                m.addAction("Keep forever\tCtrl+P", self.act_pin)
            m.addAction("Delete\tDel", self.act_delete)
        target = self.pick_target(e)
        if target:
            m.addSeparator()
            base = leaf(target)
            if self.is_picked(target):
                m.addAction(f"Remove {base} from picked folders\tCtrl+D", lambda p=target: self.toggle_pick(p))
            else:
                what = "this folder" if e["type"] == "folder" else f"folder {base}"
                m.addAction(f"Add {what} to picked folders\tCtrl+D", lambda p=target: self.toggle_pick(p))
        return m

    # ---- notes
    def begin_save(self):
        text = self.edit.text().strip()
        if not text:
            text = QGuiApplication.clipboard().text() or ""
        self.panel.open_with(text)

    def close_panel(self):
        self.panel.hide(); self.edit.setFocus()

    def _save_note(self, d):
        try:
            self.notes.add(d["body"], d["title"], d["tags"], secret=d["secret"])
        except OSError as ex:
            self.toast(f"Could not save: {ex}"); return
        self.panel.hide()
        if self.edit.text().strip() == d["body"].strip():
            self.edit.clear()
        self.run_search()
        self.edit.setFocus()
        self.toast("Saved as a secret note" if d["secret"] else "Saved")

    def _clip_captured(self):
        if self.isVisible():
            self.timer.start()
