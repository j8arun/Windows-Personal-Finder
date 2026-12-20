"""The pop-up window. Focus always stays in the search box, so every key works
at any time: arrows move through results, Tab changes column, Enter opens."""
import datetime as dt
import logging
import os
import re
import time

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget, QGraphicsDropShadowEffect,
)

from . import daterange, search, winutil
from .search import TYPE_EXTS

log = logging.getLogger("ui")

SHADOW = 22  # transparent margin that holds the drop shadow

LIGHT = dict(bg="#eceef2", surface="#f6f7f9", surface2="#e6e8ed", fg="#1d1d1f", muted="#6e6e73", line="#d5d8de",
             field="#ffffff", accent="#0066cc", btn="#0066cc", btnhover="#0059b3", ring="#8fbaf2", selsoft="#e1ecfb",
             group="#ffffff", local="#0b63ce", net="#a85a08", ppt="#c2410c", xls="#15803d", doc="#0b63ce",
             pdf="#c81e1e", txt="#5f6b7a", key="#a85a08", sel="#dbe8ff")
DARK = dict(bg="#1c1c1e", surface="#252527", surface2="#313134", fg="#f5f5f7", muted="#a1a1a6", line="#3b3b3f",
            field="#2c2c2f", accent="#4ea1ff", btn="#0060c7", btnhover="#006ee0", ring="#2b5d99", selsoft="#1d2f48",
            group="#2a2a2d", local="#6aa9ff", net="#ffc24d", ppt="#ff8a4c", xls="#4cd38a", doc="#6aa9ff",
            pdf="#ff6b6b", txt="#a7b0bc", key="#ffc24d", sel="#1a3253")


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
    t = theme()
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(t["accent"]))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(2, 2, size - 4, size - 4, size * 0.22, size * 0.22)
    f = QFont("Segoe UI", int(size * 0.42), QFont.Bold)
    p.setFont(f)
    p.setPen(QColor("#ffffff" if t is LIGHT else "#08201d"))
    p.drawText(QRect(0, 0, size, size), Qt.AlignCenter, "F")
    p.end()
    return QIcon(pm)


