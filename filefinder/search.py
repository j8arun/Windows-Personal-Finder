"""Turns what you type into SQL. Typing rules:
  word            matches inside the file name, as if typed *word* (setting "auto_wildcard", on by default)
                  with auto_wildcard off: matches inside the file name, the folder, or the text of the file
  WIP*.pptx       * any characters, ? one character, matched on the whole file name
  "two words"     an exact phrase, inside the file name, the folder, or the text of the file
  "word"          one word in quotes also searches the folder and the text of the file
  ext:pptx        file type
Folders whose own name matches the words or a wildcard are found too (search_folders).
  wk:50 m:nov q3 h1 2026 d:today   date filters (see daterange.py)"""
import json
import os
import re
import time
from dataclasses import dataclass, field

from . import daterange

TYPE_EXTS = {
    "ppt": [".ppt", ".pptx", ".pptm"],
    "excel": [".xls", ".xlsx", ".xlsm", ".csv"],
    "word": [".doc", ".docx"],
    "pdf": [".pdf"],
}


@dataclass
class Query:
    raw: str = ""
    words: list = field(default_factory=list)
    patterns: list = field(default_factory=list)
    plain: list = field(default_factory=list)  # plain words that auto_wildcard turned into *word* patterns
    exts: list = field(default_factory=list)
    date: tuple = None  # (start, end, label)

    @property
    def empty(self):
        return not (self.words or self.patterns or self.exts or self.date)


