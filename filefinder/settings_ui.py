"""Settings window: change everything without touching config.json.

The dialog edits a copy of the values, writes them to config.json (keeping any
keys it does not know about) and then asks the app to restart so they apply.
"""
import json
import logging
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import config, schedule, usn_service as usnsvc, winutil

log = logging.getLogger("settings")

SCHEDULES = ["daily 19:15", "weekly fri 19:30", "hourly", "manual"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_open = []  # keeps the dialog alive while it is shown


def read_user_file(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def lines(text: str) -> list:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


class SettingsDialog(QDialog):
    saved = Signal()

    def __init__(self, cfg: dict, path: Path = None, parent=None, tab: str = None):
        super().__init__(parent)
        self.cfg = cfg
        self.path = Path(path) if path else config.CONFIG_PATH
        self.setWindowTitle("File finder settings")
        self.setMinimumSize(760, 560)
        self.setModal(True)
        self._style()
        root = QVBoxLayout(self); root.setContentsMargins(16, 14, 16, 14); root.setSpacing(12)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._tab_folders()
        self._tab_picked()
        self._tab_look()
        self._tab_search()
        self._tab_clip()
        self._tab_keys()
        row = QHBoxLayout()
        self.msg = QLabel(""); self.msg.setObjectName("msg")
        row.addWidget(self.msg, 1)
        reset = QPushButton("Reset to defaults"); reset.clicked.connect(self._reset)
        cancel = QPushButton("Cancel"); cancel.clicked.connect(self.reject)
        ok = QPushButton("Save and restart"); ok.setObjectName("primary"); ok.setDefault(True); ok.clicked.connect(self._save)
        for b in (reset, cancel, ok):
            row.addWidget(b)
        root.addLayout(row)
        self._load(cfg)
        if tab:
            self.show_tab(tab)

    def show_tab(self, title: str):
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == title:
                self.tabs.setCurrentIndex(i)

    # ---- look
    def _style(self):
        """0.1.7: same quiet look as the finder. Grey surfaces, tabs like the finder's filters,
        a near-black (light) or off-white (dark) Save button, amber edge on the field you type in."""
        from . import look
        from .ui import theme
        t = theme()
        look.load_fonts()
        mono = look.mono_family()
        fam = str(self.cfg.get("font", "Calibri")).replace("'", "")
        fs = float(self.cfg.get("font_size", 11))
        small = max(7.5, round(fs * 0.82, 1))
        look.quiet_palette(self, t)
        self.setStyleSheet(f"""
        QDialog {{ background:{t['chrome']}; }}
        QWidget {{ color:{t['t1']}; font-family:'{fam}','Segoe UI Variable Text','Segoe UI'; font-size:{fs}pt; }}
        QTabWidget::tab-bar {{ alignment:left; left:4px; }}
        QTabWidget::pane {{ background:{t['win']}; border:1px solid {t['line2']}; border-radius:12px; top:-1px; }}
        QTabBar::tab {{ background:transparent; border:1px solid transparent; border-radius:6px; padding:4px 12px; margin:2px 2px 10px 2px;
                        color:{t['t2']}; font-size:{fs * 0.93:.1f}pt; }}
        QTabBar::tab:hover {{ background:{t['raised']}; color:{t['t1']}; }}
        QTabBar::tab:selected {{ background:{t['win'] if t['name'] == 'light' else t['raised']}; border:1px solid {t['line2']}; color:{t['t1']}; font-weight:500; }}
        QLabel {{ background:transparent; }}
        QLineEdit, QPlainTextEdit, QSpinBox, QComboBox, QFontComboBox {{ background:{t['win']}; border:1px solid {t['line2']}; border-radius:8px; padding:4px 8px;
                                                                         selection-background-color:{t['mark']}; selection-color:{t['t1']}; }}
        QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus, QFontComboBox:focus {{ border:1px solid {t['accent']}; }}
        QLineEdit:disabled, QComboBox:disabled {{ color:{t['t3']}; background:{t['chrome']}; }}
        QComboBox::drop-down {{ border:0; width:24px; }}
        QComboBox::down-arrow {{ image:url({look.icon_file("chevron-down", t["t3"])}); width:12px; height:12px; }}
        QSpinBox::up-button, QSpinBox::down-button {{ border:0; width:18px; background:transparent; }}
        QSpinBox::up-arrow {{ image:url({look.icon_file("chevron-up", t["t3"], 10)}); width:10px; height:10px; }}
        QSpinBox::down-arrow {{ image:url({look.icon_file("chevron-down", t["t3"], 10)}); width:10px; height:10px; }}
        QComboBox QAbstractItemView {{ background:{t['pop']}; border:1px solid {t['line2']}; border-radius:8px; padding:4px; outline:0;
                                       selection-background-color:{t['raised']}; selection-color:{t['t1']}; }}
        QTableWidget {{ background:{t['win']}; border:1px solid {t['line']}; border-radius:10px; gridline-color:transparent;
                        selection-background-color:{t['raised']}; selection-color:{t['t1']}; outline:0; }}
        QTableWidget::item {{ border-bottom:1px solid {t['line']}; padding:0 6px; }}
        QTableWidget QComboBox {{ padding:2px 6px; min-width:84px; margin:4px 2px; }}
        QTableWidget QLineEdit {{ font-family:'{mono}'; }}
        QHeaderView::section {{ background:{t['win']}; color:{t['t3']}; border:0; border-bottom:1px solid {t['line']}; padding:6px 8px;
                                font-weight:500; font-size:{small}pt; }}
        QPushButton {{ background:transparent; border:1px solid {t['line2']}; border-radius:8px; padding:5px 12px; color:{t['t1']}; }}
        QPushButton:hover {{ background:{t['raised']}; }}
        QPushButton:pressed {{ background:{t['line']}; }}
        QPushButton:disabled {{ color:{t['t3']}; border-color:{t['line']}; }}
        QPushButton#primary {{ background:{t['pri']}; color:{t['prifg']}; border:0; font-weight:500; padding:6px 16px; }}
        QPushButton#primary:hover {{ background:{t['prihover']}; }}
        QCheckBox {{ color:{t['t1']}; spacing:8px; }}
        QCheckBox::indicator {{ width:14px; height:14px; border:1px solid {t['line2']}; border-radius:4px; background:{t['win']}; }}
        QCheckBox::indicator:hover {{ border:1px solid {t['t3']}; }}
        QCheckBox::indicator:checked {{ background:{t['pri']}; border:1px solid {t['pri']}; image:url({look.icon_file("check", t["prifg"], 12)}); }}
        QCheckBox::indicator:disabled {{ background:{t['chrome']}; border:1px solid {t['line']}; }}
        QCheckBox::indicator:checked:disabled {{ background:{t['line2']}; border:1px solid {t['line2']}; }}
        QLabel#hint {{ color:{t['t3']}; font-size:{small}pt; }}
        QLabel#msg {{ color:{t['danger']}; }}
        QScrollBar:vertical {{ width:8px; background:transparent; margin:2px; }}
        QScrollBar::handle:vertical {{ background:{t['line2']}; border-radius:3px; min-height:30px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
        QToolTip {{ background:{t['pop']}; color:{t['t1']}; border:1px solid {t['line2']}; border-radius:6px; padding:4px 8px; }}
        """)

    def _page(self, title):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(20, 18, 20, 18); lay.setSpacing(12)
        self.tabs.addTab(w, title)
        return lay

    @staticmethod
    def _hint(text):
        l = QLabel(text); l.setObjectName("hint"); l.setWordWrap(True)
        return l

    # ---- folders
    def _tab_folders(self):
        lay = self._page("Folders")
        lay.addWidget(self._hint("Only these folders are indexed. Local drives are checked more carefully for changes; "
                                 "network drives are quicker to scan. Schedules: daily 19:15, weekly fri 19:30, hourly, manual."))
        self.watch_on = QCheckBox("Watch local folders for changes, so new and changed files show within seconds")
        lay.addWidget(self.watch_on)
        live = QHBoxLayout()
        live.addWidget(QLabel("Live updates with"))
        self.live_mode = QComboBox()
        self.live_mode.addItem("Watchdog (built in)", "watchdog")
        self.live_mode.addItem("USN journal (File finder service)", "usn")
        live.addWidget(self.live_mode)
        live.addSpacing(10)
        self.svc_status = QLabel(""); self.svc_status.setObjectName("hint")
        live.addWidget(self.svc_status, 1)
        self.svc_install = QPushButton("Install service…"); self.svc_install.clicked.connect(self._install_service)
        self.svc_remove = QPushButton("Remove service…"); self.svc_remove.clicked.connect(self._remove_service)
        live.addWidget(self.svc_install); live.addWidget(self.svc_remove)
        lay.addLayout(live)
        self.watch_on.toggled.connect(lambda on: self.live_mode.setEnabled(on))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["On", "Folder or drive", "Type", "Schedule", "Read text", "Watch"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (0, 2, 3, 4, 5):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        lay.addWidget(self._hint("Watch works on local drives only. Network drives (Z:, Y:) are never watched and keep their schedule. "
                                 "The scheduled scan still runs on watched folders, as a backup. The USN journal reads the drive's own "
                                 "change log through a small Windows service, like Everything does, and also catches changes made "
                                 "while File finder was closed. Installing it asks for administrator rights once. Without the service, "
                                 "File finder uses watchdog by itself."))
        row = QHBoxLayout()
        add = QPushButton("Add folder…"); add.clicked.connect(self._add_folder)
        rem = QPushButton("Remove selected"); rem.clicked.connect(self._remove_folder)
        row.addWidget(add); row.addWidget(rem); row.addStretch(1)
        lay.addLayout(row)

    def _add_row(self, path="", source="local", sched="daily 19:15", read_text=True, enabled=True, watch=None):
        r = self.table.rowCount(); self.table.insertRow(r)
        on = QCheckBox(); on.setChecked(enabled)
        wrap = QWidget(); wl = QHBoxLayout(wrap); wl.setContentsMargins(10, 0, 0, 0); wl.addWidget(on)
        self.table.setCellWidget(r, 0, wrap)
        self.table.setItem(r, 1, QTableWidgetItem(path))
        typ = QComboBox(); typ.addItems(["local", "network"]); typ.setCurrentText(source if source in ("local", "network") else "local")
        self.table.setCellWidget(r, 2, typ)
        sc = QComboBox(); sc.setEditable(True); sc.addItems(SCHEDULES); sc.setCurrentText(sched)
        self.table.setCellWidget(r, 3, sc)
        rt = QCheckBox(); rt.setChecked(read_text)
        wrap2 = QWidget(); w2 = QHBoxLayout(wrap2); w2.setContentsMargins(16, 0, 0, 0); w2.addWidget(rt)
        self.table.setCellWidget(r, 4, wrap2)
        wt = QCheckBox(); wt.setChecked(bool(watch if watch is not None else True))
        wrap3 = QWidget(); w3 = QHBoxLayout(wrap3); w3.setContentsMargins(16, 0, 0, 0); w3.addWidget(wt)
        self.table.setCellWidget(r, 5, wrap3)
        wt.setProperty("wanted", wt.isChecked())

        def follow_type(kind, box=wt):
            local = kind == "local"
            if not local and box.isEnabled():
                box.setProperty("wanted", box.isChecked())
            box.setEnabled(local)
            box.setChecked(bool(box.property("wanted")) if local else False)
            box.setToolTip("" if local else "Network drives are not watched; they keep their schedule")
        typ.currentTextChanged.connect(follow_type)
        follow_type(typ.currentText())
        self.table.setRowHeight(r, 38)

    # ---- the File finder service (0.1.6)
    def _refresh_service(self):
        try:
            self.svc_state = usnsvc.service_state()
        except Exception:
            log.exception("service state")
            self.svc_state = "missing"
        self.svc_status.setText("Service: " + usnsvc.STATE_TEXT.get(self.svc_state, self.svc_state))
        usable = self.svc_state not in ("notwindows", "nopywin32")
        installed = self.svc_state in ("running", "old", "stopped")
        self.svc_install.setEnabled(usable)
        self.svc_install.setText("Update service…" if self.svc_state == "old" else
                                 "Start service…" if self.svc_state == "stopped" else "Install service…")
        self.svc_install.setVisible(self.svc_state != "running")
        self.svc_remove.setEnabled(usable and installed)
        self.svc_remove.setVisible(installed)

    def _install_service(self):
        self.msg.setText("Waiting for the administrator prompt…")
        QApplication.processEvents()
        ok, text = usnsvc.install_elevated()
        self.msg.setText(text)
        if ok:
            self.live_mode.setCurrentIndex(1)
        self._refresh_service()

    def _remove_service(self):
        if QMessageBox.question(self, "File finder service", "Remove the File finder service? Live updates go back to "
                                "watchdog. Windows will ask for administrator permission.") != QMessageBox.Yes:
            return
        ok, text = usnsvc.remove_elevated()
        self.msg.setText(text)
        if ok:
            self.live_mode.setCurrentIndex(0)
        self._refresh_service()

    def _add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder or drive to index")
        if d:
            d = d.replace("/", "\\") if ":" in d[:3] else d
            self._add_row(d, "local", "daily 19:15", True)

    def _remove_folder(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def _folders_out(self):
        out = []
        for r in range(self.table.rowCount()):
            path = (self.table.item(r, 1).text() if self.table.item(r, 1) else "").strip()
            if not path:
                continue
            sched = self.table.cellWidget(r, 3).currentText().strip()
            try:
                schedule.parse(sched)
            except Exception:
                raise ValueError(f"Row {r + 1}: '{sched}' is not a schedule. Use e.g. daily 19:15, weekly fri 19:30, hourly or manual.")
            out.append({
                "path": path,
                "source": self.table.cellWidget(r, 2).currentText(),
                "schedule": sched,
                "read_text": self.table.cellWidget(r, 4).findChild(QCheckBox).isChecked(),
                "enabled": self.table.cellWidget(r, 0).findChild(QCheckBox).isChecked(),
                "watch": self.table.cellWidget(r, 5).findChild(QCheckBox).isChecked(),
            })
        return out

    # ---- picked folders
    def _tab_picked(self):
        lay = self._page("Picked folders")
        lay.addWidget(self._hint("Folders you open often. The Folders button in the bottom bar of the finder lists them "
                                 "(Ctrl+G), and a click opens the folder in Explorer. You can also right-click a result, or press Ctrl+D, "
                                 "to add its folder. Network folders on Z: and Y: and \\\\server\\share paths work too."))
        self.picked = QTableWidget(0, 2)
        self.picked.setHorizontalHeaderLabels(["Name (optional)", "Folder"])
        self.picked.verticalHeader().setVisible(False)
        self.picked.setSelectionBehavior(QAbstractItemView.SelectRows)
        ph = self.picked.horizontalHeader()
        ph.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(1, QHeaderView.Stretch)
        lay.addWidget(self.picked, 1)
        row = QHBoxLayout()
        add = QPushButton("Add folder…"); add.clicked.connect(self._pick_browse)
        typed = QPushButton("Type a path"); typed.clicked.connect(self._pick_typed)
        rem = QPushButton("Remove selected"); rem.clicked.connect(self._pick_remove)
        up = QPushButton("Move up"); up.clicked.connect(lambda: self._pick_move(-1))
        down = QPushButton("Move down"); down.clicked.connect(lambda: self._pick_move(1))
        for b in (add, typed, rem):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(up); row.addWidget(down)
        lay.addLayout(row)

    def _pick_row(self, path="", name=""):
        r = self.picked.rowCount(); self.picked.insertRow(r)
        self.picked.setItem(r, 0, QTableWidgetItem(name))
        self.picked.setItem(r, 1, QTableWidgetItem(path))
        self.picked.setRowHeight(r, 34)
        return r

    def _pick_browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder to pick")
        if d:
            self._pick_row(config.norm_folder(d))

    def _pick_typed(self):
        r = self._pick_row("")
        self.picked.setCurrentCell(r, 1)
        self.picked.editItem(self.picked.item(r, 1))

    def _pick_remove(self):
        for r in sorted({i.row() for i in self.picked.selectedIndexes()}, reverse=True):
            self.picked.removeRow(r)

    def _pick_move(self, d):
        r = self.picked.currentRow()
        n = r + d
        if r < 0 or not (0 <= n < self.picked.rowCount()):
            return
        vals = [[self.picked.item(x, c).text() if self.picked.item(x, c) else "" for c in (0, 1)] for x in (r, n)]
        for x, (name, path) in zip((n, r), vals):
            self.picked.setItem(x, 0, QTableWidgetItem(name)); self.picked.setItem(x, 1, QTableWidgetItem(path))
        self.picked.setCurrentCell(n, 1)

    def _picked_out(self):
        out, seen = [], set()
        for r in range(self.picked.rowCount()):
            path = config.norm_folder(self.picked.item(r, 1).text() if self.picked.item(r, 1) else "")
            name = (self.picked.item(r, 0).text() if self.picked.item(r, 0) else "").strip()
            if not path or path.lower() in seen:
                continue
            seen.add(path.lower())
            out.append({"path": path, "name": name})
        return out

    # ---- appearance
    def _tab_look(self):
        lay = self._page("Appearance")
        form = QFormLayout(); form.setLabelAlignment(Qt.AlignLeft); form.setSpacing(10)
        self.col_local = QCheckBox("Local"); self.col_net = QCheckBox("Network"); self.col_notes = QCheckBox("Notes")
        cr = QHBoxLayout()
        for c in (self.col_local, self.col_net, self.col_notes):
            cr.addWidget(c)
        cr.addStretch(1)
        form.addRow("Columns shown", cr)
        self.theme = QComboBox(); self.theme.addItems(["auto", "light", "dark"])
        form.addRow("Theme", self.theme)
        self.font = QFontComboBox(); self.font.setEditable(False)
        form.addRow("Font", self.font)
        self.font_size = QSpinBox(); self.font_size.setRange(8, 18); self.font_size.setSuffix(" pt")
        form.addRow("Text size", self.font_size)
        self.rows = QSpinBox(); self.rows.setRange(4, 40)
        form.addRow("Rows per column", self.rows)
        self.rows_exp = QSpinBox(); self.rows_exp.setRange(20, 1000)
        form.addRow("Rows when a column is expanded", self.rows_exp)
        self.win_w = QSpinBox(); self.win_w.setRange(640, 3000); self.win_w.setSuffix(" px")
        self.win_h = QSpinBox(); self.win_h.setRange(360, 2000); self.win_h.setSuffix(" px")
        sz = QHBoxLayout(); sz.addWidget(self.win_w); sz.addWidget(QLabel("by")); sz.addWidget(self.win_h); sz.addStretch(1)
        form.addRow("Window size", sz)
        self.week_badge = QCheckBox("Show the week number (like W51) in the bottom bar")
        form.addRow("Week number", self.week_badge)
        lay.addLayout(form)
        lay.addWidget(self._hint("Turn a column off to hide it; the others share the space. At least one column stays on."))
        lay.addWidget(self._hint("Window size is the finder's own size, without its shadow. It can't get narrower than the search row "
                                 "and filters need: about 650 px with 11 pt text, a little more with larger text. A smaller width "
                                 "opens at that narrowest size."))
        lay.addStretch(1)

    # ---- search and dates
    def _tab_search(self):
        lay = self._page("Search and dates")
        form = QFormLayout(); form.setSpacing(10)
        self.year_start = QComboBox(); self.year_start.addItems(MONTHS)
        form.addRow("Year starts in", self.year_start)
        self.week_start = QComboBox(); self.week_start.addItems(["monday", "sunday"])
        form.addRow("Week starts on", self.week_start)
        self.auto_wildcard = QCheckBox("Match typed words in file names, as if typed *word*")
        form.addRow("Words", self.auto_wildcard)
        self.group = QCheckBox("Treat the same file name in different folders as one family")
        form.addRow("Versions", self.group)
        self.index_folders = QCheckBox("Show matching folders in search results")
        form.addRow("Folders", self.index_folders)
        self.folder_rows = QSpinBox(); self.folder_rows.setRange(0, 20)
        form.addRow("Folder rows above the files", self.folder_rows)
        lay.addLayout(form)
        lay.addWidget(self._hint("With Words on, drilling .xls finds the same files as *drilling* .xls. To search the folder and "
                                 "the text inside files too, put the word in quotes: \"drilling\". Off: every word searches the "
                                 "file name, the folder and the text, as before 0.1.9."))
        lay.addWidget(self._hint("Folders are added to the index on the next scan of each drive (tray > Scan now does it straight away). "
                                 "They show when you type a word or a pattern, not in the Recent list."))
        lay.addWidget(QLabel("File types to index (comma separated)"))
        self.types = QLineEdit(); lay.addWidget(self.types)
        lay.addWidget(QLabel("Never index (one pattern per line)"))
        self.exclude = QPlainTextEdit(); lay.addWidget(self.exclude, 1)
        lay.addWidget(self._hint("Patterns use * and ?. Example: C:\\ keeps the system drive out; *\\Temp\\* skips every Temp folder."))

    # ---- clipboard
    def _tab_clip(self):
        lay = self._page("Clipboard and notes")
        form = QFormLayout(); form.setSpacing(10)
        self.clip_on = QCheckBox("Remember what I copy")
        form.addRow("Clipboard memory", self.clip_on)
        self.keep_days = QSpinBox(); self.keep_days.setRange(1, 3650); self.keep_days.setSuffix(" days")
        form.addRow("Keep copied items for", self.keep_days)
        self.min_chars = QSpinBox(); self.min_chars.setRange(1, 1000); self.min_chars.setSuffix(" characters")
        form.addRow("Ignore copies shorter than", self.min_chars)
        self.secret_secs = QSpinBox(); self.secret_secs.setRange(5, 300); self.secret_secs.setSuffix(" seconds")
        form.addRow("Clear clipboard after copying a secret", self.secret_secs)
        lay.addLayout(form)
        lay.addWidget(QLabel("Never record copies from these programs (one per line)"))
        self.skip_apps = QPlainTextEdit(); lay.addWidget(self.skip_apps, 1)
        lay.addWidget(self._hint("Password managers are skipped by default. Items you save as a secret are encrypted for your Windows login."))

    # ---- keys
    def _tab_keys(self):
        lay = self._page("Shortcuts")
        form = QFormLayout(); form.setSpacing(10)
        self.hotkey = QLineEdit(); self.hotkey.setPlaceholderText("win+1")
        form.addRow("Open the finder", self.hotkey)
        self.mouse = QComboBox(); self.mouse.addItems(["off", "ctrl+middle"])
        form.addRow("Mouse trigger", self.mouse)
        lay.addLayout(form)
        lay.addWidget(self._hint("Write shortcuts like win+1, alt+space or ctrl+alt+f. The finder takes the shortcut over even when Windows "
                                 "or another program uses it: win+1 then opens the finder instead of the first app pinned on the taskbar. "
                                 "The mouse trigger needs the optional pynput package."))
        lay.addStretch(1)

    # ---- load / save
    def _load(self, c: dict):
        self.table.setRowCount(0)
        for f in c["folders"]:
            self._add_row(f.get("path", ""), f.get("source", "local"), f.get("schedule", "daily 19:15"), f.get("read_text", True), f.get("enabled", True),
                          f.get("watch", True))
        self.watch_on.setChecked(bool(c.get("watch_changes", True)))
        self.live_mode.setCurrentIndex(1 if c.get("live_updates") == "usn" else 0)
        self.live_mode.setEnabled(self.watch_on.isChecked())
        self._refresh_service()
        self.picked.setRowCount(0)
        for f in c.get("picked_folders", []) or []:
            if isinstance(f, str):
                f = {"path": f}
            self._pick_row(f.get("path", ""), f.get("name", ""))
        self.week_badge.setChecked(bool(c.get("show_week_badge", True)))
        self.index_folders.setChecked(bool(c.get("index_folders", True)))
        self.auto_wildcard.setChecked(bool(c.get("auto_wildcard", True)))
        self.folder_rows.setValue(int(c.get("folder_rows", 3)))
        cols = c.get("columns", {})
        self.col_local.setChecked(cols.get("local", True)); self.col_net.setChecked(cols.get("network", True)); self.col_notes.setChecked(cols.get("notes", True))
        self.theme.setCurrentText(str(c.get("theme", "auto")))
        self.font.setCurrentFont(QFont(str(c.get("font", "Calibri"))))
        self.font_size.setValue(int(c.get("font_size", 11)))
        self.rows.setValue(int(c.get("rows_per_column", 12))); self.rows_exp.setValue(int(c.get("rows_expanded", 200)))
        self.win_w.setValue(int(c["window"]["width"])); self.win_h.setValue(int(c["window"]["height"]))
        self.year_start.setCurrentIndex(max(0, min(11, int(c.get("year_start_month", 1)) - 1)))
        self.week_start.setCurrentText(str(c.get("week_starts_on", "monday")))
        self.group.setChecked(bool(c.get("group_across_folders", False)))
        self.types.setText(", ".join(c["file_types"]))
        self.exclude.setPlainText("\n".join(c["exclude"]))
        cl = c["clipboard"]
        self.clip_on.setChecked(bool(cl.get("enabled", True))); self.keep_days.setValue(int(cl.get("keep_days", 30)))
        self.min_chars.setValue(int(cl.get("min_chars", 4))); self.skip_apps.setPlainText("\n".join(cl.get("skip_apps", [])))
        self.secret_secs.setValue(int(c.get("secret_clipboard_seconds", 20)))
        self.hotkey.setText(str(c.get("hotkey", "win+1")))
        self.mouse.setCurrentText("ctrl+middle" if c.get("mouse_trigger") else "off")

    def _reset(self):
        if QMessageBox.question(self, "Reset", "Put every setting back to its default? Nothing is saved until you press Save.") == QMessageBox.Yes:
            self._load(config.default_config())

    def collect(self) -> dict:
        """Values from the form, in config.json shape. Raises ValueError with a readable message."""
        text = self.hotkey.text().strip()
        if not text:
            raise ValueError("Open the finder: please enter a shortcut, for example win+1.")
        try:
            winutil.parse_hotkey(text)
        except Exception:
            raise ValueError(f"Open the finder: '{text}' is not a shortcut I can read. Try win+1.")
        cols = {"local": self.col_local.isChecked(), "network": self.col_net.isChecked(), "notes": self.col_notes.isChecked()}
        if not any(cols.values()):
            raise ValueError("Keep at least one column switched on.")
        types = [t.strip() for t in self.types.text().replace(";", ",").split(",") if t.strip()]
        types = [t if t.startswith(".") else "." + t for t in types]
        if not types:
            raise ValueError("Add at least one file type, for example .pptx")
        return {
            "folders": self._folders_out(),
            "columns": cols,
            "theme": self.theme.currentText(),
            "font": self.font.currentFont().family(),
            "font_size": self.font_size.value(),
            "rows_per_column": self.rows.value(),
            "rows_expanded": self.rows_exp.value(),
            "window": {"width": self.win_w.value(), "height": self.win_h.value()},
            "year_start_month": self.year_start.currentIndex() + 1,
            "week_starts_on": self.week_start.currentText(),
            "group_across_folders": self.group.isChecked(),
            "file_types": types,
            "exclude": lines(self.exclude.toPlainText()),
            "clipboard": {
                "enabled": self.clip_on.isChecked(), "keep_days": self.keep_days.value(), "min_chars": self.min_chars.value(),
                "skip_apps": lines(self.skip_apps.toPlainText()),
            },
            "secret_clipboard_seconds": self.secret_secs.value(),
            "hotkey": self.hotkey.text().strip(),
            "watch_changes": self.watch_on.isChecked(),
            "live_updates": self.live_mode.currentData() or "watchdog",
            "mouse_trigger": "ctrl+middle" if self.mouse.currentText() == "ctrl+middle" else "",
            "picked_folders": self._picked_out(),
            "show_week_badge": self.week_badge.isChecked(),
            "index_folders": self.index_folders.isChecked(),
            "folder_rows": self.folder_rows.value(),
            "auto_wildcard": self.auto_wildcard.isChecked(),
        }

    def _save(self):
        try:
            new = self.collect()
        except ValueError as e:
            self.msg.setText(str(e)); return
        if new["live_updates"] == "usn" and new["watch_changes"] and self.svc_state in ("missing", "old"):
            what = "install" if self.svc_state == "missing" else "update"
            ask = QMessageBox.question(self, "File finder service",
                                       f"The USN journal needs the File finder service. {what.capitalize()} it now?\n\n"
                                       "Windows will ask for administrator permission. Without the service, "
                                       "File finder keeps using watchdog.")
            if ask == QMessageBox.Yes:
                self._install_service()
        try:
            config.update_user_file(new, self.path, remove=config.OLD_KEYS)
        except OSError as e:
            self.msg.setText(f"Could not write {self.path.name}: {e}"); return
        log.info("settings saved")
        self.saved.emit()
        self.accept()


def open_settings(cfg: dict, on_saved, parent=None, path: Path = None, tab: str = None) -> SettingsDialog:
    dlg = SettingsDialog(cfg, path, parent, tab=tab)
    dlg.saved.connect(on_saved)
    dlg.finished.connect(lambda _=0: _open.remove(dlg) if dlg in _open else None)
    _open.append(dlg)
    dlg.show(); dlg.raise_(); dlg.activateWindow()
    return dlg
