"""Walks the folders in config.json and keeps index.db up to date.

A file gets a new version when its size or modified time changes (and, for local
drives, its content hash differs). Network drives skip hashing: hashing 30 TB
would take days, so size + modified time decide.

Folders are kept too (kind='folder', from 0.1.4) so a search can show them. They
have no versions: only their name, parent folder and modified time are stored."""
import fnmatch
import hashlib
import logging
import os
import re
import time

from . import db
from .extract import extract_text

log = logging.getLogger("indexer")

_STRIP = re.compile(
    r"[ _\-.]*(?:v\d+(?:\.\d+)*|ver\d+|rev\d+|r\d+|final|copy|draft|latest|backup|bak|new|old|\(\d+\)|\d{8}|\d{4}-\d{2}-\d{2}|\d{6})$",
    re.IGNORECASE,
)


def family_key(name: str) -> str:
    """'WIP_Report_v3_final.pptx' and 'WIP_Report.pptx' share one key."""
    stem = os.path.splitext(name)[0]
    stem = re.sub(r"(?i)^copy of ", "", stem)
    for _ in range(4):
        new = _STRIP.sub("", stem)
        if new == stem or not new:
            break
        stem = new
    return re.sub(r"[\W_]+", " ", stem).strip().lower()


_HIDDEN = 0x2 | 0x4  # FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM


def _listable_dir(entry) -> bool:
    """Hidden and system folders (System Volume Information and the like) are walked but not listed."""
    if entry.name.startswith(("$", "~$")):
        return False
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return not (attrs & _HIDDEN)


def _norm(p: str) -> str:
    return p.replace("\\", "/").lower()


class Excluder:
    def __init__(self, patterns):
        self.full, self.names, self.prefixes = [], [], []
        for p in patterns:
            n = _norm(p)
            has_wild = any(c in n for c in "*?[")
            if "/" not in n:
                self.names.append(n)
            elif not has_wild and n.endswith("/"):
                self.prefixes.append(n)
            else:
                self.full.append(n)

    def hit(self, path: str, name: str, is_dir: bool) -> bool:
        n = _norm(path) + ("/" if is_dir else "")
        for pre in self.prefixes:
            if n.startswith(pre):
                return True
        for pat in self.full:
            if fnmatch.fnmatchcase(n, pat):
                return True
        nm = name.lower()
        for pat in self.names:
            if fnmatch.fnmatchcase(nm, pat):
                return True
        return False


def file_hash(path: str, max_mb: int):
    try:
        if os.path.getsize(path) > max_mb * 1024 * 1024:
            return None
        h = hashlib.blake2b(digest_size=16)
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _fts_put(conn, fid, name, folder, body, trigram, new=True):
    if trigram and new:
        conn.execute("INSERT INTO name_idx(rowid,name,folder) VALUES(?,?,?)", (fid, name, folder))
    conn.execute("DELETE FROM body_idx WHERE rowid=?", (fid,))
    if body:
        conn.execute("INSERT INTO body_idx(rowid,body) VALUES(?,?)", (fid, body))


def _fts_drop(conn, fid, trigram):
    if trigram:
        conn.execute("DELETE FROM name_idx WHERE rowid=?", (fid,))
    conn.execute("DELETE FROM body_idx WHERE rowid=?", (fid,))