def fmt_date(ts) -> str:
    if not ts:
        return ""
    d = dt.datetime.fromtimestamp(ts)
    today = dt.date.today()
    if d.date() == today:
        return "Today " + d.strftime("%H:%M")
    if d.date() == today - dt.timedelta(days=1):
        return "Yesterday"
    return d.strftime("%d %b") if d.year == today.year else d.strftime("%d %b %Y")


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
    def __init__(self, t, parent=None):
        super().__init__(parent)
        self.t = t
        self.terms = []
        self.revealed = {}

    def sizeHint(self, option, index):
        e = index.data(Qt.UserRole)
        return QSize(option.rect.width(), 34 if e and e.get("type") == "more" else 54)

    def _tag(self, e):
        t = self.t
        if e["type"] == "file":
            ext = e["ext"]
            if ext.startswith(".ppt"): return "PPT", t["ppt"]
            if ext in (".xls", ".xlsx", ".xlsm", ".csv"): return "XLS", t["xls"]
            if ext.startswith(".doc"): return "DOC", t["doc"]
            if ext == ".pdf": return "PDF", t["pdf"]
            return ext[1:4].upper() or "FILE", t["txt"]
        k = e["kind"]
        return {"secret": ("KEY", t["key"]), "note": ("NOTE", t["accent"]), "clip": ("CLIP", t["local"])}[k]

    def paint(self, p, opt, idx):
        e = idx.data(Qt.UserRole)
        if not e:
            return
        t = self.t
        r = opt.rect
        sel = bool(opt.state & QStyle.State_Selected)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if sel:
            p.setPen(Qt.NoPen); p.setBrush(QColor(t["sel"]))
            p.drawRoundedRect(QRect(r.left() + 6, r.top() + 2, r.width() - 12, r.height() - 4), 9, 9)
        base = QFont(opt.font)
        if e["type"] == "more":
            f = QFont(base); f.setPointSizeF(base.pointSizeF() * 0.95)
            p.setFont(f); p.setPen(QColor(t["accent"]))
            p.drawText(r.adjusted(16, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, f"+ {e['count']} more   ·   Enter to show all")
            p.restore(); return
        label, color = self._tag(e)
        box = QRect(r.left() + 14, r.top() + 13, 28, 28)
        tint = QColor(color); tint.setAlpha(40); p.setPen(Qt.NoPen); p.setBrush(tint); p.drawRoundedRect(box, 8, 8)
        f = QFont(base); f.setPointSizeF(max(6.5, base.pointSizeF() * 0.72)); f.setBold(True)
        p.setFont(f); p.setPen(QColor(color)); p.drawText(box, Qt.AlignCenter, label)

        x0, x1 = r.left() + 52, r.right() - 12
        # date
        f = QFont(base); f.setPointSizeF(base.pointSizeF() * 0.88)
        p.setFont(f); p.setPen(QColor(t["muted"]))
        date = fmt_date(e.get("mtime") if e["type"] == "file" else e.get("updated"))
        dw = QFontMetrics(f).horizontalAdvance(date)
        p.drawText(QRect(x1 - dw, r.top() + 8, dw, 18), Qt.AlignRight | Qt.AlignVCenter, date)
        # name
        title = e["name"] if e["type"] == "file" else e["title"]
        nf = QFont(base); nf.setBold(True)
        fm = QFontMetrics(nf)
        shown = fm.elidedText(title or "", Qt.ElideRight, x1 - x0 - dw - 10)
        p.setFont(nf)
        x = x0
        for seg, hit in spans(shown, self.terms):
            p.setPen(QColor(t["accent"] if hit else t["fg"]))
            w = fm.horizontalAdvance(seg)
            p.drawText(QRect(x, r.top() + 8, w + 2, 18), Qt.AlignLeft | Qt.AlignVCenter, seg)
            x += w
        # second line
        sf = QFont("Consolas"); sf.setPointSizeF(max(7.5, base.pointSizeF() * 0.82))
        p.setFont(sf)
        if e["type"] == "file":
            right = []
            if e.get("version", 1) > 1:
                right.append(f"v{e['version']}")
            if e.get("older"):
                right.append(f"+{e['older']} older")
            rt = "  ".join(right)
            rw = QFontMetrics(sf).horizontalAdvance(rt) if rt else 0
            line = QFontMetrics(sf).elidedText(e["folder"] + os.sep, Qt.ElideMiddle, x1 - x0 - rw - 12)
            p.setPen(QColor(t["muted"])); p.drawText(QRect(x0, r.top() + 28, x1 - x0, 18), Qt.AlignLeft | Qt.AlignVCenter, line)
            if rt:
                p.setPen(QColor(t["accent"])); p.drawText(QRect(x1 - rw, r.top() + 28, rw, 18), Qt.AlignRight | Qt.AlignVCenter, rt)
        else:
            if e["kind"] == "secret":
                shown_body = e.get("revealed")
                body = shown_body if shown_body is not None else "••••••••••"
            elif e["kind"] == "clip":
                body = (e.get("preview") or "").replace("\n", " ")
            else:
                body = (e.get("preview") or "").replace("\n", " ")
            extra = []
            if e.get("tags"):
                extra.append(e["tags"])
            if e["kind"] == "clip" and e.get("source_app"):
                extra.append("from " + e["source_app"])
            line = body + (("   " + "  ".join(extra)) if extra else "")
            line = QFontMetrics(sf).elidedText(line, Qt.ElideRight, x1 - x0)
            p.setPen(QColor(t["muted"])); p.drawText(QRect(x0, r.top() + 28, x1 - x0, 18), Qt.AlignLeft | Qt.AlignVCenter, line)
        p.restore()


class Column(QFrame):
    selected = Signal(object)
    activated = Signal(object)

    def __init__(self, role, title, subtitle, t, delegate):
        super().__init__()
        self.role, self.t = role, t
        self.full = []
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        head = QWidget(); hl = QHBoxLayout(head); hl.setContentsMargins(14, 9, 14, 9); hl.setSpacing(8)
        color = {"local": t["local"], "network": t["net"], "notes": t["accent"]}[role]
        dot = QLabel(); dot.setFixedSize(8, 8); dot.setStyleSheet(f"background:{color};border-radius:4px;")
        self.title = QLabel(title); self.title.setObjectName("colTitle")
        self.sub = QLabel(subtitle); self.sub.setObjectName("colSub")
        self.count = QLabel("0"); self.count.setObjectName("colSub")
        self.back = QPushButton("‹ Back · Esc"); self.back.setObjectName("link"); self.back.setCursor(Qt.PointingHandCursor); self.back.setFocusPolicy(Qt.NoFocus); self.back.hide()
        hl.addWidget(dot); hl.addWidget(self.title); hl.addWidget(self.sub); hl.addStretch(1); hl.addWidget(self.back); hl.addWidget(self.count)
        self.head = head
        self.big = QLabel("0"); self.big.setObjectName("big"); self.big.hide()
        self.hint = QLabel("Tab to open"); self.hint.setObjectName("colSub"); self.hint.hide()
        self.list = QListWidget(); self.list.setFocusPolicy(Qt.NoFocus); self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel); self.list.setItemDelegate(delegate)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection); self.list.setUniformItemSizes(False)
        self.list.itemClicked.connect(lambda it: self.selected.emit(self))
        self.list.itemDoubleClicked.connect(lambda it: self.activated.emit(it.data(Qt.UserRole)))
        self.empty = QLabel(""); self.empty.setObjectName("empty"); self.empty.setWordWrap(True); self.empty.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(head); lay.addWidget(self.big); lay.addWidget(self.hint); lay.addWidget(self.list, 1); lay.addWidget(self.empty, 1)
        self.empty.hide()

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

    def __init__(self):
        super().__init__()
        self.setObjectName("savePanel")
        lay = QVBoxLayout(self); lay.setContentsMargins(16, 10, 16, 12); lay.setSpacing(8)
        def row(label, w):
            h = QHBoxLayout(); l = QLabel(label); l.setFixedWidth(64); l.setObjectName("colSub"); h.addWidget(l); h.addWidget(w, 1); lay.addLayout(h)
        self.title = QLineEdit(); self.title.setPlaceholderText("Title (optional, taken from the first line)")
        self.body = QPlainTextEdit(); self.body.setFixedHeight(76); self.body.setTabChangesFocus(True)
        self.tags = QLineEdit(); self.tags.setPlaceholderText("Tags, separated by spaces")
        row("Title", self.title); row("Content", self.body); row("Tags", self.tags)
        h = QHBoxLayout()
        self.secret = QCheckBox("Secret: encrypt the content, search by title and tags only")
        self.save_btn = QPushButton("Save  Ctrl+S"); self.save_btn.setObjectName("primary"); self.save_btn.setFocusPolicy(Qt.NoFocus)
        self.cancel_btn = QPushButton("Cancel  Esc"); self.cancel_btn.setFocusPolicy(Qt.NoFocus)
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
            local, net = search.split_columns(entries)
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
        outer = QVBoxLayout(self); outer.setContentsMargins(SHADOW, SHADOW - 6, SHADOW, SHADOW + 6); outer.setSpacing(0)
        self.card = QFrame(); self.card.setObjectName("card")
        sh = QGraphicsDropShadowEffect(self.card); sh.setBlurRadius(SHADOW * 1.6); sh.setOffset(0, 6)
        sh.setColor(QColor(0, 0, 0, 110 if t is DARK else 70))
        self.card.setGraphicsEffect(sh)
        outer.addWidget(self.card)
        root = QVBoxLayout(self.card); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        top = QHBoxLayout(); top.setContentsMargins(16, 12, 12, 10); top.setSpacing(10)
        self.edit = QLineEdit(); self.edit.setObjectName("search")
        self.edit.setPlaceholderText("Search files and notes. Use * and ?   e.g. WIP*.pptx q3")
        self.send = QPushButton("Send  Ctrl+S"); self.send.setObjectName("primary"); self.send.setFocusPolicy(Qt.NoFocus)
        self.send.setToolTip("Save what you typed, or the clipboard, as a note")
        self.send.clicked.connect(self.begin_save)
        self.gear = QPushButton("⚙"); self.gear.setObjectName("gear"); self.gear.setFocusPolicy(Qt.NoFocus); self.gear.setCursor(Qt.PointingHandCursor)
        self.gear.setToolTip("Settings  Ctrl+,"); self.gear.clicked.connect(self.settings_requested.emit)
        top.addWidget(self.edit, 1); top.addWidget(self.send); top.addWidget(self.gear)
        root.addLayout(top)

        self.panel = SavePanel(); self.panel.saved.connect(self._save_note); self.panel.cancelled.connect(self.close_panel)
        root.addWidget(self.panel)

        chips = QHBoxLayout(); chips.setContentsMargins(16, 0, 16, 0); chips.setSpacing(16)
        self.chip_btns = {}
        for key, label in CHIPS:
            b = QPushButton(label); b.setObjectName("chip"); b.setCheckable(True); b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            self.chip_btns[key] = b; chips.addWidget(b)
            if key == "recent":
                self.date_btn = QToolButton(); self.date_btn.setObjectName("chip"); self.date_btn.setText("Date ▾")
                self.date_btn.setPopupMode(QToolButton.InstantPopup); self.date_btn.setFocusPolicy(Qt.NoFocus)
                self.date_btn.setMenu(self._date_menu()); chips.addWidget(self.date_btn)
        chips.addStretch(1)
        self.chip_btns["all"].setChecked(True)
        chipw = QWidget(); chipw.setLayout(chips); chipw.setObjectName("chipRow")
        root.addWidget(chipw)

        self.delegate = ResultDelegate(t)
        locs = [f["path"].rstrip("\\/") or f["path"] for f in self.cfg["folders"] if f.get("enabled", True) and f.get("source", "local") != "network"]
        nets = [f["path"].rstrip("\\/") or f["path"] for f in self.cfg["folders"] if f.get("enabled", True) and f.get("source") == "network"]
        self.cols = [
            Column("local", "Local", "  ".join(locs), t, self.delegate),
            Column("network", "Network", "  ".join(nets), t, self.delegate),
            Column("notes", "Notes", "", t, self.delegate),
        ]
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0)
        for i, c in enumerate(self.cols):
            c.setVisible(self.col_on[i])
            c.selected.connect(self._clicked); c.activated.connect(lambda e: self.act_primary())
            c.back.clicked.connect(self.collapse)
            body.addWidget(c, 1)
        self.colbox = QWidget(); self.colbox.setLayout(body); self.colbox.setObjectName("colbox")
        root.addWidget(self.colbox, 1)

        foot = QHBoxLayout(); foot.setContentsMargins(12, 6, 12, 6); foot.setSpacing(6)
        self.actions = QHBoxLayout(); self.actions.setSpacing(6)
        self.btns = {}
        for key, label in [("open", "Open  ⏎"), ("folder", "Open folder  Ctrl+⏎"), ("copy", "Copy path  Ctrl+C"), ("versions", "Versions  Ctrl+H"),
                           ("reveal", "Reveal  Ctrl+R"), ("pin", "Keep forever  Ctrl+P"), ("delete", "Delete  Del")]:
            b = QPushButton(label); b.setObjectName("act"); b.setFocusPolicy(Qt.NoFocus); b.setCursor(Qt.PointingHandCursor)
            self.btns[key] = b; self.actions.addWidget(b)
        self.btns["open"].clicked.connect(self.act_primary); self.btns["folder"].clicked.connect(self.act_folder)
        self.btns["copy"].clicked.connect(self.act_copy); self.btns["versions"].clicked.connect(self.show_versions)
        self.btns["reveal"].clicked.connect(self.toggle_reveal); self.btns["pin"].clicked.connect(self.act_pin)
        self.btns["delete"].clicked.connect(self.act_delete)
        foot.addLayout(self.actions); foot.addStretch(1)
        self.status = QLabel(""); self.status.setObjectName("status"); foot.addWidget(self.status)
        self.footw = QWidget(); self.footw.setLayout(foot); self.footw.setObjectName("foot")
        root.addWidget(self.footw)

    def _style(self):
        t = self.t
        fam = str(self.cfg.get("font", "Calibri")).replace("'", "")
        self.setFont(QFont(fam))
        self.setStyleSheet(f"""
        FinderWindow {{ background:transparent; }}
        QFrame#card {{ background:{t['surface']}; border:1px solid {t['line']}; border-radius:16px; }}
        QWidget {{ color:{t['fg']}; font-family:'{fam}','Segoe UI Variable Text','Segoe UI'; font-size:{self.cfg.get('font_size', 11)}pt; }}
        QToolTip {{ background:{t['field']}; color:{t['fg']}; border:1px solid {t['line']}; border-radius:6px; padding:4px 8px; }}
        QLineEdit#search {{ background:{t['field']}; border:1px solid {t['line']}; border-radius:12px; padding:8px 14px;
                            font-size:{int(self.cfg.get('font_size', 11)) + 5}pt; selection-background-color:{t['accent']}; selection-color:#ffffff; }}
        QLineEdit#search:focus {{ border:2px solid {t['ring']}; padding:7px 13px; }}
        QPushButton#primary {{ background:{t['btn']}; color:#ffffff; border:0; border-radius:11px; padding:9px 18px; font-weight:600; }}
        QPushButton#primary:hover {{ background:{t['btnhover']}; }}
        QPushButton#primary:pressed {{ background:{t['btn']}; padding-top:10px; padding-bottom:8px; }}
        QPushButton#gear {{ background:{t['field']}; border:1px solid {t['line']}; border-radius:11px; padding:5px 11px; color:{t['muted']}; font-size:14pt; }}
        QPushButton#gear:hover {{ background:{t['surface2']}; color:{t['fg']}; }}
        QWidget#chipRow {{ background:transparent; border:0; border-bottom:1px solid {t['line']}; }}
        QPushButton#chip, QToolButton#chip {{ background:transparent; border:1px solid transparent; border-radius:8px; padding:4px 12px;
                                              margin:4px 0 8px 0; color:{t['fg']}; font-weight:500; }}
        QPushButton#chip:hover, QToolButton#chip:hover {{ background:{t['surface2']}; }}
        QPushButton#chip:checked {{ background:{t['field']}; border:1px solid {t['line']}; font-weight:600; }}
        QToolButton#chip::menu-indicator {{ image:none; }}
        QToolButton#chip[active="true"] {{ background:{t['selsoft']}; color:{t['accent']}; border:1px solid transparent; }}
        QFrame {{ background:transparent; }}
        Column {{ border-right:1px solid {t['line']}; }}
        QLabel#colTitle {{ font-weight:600; color:{t['fg']}; }}
        QLabel#colSub {{ font-size:{max(8, int(self.cfg.get('font_size', 11)) - 2)}pt; color:{t['muted']}; }}
        QLabel#big {{ font-size:18pt; font-weight:600; padding:0 14px; }}
        QLabel#empty {{ color:{t['muted']}; padding:14px; }}
        QLabel#status {{ color:{t['muted']}; font-size:{max(8, int(self.cfg.get('font_size', 11)) - 2)}pt; }}
        QPushButton#link {{ background:transparent; border:0; color:{t['accent']}; font-weight:500; }}
        QPushButton#act {{ background:{t['field']}; border:1px solid {t['line']}; border-radius:8px; padding:4px 10px;
                           font-size:{max(8, int(self.cfg.get('font_size', 11)) - 2)}pt; }}
        QPushButton#act:hover {{ background:{t['surface2']}; }}
        QPushButton#act:pressed {{ background:{t['selsoft']}; }}
        QWidget#foot {{ background:{t['bg']}; border-top:1px solid {t['line']}; border-bottom-left-radius:15px; border-bottom-right-radius:15px; }}
        QFrame#savePanel {{ background:{t['bg']}; border-bottom:1px solid {t['line']}; }}
        QFrame#savePanel QLineEdit, QFrame#savePanel QPlainTextEdit {{ background:{t['field']}; border:1px solid {t['line']}; border-radius:8px; padding:5px 9px; }}
        QFrame#savePanel QLineEdit:focus, QFrame#savePanel QPlainTextEdit:focus {{ border:2px solid {t['ring']}; padding:4px 8px; }}
        QListWidget {{ background:transparent; outline:0; }}
        QScrollBar:vertical {{ width:9px; background:transparent; margin:2px; }}
        QScrollBar::handle:vertical {{ background:{t['line']}; border-radius:3px; min-height:30px; }}
        QScrollBar::handle:vertical:hover {{ background:{t['muted']}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
        QMenu {{ background:{t['field']}; border:1px solid {t['line']}; border-radius:10px; padding:5px; }}
        QMenu::item {{ padding:5px 22px 5px 12px; border-radius:6px; }}
        QMenu::item:selected {{ background:{t['btn']}; color:#ffffff; }}
        QMenu::item:disabled {{ color:{t['muted']}; }}
        QMenu::separator {{ height:1px; background:{t['line']}; margin:4px 8px; }}
        """)

    def _date_menu(self):
        m = QMenu(self)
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
        self.date_btn.setText(("Date: " + q.date[2] + " ▾") if q.date else "Date ▾")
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
            limit = self.cfg["rows_expanded"] if self.expanded == i else cap
            shown = data[:limit]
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
    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == QEvent.KeyPress and self._key(ev):
            return True
        return super().eventFilter(obj, ev)

    def _key(self, ev) -> bool:
        k, m = ev.key(), ev.modifiers()
        ctrl, alt, shift = bool(m & Qt.ControlModifier), bool(m & Qt.AltModifier), bool(m & Qt.ShiftModifier)
        if k == Qt.Key_Escape:
            self.escape(); return True
        if k in (Qt.Key_Down, Qt.Key_Up) and not (ctrl or alt):
            self.step_row(1 if k == Qt.Key_Down else -1); return True
        if k in (Qt.Key_PageDown, Qt.Key_PageUp):
            self.step_row(8 if k == Qt.Key_PageDown else -8); return True
        if k == Qt.Key_Home and not shift:
            self.move_to(0); return True
        if k == Qt.Key_End and not shift:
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
        self.status.setText(text)
        QTimer.singleShot(ms, self._update_status)

    def _update_status(self):
        parts = []
        if self.index_status:
            parts.append(self.index_status)
        parts.append("Clipboard on" if self.watcher.active else "Clipboard paused")
        self.status.setText("   ·   ".join(parts))

    def set_index_status(self, text):
        self.index_status = text
        self._update_status()

    def _update_actions(self):
        e = self.entry()
        show = {k: False for k in self.btns}
        if e and e["type"] == "file":
            show.update(open=True, folder=True, copy=True, versions=True)
        elif e and e["type"] == "note":
            show.update(open=True, delete=True)
            if e["kind"] == "secret": show["reveal"] = True
            if e["kind"] == "clip": show["pin"] = True
        elif e and e["type"] == "more":
            show["open"] = True
        for k, b in self.btns.items():
            b.setVisible(show[k])
        if e and e["type"] == "note":
            self.btns["open"].setText("Copy  ⏎")
        elif e and e["type"] == "more":
            self.btns["open"].setText("Show all  ⏎")
        else:
            self.btns["open"].setText("Open  ⏎")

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
        if e and e["type"] == "file":
            try:
                winutil.open_folder(e["path"]); self.hide()
            except OSError as ex:
                self.toast(f"Could not open folder: {ex}")

    def act_reveal_explorer(self):
        e = self.entry()
        if e and e["type"] == "file":
            winutil.reveal_in_explorer(e["path"]); self.hide()

    def act_copy(self):
        e = self.entry()
        if not e:
            return
        if e["type"] == "file":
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
            if e and e["type"] == "file":
                self.toast("Files are never deleted from here")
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
        menu = QMenu(self)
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