def tokenize(text: str):
    return [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', text)]


def tokenize_marked(text: str):
    """(token, quoted) pairs."""
    return [(a, True) if a else (b, False) for a, b in re.findall(r'"([^"]+)"|(\S+)', text)]


def parse_query(text: str, cfg: dict, today=None) -> Query:
    q = Query(raw=text)
    auto = cfg.get("auto_wildcard", True)
    marked = tokenize_marked(text)
    specs, rest = daterange.split_tokens([t for t, quoted in marked if not quoted])
    q.date = daterange.resolve(specs, cfg, today)
    rest = set(rest)
    for t, quoted in marked:
        low = t.lower()
        if quoted:
            q.words.append(t)  # "phrase" or "word": name, folder and file text
        elif t not in rest:
            continue  # a date filter
        elif low.startswith(("ext:", "type:")):
            e = low.split(":", 1)[1].lstrip(".")
            if e:
                q.exts.append("." + e)
        elif "*" in t or "?" in t:
            q.patterns.append(t)
        elif auto:
            q.patterns.append("*" + t + "*")  # drilling -> *drilling*: same result as typing the stars
            q.plain.append(t)
        else:
            q.words.append(t)
    return q


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def wildcard_to_like(pat: str) -> str:
    out = []
    for ch in pat:
        if ch == "*":
            out.append("%")
        elif ch == "?":
            out.append("_")
        else:
            out.append(_like_escape(ch))
    return "".join(out)


def _fts_phrase(w: str) -> str:
    return '"' + w.replace('"', '""') + '"'


def _body_expr(w: str):
    clean = re.sub(r"[^\w]+", " ", w, flags=re.UNICODE).strip()
    if not clean:
        return None
    return " ".join(f'"{part}"*' for part in clean.split())


CAP = 50000  # a word matching more files than this is "common"


def _candidates(conn, w: str, trigram: bool):
    """Ids of files whose name, folder or text contain the word, or None if there are too many."""
    if len(w) < 3 or not trigram:
        return None
    ids = {r[0] for r in conn.execute("SELECT rowid FROM name_idx WHERE name_idx MATCH ? LIMIT ?", (_fts_phrase(w), CAP + 1))}
    if len(ids) > CAP:
        return None
    be = _body_expr(w)
    if be:
        body = {r[0] for r in conn.execute("SELECT rowid FROM body_idx WHERE body_idx MATCH ? LIMIT ?", (be, CAP + 1))}
        if len(body) > CAP:
            return None
        ids |= body
    return ids


def _name_candidates(conn, chunk: str, trigram: bool):
    if not trigram:
        return None
    ids = {r[0] for r in conn.execute("SELECT rowid FROM name_idx WHERE name_idx MATCH ? LIMIT ?", (_fts_phrase(chunk), CAP + 1))}
    return ids if len(ids) <= CAP else None


def search_files(conn, q: Query, cfg: dict, type_filter: str = "", recent_only: bool = False, limit: int = 600):
    """Two strategies, chosen per query so results arrive in milliseconds even with millions of files:
    1. A rare word gives a short list of candidate ids from the full-text index; only those rows are sorted.
    2. Only common words: walk the files newest first and stop once enough have matched."""
    row = conn.execute("SELECT value FROM meta WHERE key='trigram'").fetchone()
    trigram = bool(row) and row[0] == "1"
    where, args = ["f.deleted=0", "f.kind='file'"], []

    driver = None
    cands = {}
    for w in q.words:
        c = _candidates(conn, w, trigram)
        cands[w] = c
        if c is not None:
            driver = c if driver is None else (driver & c)
    for pat in q.patterns:
        if "\\" in pat or "/" in pat:
            continue
        chunks = [c for c in re.split(r"[*?]+", pat) if len(c) >= 3]
        if chunks:
            longest = max(chunks, key=len)
            c = _name_candidates(conn, longest, trigram)
            if c is not None:
                driver = c if driver is None else (driver & c)
    if driver is not None:
        if not driver:
            return []
        where.append("f.id IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(sorted(driver)))

    for w in q.words:
        if cands[w] is not None:
            continue  # already guaranteed by the driver list
        like = f"%{_like_escape(w)}%"
        part = "(f.name LIKE ? ESCAPE '\\' OR f.folder LIKE ? ESCAPE '\\'"
        wargs = [like, like]
        be = _body_expr(w) if len(w) >= 3 else None
        if be:
            body = [r[0] for r in conn.execute("SELECT rowid FROM body_idx WHERE body_idx MATCH ? LIMIT ?", (be, CAP + 1))]
            if len(body) <= CAP and body:
                part += " OR f.id IN (SELECT value FROM json_each(?))"
                wargs.append(json.dumps(sorted(body)))
        where.append(part + ")")
        args += wargs

    for pat in q.patterns:
        col = "f.path" if ("\\" in pat or "/" in pat) else "f.name"
        like = wildcard_to_like(pat.replace("/", os.sep).replace("\\", os.sep) if col == "f.path" else pat)
        where.append(f"{col} LIKE ? ESCAPE '\\'")
        args.append(like)

    exts = list(q.exts)
    if type_filter in TYPE_EXTS:
        exts += TYPE_EXTS[type_filter]
    if exts:
        where.append("f.ext IN (%s)" % ",".join("?" * len(exts)))
        args += exts
    if q.date:
        where.append("f.mtime >= ? AND f.mtime < ?")
        args += [q.date[0], q.date[1]]
    if recent_only:
        where.append("f.recent > ?")
        args.append(time.time() - 14 * 86400)

    order_col = "f.recent" if q.empty else "f.mtime"
    hint = ""
    if driver is None and not q.date:
        hint = "INDEXED BY files_recent" if q.empty else "INDEXED BY files_scan"
    sql = f"SELECT f.* FROM files f {hint} WHERE {' AND '.join(where)} ORDER BY {order_col} DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def folders_wanted(q: Query, cfg: dict, type_filter: str = "", recent_only: bool = False) -> bool:
    """Folders show only for a typed word or wildcard, never in the plain recent list or a file-type filter."""
    if not cfg.get("index_folders", True) or recent_only or type_filter or q.exts:
        return False
    return bool(q.words or q.patterns)


def search_folders(conn, q: Query, cfg: dict, type_filter: str = "", recent_only: bool = False, limit: int = 60):
    """Folders whose own name holds every word (or matches every wildcard). Best name matches first:
    the exact name, then names that start with the words, then the rest, newest first within each."""
    if not folders_wanted(q, cfg, type_filter, recent_only):
        return []
    where, args = ["f.kind='folder'", "f.deleted=0"], []
    row = conn.execute("SELECT value FROM meta WHERE key='trigram'").fetchone()
    trigram = bool(row) and row[0] == "1"
    hint = "INDEXED BY files_kind"
    driver = None
    for w in q.words:  # a rare word: let the trigram name index pick the candidates
        if trigram and len(w) >= 3:
            ids = {r[0] for r in conn.execute("SELECT rowid FROM name_idx WHERE name_idx MATCH ? LIMIT ?", ("name : " + _fts_phrase(w), CAP + 1))}
            if len(ids) <= CAP:
                driver = ids if driver is None else (driver & ids)
    if driver is not None:
        if not driver:
            return []
        where.append("f.id IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(sorted(driver)))
        hint = ""
    for w in q.words:
        where.append("f.name LIKE ? ESCAPE '\\'")
        args.append(f"%{_like_escape(w)}%")
    for pat in q.patterns:
        if "\\" in pat or "/" in pat:
            where.append("f.path LIKE ? ESCAPE '\\'")
            args.append(wildcard_to_like(pat.replace("/", os.sep).replace("\\", os.sep)))
        else:
            where.append("f.name LIKE ? ESCAPE '\\'")
            args.append(wildcard_to_like(pat))
    if q.date:
        where.append("f.mtime >= ? AND f.mtime < ?")
        args += [q.date[0], q.date[1]]
    sql = f"SELECT f.* FROM files f {hint} WHERE {' AND '.join(where)} ORDER BY f.mtime DESC LIMIT ?"
    args.append(limit * 20)
    rows = [dict(r) for r in conn.execute(sql, args)]
    typed = q.words + q.plain
    joined = " ".join(typed).lower()

    def rank(r):
        name = r["name"].lower()
        if joined and name == joined:
            return 0
        if joined and name.startswith(joined):
            return 1
        if typed and name.startswith(typed[0].lower()):
            return 2
        return 3
    rows.sort(key=lambda r: (rank(r), -(max(r["mtime"] or 0, r.get("last_opened") or 0))))
    return rows[:limit]


def group_versions(rows, cross_folders: bool = False):
    """Keep the newest file of each family, count the others as older."""
    groups = {}
    order = []
    for r in rows:
        key = (r["family"], r["ext"]) if cross_folders else (r["family"], r["ext"], r["folder"])
        if not r["family"]:
            key = ("#", r["id"])
        g = groups.get(key)
        if g is None:
            groups[key] = {"best": r, "older": 0}
            order.append(key)
        else:
            if r["mtime"] > g["best"]["mtime"]:
                g["best"] = r
            g["older"] += 1
    out = []
    for key in order:
        g = groups[key]
        e = dict(g["best"])
        e["older"] = g["older"]
        out.append(e)
    out.sort(key=lambda e: max(e["mtime"] or 0, e.get("last_opened") or 0), reverse=True)
    return out


def merge_folders(folders, entries):
    """Folder rows first, then files, in each column."""
    return list(folders) + list(entries)


def split_columns(entries):
    local = [e for e in entries if e["source"] != "network"]
    net = [e for e in entries if e["source"] == "network"]
    return local, net


def file_history(conn, file_id: int):
    return [dict(r) for r in conn.execute("SELECT version,mtime,size,hash FROM versions WHERE file_id=? ORDER BY version DESC", (file_id,))]


def similar_files(conn, entry: dict, limit: int = 15):
    rows = conn.execute(
        "SELECT id,path,name,mtime,size,source FROM files WHERE deleted=0 AND family=? AND ext=? AND id<>? ORDER BY mtime DESC LIMIT ?",
        (entry["family"], entry["ext"], entry["id"], limit),
    )
    return [dict(r) for r in rows]


def mark_opened(conn, path: str):
    conn.execute("UPDATE files SET last_opened=?, recent=MAX(mtime, ?) WHERE path=?", (time.time(), time.time(), path))
    conn.commit()