def _record_dir(conn, e, parent, root, source, known, seen, stats, trigram) -> int:
    """Add or refresh one folder row. Returns 1 when the database changed."""
    try:
        mtime = e.stat(follow_symlinks=False).st_mtime
    except OSError:
        mtime = 0.0
    stats["folders"] += 1
    rec = known.get(e.path)
    if rec is None:
        cur = conn.execute(
            "INSERT INTO files(path,name,ext,folder,root,source,size,mtime,hash,version,family,recent,kind) "
            "VALUES(?,?,'',?,?,?,0,?,NULL,1,NULL,?,'folder')",
            (e.path, e.name, parent, root, source, mtime, mtime),
        )
        fid = cur.lastrowid
        if trigram:
            conn.execute("INSERT INTO name_idx(rowid,name,folder) VALUES(?,?,?)", (fid, e.name, parent))
        seen.add(fid)
        stats["folders_new"] += 1
        return 1
    fid, omtime, odel = rec
    seen.add(fid)
    if odel:
        conn.execute("UPDATE files SET deleted=0, mtime=? WHERE id=?", (mtime, fid))
        if trigram:
            conn.execute("DELETE FROM name_idx WHERE rowid=?", (fid,))
            conn.execute("INSERT INTO name_idx(rowid,name,folder) VALUES(?,?,?)", (fid, e.name, parent))
        return 1
    if abs((omtime or 0) - mtime) >= 1.0:
        conn.execute("UPDATE files SET mtime=?, recent=MAX(?, last_opened) WHERE id=?", (mtime, mtime, fid))
        return 1
    return 0


def scan_root(conn, root_cfg: dict, cfg: dict, progress=None, cancel=None) -> dict:
    root = root_cfg["path"]
    source = root_cfg.get("source", "local")
    read_text = bool(root_cfg.get("read_text", False))
    use_hash = bool(root_cfg.get("hash", source == "local"))
    want_folders = bool(cfg.get("index_folders", True))
    exts = set(cfg["file_types"])
    excl = Excluder(cfg["exclude"])
    trigram = db.get_meta(conn, "trigram", "1") == "1"
    t0 = time.time()
    stats = {"root": root, "new": 0, "changed": 0, "removed": 0, "seen": 0, "errors": 0, "skipped": False, "cancelled": False,
             "folders": 0, "folders_new": 0, "folders_removed": 0}

    if not os.path.isdir(root):
        log.warning("Skipping %s: not reachable", root)
        stats["skipped"] = True
        return stats

    existing = {}
    known_dirs = {}
    for r in conn.execute("SELECT path,id,size,mtime,hash,version,deleted,kind FROM files WHERE root=?", (root,)):
        if r["kind"] == "folder":
            known_dirs[r["path"]] = (r["id"], r["mtime"], r["deleted"])
        else:
            existing[r["path"]] = (r["id"], r["size"], r["mtime"], r["hash"], r["version"], r["deleted"])
    seen_dirs = set()

    seen = set()
    error_dirs = []
    stack = [root]
    ops = 0

    while stack:
        if cancel and cancel():
            stats["cancelled"] = True
            break
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError as e:
            log.info("cannot open %s: %s", d, e)
            error_dirs.append(_norm(d))
            stats["errors"] += 1
            continue
        with it:
            try:
                entries = list(it)
            except OSError as e:
                error_dirs.append(_norm(d)); stats["errors"] += 1
                continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    if not excl.hit(e.path, e.name, True):
                        stack.append(e.path)
                        if want_folders and _listable_dir(e):
                            ops += _record_dir(conn, e, d, root, source, known_dirs, seen_dirs, stats, trigram)
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                if ext not in exts or excl.hit(e.path, e.name, False):
                    continue
                st = e.stat()
            except OSError:
                stats["errors"] += 1
                continue
            path, size, mtime = e.path, st.st_size, st.st_mtime
            stats["seen"] += 1
            if progress and stats["seen"] % 2000 == 0:
                progress(root, stats["seen"])
            rec = existing.get(path)
            if rec is None:
                h = file_hash(path, cfg["hash_max_mb"]) if use_hash else None
                fam = family_key(e.name)
                cur = conn.execute(
                    "INSERT INTO files(path,name,ext,folder,root,source,size,mtime,hash,version,family,recent) VALUES(?,?,?,?,?,?,?,?,?,1,?,?)",
                    (path, e.name, ext, d, root, source, size, mtime, h, fam, mtime),
                )
                fid = cur.lastrowid
                conn.execute("INSERT INTO versions(file_id,version,mtime,size,hash,seen) VALUES(?,?,?,?,?,?)", (fid, 1, mtime, size, h, time.time()))
                body = extract_text(path, ext, size, cfg["text_max_mb"], cfg["text_max_chars"]) if read_text else ""
                _fts_put(conn, fid, e.name, d, body, trigram, new=True)
                seen.add(fid)
                stats["new"] += 1
                ops += 1
            else:
                fid, osize, omtime, ohash, over, odel = rec
                seen.add(fid)
                if osize == size and abs((omtime or 0) - mtime) < 1.0:
                    if odel:  # file came back
                        conn.execute("UPDATE files SET deleted=0 WHERE id=?", (fid,))
                        body = extract_text(path, ext, size, cfg["text_max_mb"], cfg["text_max_chars"]) if read_text else ""
                        _fts_put(conn, fid, e.name, d, body, trigram, new=True)
                        ops += 1
                    continue
                h = file_hash(path, cfg["hash_max_mb"]) if use_hash else None
                if use_hash and h is not None and h == ohash and osize == size:
                    conn.execute("UPDATE files SET mtime=?, recent=MAX(?, last_opened) WHERE id=?", (mtime, mtime, fid))  # only touched, not changed
                    ops += 1
                    continue
                ver = (over or 1) + 1
                conn.execute("UPDATE files SET size=?,mtime=?,hash=?,version=?,deleted=0,recent=MAX(?, last_opened) WHERE id=?", (size, mtime, h, ver, mtime, fid))
                conn.execute("INSERT INTO versions(file_id,version,mtime,size,hash,seen) VALUES(?,?,?,?,?,?)", (fid, ver, mtime, size, h, time.time()))
                body = extract_text(path, ext, size, cfg["text_max_mb"], cfg["text_max_chars"]) if read_text else ""
                if odel:
                    _fts_put(conn, fid, e.name, d, body, trigram, new=True)
                else:
                    _fts_put(conn, fid, e.name, d, body, trigram, new=False)
                stats["changed"] += 1
                ops += 1
            if ops >= 400:
                conn.commit(); ops = 0

    # deletions: only when the scan finished and looks sane
    if not stats["cancelled"]:
        live_dirs = [v for v in known_dirs.values() if not v[2]]
        gone_dirs = [v[0] for p, v in known_dirs.items() if v[0] not in seen_dirs and not v[2]
                     and not any(_norm(p).startswith(ed) for ed in error_dirs)]
        if want_folders and len(live_dirs) > 100 and len(gone_dirs) > len(live_dirs) * 0.5:
            log.warning("%s: %d of %d folders look missing. Keeping them.", root, len(gone_dirs), len(live_dirs))
        else:  # with folder search switched off, every folder row goes
            for fid in gone_dirs:
                conn.execute("UPDATE files SET deleted=1 WHERE id=?", (fid,))
                _fts_drop(conn, fid, trigram)
            stats["folders_removed"] = len(gone_dirs)
        gone = [v[0] for p, v in existing.items() if v[0] not in seen and not v[5] and not any(_norm(p).startswith(ed) for ed in error_dirs)]
        total_known = sum(1 for v in existing.values() if not v[5])
        if total_known > 100 and len(gone) > total_known * 0.5:
            log.warning("%s: %d of %d files look missing, drive may be half offline. Keeping them.", root, len(gone), total_known)
        else:
            for fid in gone:
                conn.execute("UPDATE files SET deleted=1 WHERE id=?", (fid,))
                _fts_drop(conn, fid, trigram)
            stats["removed"] = len(gone)
        db.set_meta(conn, "last_scan:" + root, time.time())
    stats["seconds"] = round(time.time() - t0, 1)
    db.set_meta(conn, "last_stats:" + root, repr(stats))
    conn.commit()
    log.info("scan %s: %s", root, stats)
    return stats
