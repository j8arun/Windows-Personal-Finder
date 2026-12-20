"""Settings file handling. config.json sits next to the program, so moving the
folder to a new PC moves your settings with it."""
import copy
import json
import logging
import logging.handlers
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_DIR = app_dir()
CONFIG_PATH = APP_DIR / "config.json"

DEFAULTS = {
    "folders": [
        {"path": "F:\\", "source": "local", "schedule": "daily 19:15", "read_text": True, "enabled": True},
        {"path": "Z:\\", "source": "network", "schedule": "weekly fri 19:30", "read_text": False, "enabled": True},
        {"path": "Y:\\", "source": "network", "schedule": "weekly fri 19:30", "read_text": False, "enabled": True},
    ],
    "file_types": [".pptx", ".ppt", ".xlsx", ".xlsm", ".xls", ".docx", ".doc", ".pdf", ".txt", ".md", ".csv"],
    "exclude": ["C:\\", "*\\Temp\\*", "*\\.git\\*", "*\\node_modules\\*", "*\\$RECYCLE.BIN\\*", "~$*"],
    "index_db": "index.db",
    "notes_db": "notes.db",
    "year_start_month": 1,
    "week_starts_on": "monday",
    "hotkey": "alt+space",
    "hotkey_fallback": "ctrl+alt+space",
    "mouse_trigger": "",
    "run_missed_scans": True,
    "hash_max_mb": 200,
    "text_max_mb": 50,
    "text_max_chars": 200000,
    "group_across_folders": False,
    "rows_per_column": 12,
    "rows_expanded": 200,
    "theme": "auto",
    "font": "Calibri",
    "font_size": 11,
    "columns": {"local": True, "network": True, "notes": True},
    "window": {"width": 1040, "height": 600},
    "clipboard": {
        "enabled": True,
        "keep_days": 30,
        "min_chars": 4,
        "max_chars": 100000,
        "skip_apps": ["KeePass.exe", "KeePassXC.exe", "1Password.exe", "Bitwarden.exe", "LastPass.exe"],
    },
    "secret_clipboard_seconds": 20,
    "show_week_badge": True,
    "index_folders": True,
    "folder_rows": 3,
    "picked_folders": [],
}


class ConfigError(Exception):
    pass


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def write_default(path: Path = CONFIG_PATH) -> None:
    path.write_text(json.dumps(DEFAULTS, indent=2), encoding="utf-8")


def load_config(path: Path = None) -> dict:
    path = Path(path) if path else CONFIG_PATH
    if not path.exists():
        write_default(path)
    try:
        user = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"config.json has a mistake on line {e.lineno}, column {e.colno}: {e.msg}")
    cfg = _merge(DEFAULTS, user)
    # a user-supplied folders list replaces the default list entirely
    if "folders" in user:
        cfg["folders"] = user["folders"]
    return _finish(cfg, path.parent)


def default_config(base: Path = None) -> dict:
    return _finish(copy.deepcopy(DEFAULTS), Path(base) if base else APP_DIR)


def _finish(cfg: dict, base: Path) -> dict:
    cfg["_dir"] = str(base)
    for key in ("index_db", "notes_db"):
        p = Path(cfg[key])
        cfg[key] = str(p if p.is_absolute() else base / p)
    cfg["file_types"] = [t.lower() if t.startswith(".") else "." + t.lower() for t in cfg["file_types"]]
    return cfg


def update_user_file(updates: dict, path: Path = None) -> None:
    """Write some keys into config.json, keeping every other key the user has.
    Dict values are merged one level deep (so "clipboard" keeps its other keys)."""
    path = Path(path) if path else CONFIG_PATH
    try:
        user = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(user, dict):
            user = {}
    except (OSError, ValueError):
        user = {}
    for k, v in updates.items():
        if isinstance(v, dict) and isinstance(user.get(k), dict) and k != "window" and k != "columns":
            user[k].update(v)
        else:
            user[k] = v
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(user, indent=2), encoding="utf-8")
    tmp.replace(path)


def config_path_of(cfg: dict) -> Path:
    """config.json that belongs to a loaded cfg."""
    return Path(cfg.get("_dir") or APP_DIR) / "config.json"


def norm_folder(path: str) -> str:
    """Tidy a folder path typed or picked by the user: Windows slashes, no trailing slash except on a drive root."""
    p = (path or "").strip().strip('"')
    if not p:
        return ""
    if ":" in p[:3] or p.startswith(("\\\\", "//")):
        p = p.replace("/", "\\")
        if len(p) > 3 and p.endswith("\\"):
            p = p.rstrip("\\")
        if len(p) == 2 and p[1] == ":":
            p += "\\"
    return p


def setup_logging(base: Path = None) -> None:
    base = Path(base) if base else APP_DIR
    logdir = base / "logs"
    logdir.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(logdir / "finder.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        root.addHandler(handler)

    def hook(exc_type, exc, tb):
        logging.getLogger("crash").error("Unhandled error", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook
