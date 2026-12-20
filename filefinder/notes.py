"""Notes, secrets and clipboard history. Lives in notes.db, separate from the
rebuildable file index. Secrets are encrypted with the Windows login and only
their title and tags are searchable."""
import json
import re
import time

from . import daterange, db, winutil
from .search import tokenize, wildcard_to_like, _like_escape

DAY = 86400


def _auto_title(body: str) -> str:
    first = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
    return (first[:60] + "…") if len(first) > 60 else first or "Untitled"


class NotesStore:
    def __init__(self, path: str, cfg: dict):
        self.cfg = cfg
        self.conn = db.connect(path)
        db.init_notes(self.conn)

    # ---- writing
    def add(self, body: str, title: str = "", tags: str = "", secret: bool = False, keep: bool = True, source_app: str = "") -> int:
        now = time.time()
        title = title.strip() or _auto_title(body if not secret else "Secret note")
        if secret:
            cur = self.conn.execute(
                "INSERT INTO items(kind,title,body,body_enc,tags,source_app,created,updated,expires) VALUES('secret',?,NULL,?,?,?,?,?,NULL)",
                (title, winutil.encrypt(body.encode("utf-8")), tags.strip(), source_app, now, now),
            )
        else:
            cur = self.conn.execute(
                "INSERT INTO items(kind,title,body,tags,source_app,created,updated,expires) VALUES('note',?,?,?,?,?,?,NULL)",
                (title, body, tags.strip(), source_app, now, now),
            )
        self.conn.commit()
        return cur.lastrowid

    def add_clip(self, body: str, source_app: str = "") -> int:
        now = time.time()
        keep = int(self.cfg["clipboard"]["keep_days"])
        row = self.conn.execute("SELECT id FROM items WHERE kind='clip' AND body=?", (body,)).fetchone()
        if row:
            self.conn.execute("UPDATE items SET updated=?, expires=?, source_app=? WHERE id=?", (now, now + keep * DAY, source_app, row[0]))
            self.conn.commit()
            return row[0]
        cur = self.conn.execute(
            "INSERT INTO items(kind,title,body,tags,source_app,created,updated,expires) VALUES('clip',?,?,'',?,?,?,?)",
            (_auto_title(body), body, source_app, now, now, now + keep * DAY),
        )
        self.conn.commit()
        return cur.lastrowid

    def pin(self, item_id: int) -> None:
        self.conn.execute("UPDATE items SET kind='note', expires=NULL WHERE id=? AND kind='clip'", (item_id,))
        self.conn.commit()

    def delete(self, item_id: int) -> None:
        self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
        self.conn.commit()

    def delete_last_clip(self) -> bool:
        row = self.conn.execute("SELECT id FROM items WHERE kind='clip' ORDER BY updated DESC LIMIT 1").fetchone()
        if row:
            self.delete(row[0])
        return bool(row)

    def clear_clips(self) -> int:
        n = self.conn.execute("DELETE FROM items WHERE kind='clip'").rowcount
        self.conn.commit()
        return n

    def purge_expired(self) -> int:
        n = self.conn.execute("DELETE FROM items WHERE expires IS NOT NULL AND expires < ?", (time.time(),)).rowcount
        self.conn.commit()
        return n

    # ---- reading
    def body_of(self, item_id: int) -> str:
        r = self.conn.execute("SELECT kind,body,body_enc FROM items WHERE id=?", (item_id,)).fetchone()
        if not r:
            return ""
        if r["kind"] == "secret":
            return winutil.decrypt(bytes(r["body_enc"])).decode("utf-8")
        return r["body"] or ""

    def search(self, text: str, cfg: dict, kinds=("note", "secret", "clip"), limit: int = 200):
        toks = tokenize(text)
        specs, rest = daterange.split_tokens(toks)
        rng = daterange.resolve(specs, cfg)
        where = ["kind IN (%s)" % ",".join("?" * len(kinds))]
        args = list(kinds)
        for t in rest:
            if t.lower().startswith(("ext:", "type:")):
                continue
            if "*" in t or "?" in t:
                like = wildcard_to_like(t)
                where.append("(title LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')")
                args += [like, like, like]
            else:
                like = f"%{_like_escape(t)}%"
                where.append("(title LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')")
                args += [like, like, like]
        if rng:
            where.append("updated >= ? AND updated < ?")
            args += [rng[0], rng[1]]
        sql = f"SELECT id,kind,title,tags,source_app,created,updated,substr(body,1,160) AS preview FROM items WHERE {' AND '.join(where)} ORDER BY updated DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args)]

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    def export_json(self, path: str, include_secrets: bool = True) -> int:
        out = []
        for r in self.conn.execute("SELECT * FROM items WHERE kind<>'clip' ORDER BY created"):
            d = {"kind": r["kind"], "title": r["title"], "tags": r["tags"], "created": r["created"], "updated": r["updated"]}
            if r["kind"] == "secret":
                d["body"] = winutil.decrypt(bytes(r["body_enc"])).decode("utf-8") if include_secrets else None
            else:
                d["body"] = r["body"]
            out.append(d)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2, ensure_ascii=False)
        return len(out)
