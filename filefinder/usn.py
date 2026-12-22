"""Live updates from the NTFS change journal (USN journal), 0.1.6.

NTFS writes a record for every change on a drive (create, save, rename, delete) into its
change journal, whether File finder runs or not. Reading it needs administrator rights, so
a small Windows service (usn_service.py) reads it and hands the changes to File finder
over a named pipe, as full paths. File finder keeps, per drive, the position it has read
up to (in index.db), so changes made while it was closed are picked up at the next start.

Everything here is plain Python so it can be tested anywhere:
- parse_records: the binary USN_RECORD_V2 / V3 layout.
- DirTable and translate: turn records (file id, parent folder id, name) into paths.
- VolumeState and JournalServer: the service side, reading one drive's journal for a client.
- PipeTransport and UsnFeed: the app side, asking the service and keeping the position.
The Windows calls themselves live in usn_win.py and usn_service.py.
"""
import json
import logging
import re
import struct
import threading
from collections import namedtuple

log = logging.getLogger("usn")

PIPE_PATH = r"\\.\pipe\FileFinderUSN"
PROTOCOL = 1
MAX_EVENTS = 5000

# reason flags (winioctl.h)
DATA_OVERWRITE = 0x00000001
DATA_EXTEND = 0x00000002
DATA_TRUNCATION = 0x00000004
NAMED_DATA = 0x00000070
FILE_CREATE = 0x00000100
FILE_DELETE = 0x00000200
RENAME_OLD_NAME = 0x00001000
RENAME_NEW_NAME = 0x00002000
BASIC_INFO_CHANGE = 0x00008000
HARD_LINK_CHANGE = 0x00010000
STREAM_CHANGE = 0x00200000
CLOSE = 0x80000000

# changes that can matter to the index; security, object id, compression and the like do not
INTERESTING = (DATA_OVERWRITE | DATA_EXTEND | DATA_TRUNCATION | NAMED_DATA | FILE_CREATE | FILE_DELETE
               | RENAME_OLD_NAME | RENAME_NEW_NAME | BASIC_INFO_CHANGE | HARD_LINK_CHANGE | STREAM_CHANGE)

ATTR_DIRECTORY = 0x10
ROOT_RECORD = 5  # the root folder of an NTFS drive is MFT record 5
_LOW48 = (1 << 48) - 1


class UsnRecord(namedtuple("UsnRecord", "frn parent usn reason attrs name")):
    __slots__ = ()

    @property
    def is_dir(self) -> bool:
        return bool(self.attrs & ATTR_DIRECTORY)


JournalInfo = namedtuple("JournalInfo", "id first next")

_V2 = struct.Struct("<IHHQQqqIIIIHH")   # 60 bytes before the name
_V3 = struct.Struct("<IHH16s16sqqIIIIHH")  # 76 bytes before the name


def parse_records(buf: bytes, offset: int = 8, dirs_only: bool = False):
    """Records in a buffer filled by FSCTL_READ_USN_JOURNAL or FSCTL_ENUM_USN_DATA.
    The first 8 bytes of such a buffer are the next position, so records start at 8."""
    n = len(buf)
    out = []
    while offset + 8 <= n:
        length, major = struct.unpack_from("<IH", buf, offset)
        if length < 8 or offset + length > n:
            break
        try:
            if major == 2 and length >= _V2.size:
                (_, _, _, frn, parent, usn, _ts, reason, _src, _sec, attrs, nlen, noff) = _V2.unpack_from(buf, offset)
            elif major == 3 and length >= _V3.size:
                (_, _, _, frn_b, par_b, usn, _ts, reason, _src, _sec, attrs, nlen, noff) = _V3.unpack_from(buf, offset)
                frn, parent = int.from_bytes(frn_b, "little"), int.from_bytes(par_b, "little")
            else:
                offset += length
                continue
            if dirs_only and not attrs & ATTR_DIRECTORY:
                offset += length
                continue
            if noff + nlen > length:
                offset += length
                continue
            name = buf[offset + noff: offset + noff + nlen].decode("utf-16-le", "replace")
            out.append(UsnRecord(frn, parent, usn, reason, attrs, name))
        except struct.error:
            break
        offset += length
    return out


def next_position(buf: bytes) -> int:
    return struct.unpack_from("<q", buf, 0)[0] if len(buf) >= 8 else 0


def is_root(frn: int) -> bool:
    return (frn & _LOW48) == ROOT_RECORD


class DirTable:
    """Folder id -> (parent folder id, name), for every folder on one drive.
    Only folders are kept, which is enough to turn any record into a full path."""

    def __init__(self, volume: str):
        self.volume = volume.rstrip("\\").upper()  # "F:"
        self.dirs = {}

    def __len__(self):
        return len(self.dirs)

    def put(self, frn: int, parent: int, name: str):
        self.dirs[frn] = (parent, name)

    def drop(self, frn: int):
        self.dirs.pop(frn, None)

    def folder_path(self, frn: int):
        """Full path of a folder, or None when part of the chain is not known."""
        parts = []
        cur = frn
        for _ in range(512):
            if is_root(cur):
                return self.volume + "\\" + "\\".join(reversed(parts))
            got = self.dirs.get(cur)
            if got is None:
                return None
            cur, name = got
            parts.append(name)
        return None  # a loop: should never happen

    def path_of(self, parent: int, name: str):
        base = self.folder_path(parent)
        if base is None:
            return None
        return base + name if base.endswith("\\") else base + "\\" + name

    def apply(self, r: UsnRecord):
        """Keep the table in step with one record."""
        if not r.is_dir:
            return
        if r.reason & FILE_DELETE and r.reason & CLOSE:
            self.drop(r.frn)
        elif r.reason & (FILE_CREATE | RENAME_NEW_NAME):
            self.put(r.frn, r.parent, r.name)


def event_of(r: UsnRecord):
    """What one record means for the index: 'created', 'modified', 'deleted' or None.
    Only finished changes count (the record written when the file is closed), apart from
    the old name of a rename, which is only ever in its own record."""
    if not r.reason & INTERESTING:
        return None
    if r.reason & RENAME_OLD_NAME and not r.reason & CLOSE:
        return "deleted"
    if not r.reason & CLOSE:
        return None
    if r.reason & FILE_DELETE:
        return "deleted"
    if r.reason & (FILE_CREATE | RENAME_NEW_NAME):
        return "created"
    return "modified"


def translate(records, table: DirTable):
    """Records -> ([kind, path, is_dir], ...) plus how many could not be placed."""
    events, unknown = [], 0
    for r in records:
        kind = event_of(r)
        if kind is None:
            continue
        p = table.path_of(r.parent, r.name)
        if p is None:
            unknown += 1
            continue
        events.append([kind, p, r.is_dir])
    return events, unknown


# ---------------------------------------------------------------- service side

class VolumeState:
    """One drive's journal, read for clients.

    journal is an object with query() -> JournalInfo, read(start, journal_id) ->
    (next_usn, [UsnRecord]) for one buffer, and enum_dirs() -> [UsnRecord] of every folder.
    The folder table is built in the background the first time; until then clients are
    told to come back (warming)."""

    def __init__(self, volume: str, journal, background: bool = True):
        self.volume = volume
        self.journal = journal
        self.background = background
        self.lock = threading.Lock()
        self.table = None
        self.table_journal = None
        self.table_usn = 0
        self.building = False
        self.build_error = ""

    def _build(self):
        try:
            info = self.journal.query()
            table = DirTable(self.volume)
            n = 0
            for r in self.journal.enum_dirs():
                table.put(r.frn, r.parent, r.name)
                n += 1
            with self.lock:
                self.table, self.table_journal, self.table_usn = table, info.id, info.next
                self.build_error = ""
            log.info("%s: %d folders listed, journal %x from %d", self.volume, n, info.id, info.next)
        except Exception as e:  # pragma: no cover - Windows only in practice
            log.exception("%s: could not list folders", self.volume)
            self.build_error = str(e) or e.__class__.__name__
        finally:
            self.building = False

    def _start_build(self):
        if self.building:
            return
        self.building = True
        if self.background:
            threading.Thread(target=self._build, daemon=True, name="usn-build-" + self.volume).start()
        else:
            self._build()

    def read(self, journal_id, start, limit: int = MAX_EVENTS) -> dict:
        info = self.journal.query()
        if journal_id is None or start is None:
            # a new client: it starts from now; build the folder table meanwhile
            if self.table is None or self.table_journal != info.id:
                self._start_build()
            return {"journal": info.id, "next": info.next, "events": [], "start": True}
        if journal_id != info.id or start < info.first or start > info.next:
            # the journal was recreated, or it wrapped past what the client read: it needs a scan
            if self.table is None or self.table_journal != info.id:
                self._start_build()
            return {"journal": info.id, "next": info.next, "events": [], "reset": True}
        if self.table is None or self.table_journal != info.id:
            self._start_build()
            if self.table is None or self.table_journal != info.id:
                err = self.build_error
                return {"journal": info.id, "next": start, "events": [], "warming": True, **({"note": err} if err else {})}
        with self.lock:
            return self._read_locked(info, start, limit)

    def _read_locked(self, info, start, limit):
        events, unknown = [], 0
        pos = min(start, self.table_usn)
        sent_to = start
        while pos < info.next and len(events) < limit:
            nxt, recs = self.journal.read(pos, info.id)
            if not recs and nxt <= pos:
                break
            for r in recs:
                if r.usn >= start:  # place it with the folders as they were at that moment
                    ev, unk = translate((r,), self.table)
                    events.extend(ev)
                    unknown += unk
                if r.usn >= self.table_usn:
                    self.table.apply(r)
            self.table_usn = max(self.table_usn, nxt)
            pos = max(nxt, pos + 1) if not recs else nxt
            if pos > start:
                sent_to = pos
        out = {"journal": info.id, "next": max(sent_to, start), "events": events}
        if sent_to < info.next:
            out["more"] = True
        if unknown:
            out["unknown"] = unknown
            log.info("%s: %d changes could not be placed in a folder", self.volume, unknown)
        return out


_VOLUME = re.compile(r"^[A-Za-z]:$")


class JournalServer:
    """Answers requests from File finder. open_volume(letter) returns a journal object
    (see VolumeState) or raises OSError with a readable reason."""

    def __init__(self, open_volume, version: str = "", background: bool = True):
        self.open_volume = open_volume
        self.version = version
        self.background = background
        self.volumes = {}
        self.lock = threading.Lock()

    def _state(self, vol: str) -> VolumeState:
        with self.lock:
            st = self.volumes.get(vol)
            if st is None:
                st = VolumeState(vol, self.open_volume(vol), background=self.background)
                self.volumes[vol] = st
            return st

    def forget(self, vol: str):
        with self.lock:
            st = self.volumes.pop(vol, None)
        if st is not None:
            try:
                st.journal.close()
            except Exception:
                pass

    def handle(self, req) -> dict:
        if not isinstance(req, dict):
            return {"error": "bad request"}
        op = req.get("op")
        if op == "ping":
            return {"ok": True, "version": self.version, "protocol": PROTOCOL}
        if op != "read":
            return {"error": "unknown request"}
        vol = str(req.get("volume", "")).upper()
        if not _VOLUME.match(vol):
            return {"error": "not a drive letter"}
        journal, start = req.get("journal"), req.get("usn")
        if (journal is not None and not isinstance(journal, int)) or (start is not None and not isinstance(start, int)):
            return {"error": "bad position"}
        try:
            limit = max(1, min(MAX_EVENTS, int(req.get("limit", MAX_EVENTS))))
        except (TypeError, ValueError):
            limit = MAX_EVENTS
        try:
            return self._state(vol).read(journal, start, limit)
        except OSError as e:
            self.forget(vol)  # a drive that went away is opened again next time
            return {"error": f"{vol} {e.strerror or e}", "volume_error": True}
        except Exception as e:  # pragma: no cover
            log.exception("read %s failed", vol)
            self.forget(vol)
            return {"error": f"{vol}: {e}"}


class LineBuffer:
    """Splits a byte stream into JSON lines."""

    def __init__(self, max_bytes: int = 64 * 1024 * 1024):
        self.buf = b""
        self.max_bytes = max_bytes

    def feed(self, data: bytes):
        self.buf += data
        if len(self.buf) > self.max_bytes:
            raise ValueError("message too long")
        out = []
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            if line.strip():
                out.append(json.loads(line.decode("utf-8")))
        return out


def encode(msg: dict) -> bytes:
    return json.dumps(msg, separators=(",", ":")).encode("utf-8") + b"\n"


# ---------------------------------------------------------------- app side

class ServiceDown(OSError):
    """The service did not answer."""


class PipeTransport:
    """One connection to the service. request() raises ServiceDown when it is not there."""

    def __init__(self, path: str = PIPE_PATH, opener=None):
        self.path = path
        self.opener = opener or (lambda: open(self.path, "r+b", buffering=0))
        self.f = None
        self.lines = LineBuffer()

    def request(self, msg: dict) -> dict:
        try:
            if self.f is None:
                self.f = self.opener()
                self.lines = LineBuffer()
            self.f.write(encode(msg))
            while True:
                data = self.f.read(65536)
                if not data:
                    raise ServiceDown("the service closed the connection")
                got = self.lines.feed(data)
                if got:
                    return got[0]
        except (OSError, ValueError) as e:
            self.close()
            if isinstance(e, ServiceDown):
                raise
            raise ServiceDown(str(e)) from e

    def close(self):
        f, self.f = self.f, None
        if f is not None:
            try:
                f.close()
            except OSError:
                pass


class FeedError(Exception):
    """The service could not read this drive (not NTFS, gone, no journal)."""


Batch = namedtuple("Batch", "events scan more")


class UsnFeed:
    """Reads one drive's changes from the service, from where File finder stopped last time.

    load() returns the saved position ("journal:usn") or None; save(text) stores it. The
    position is saved only by commit(), which the watcher calls once the changes read so
    far are in the index, so nothing is lost if File finder stops in between."""

    def __init__(self, volume: str, request, load, save):
        self.volume = volume.rstrip("\\").upper()
        self.request = request
        self.load, self.save = load, save
        self.journal = self.pos = self.saved = None
        self.loaded = False

    def _load(self):
        self.loaded = True
        raw = self.load()
        try:
            j, u = str(raw).split(":")
            self.journal, self.pos = int(j), int(u)
            self.saved = self.pos
        except (TypeError, ValueError):
            self.journal = self.pos = None

    def poll(self, limit: int = MAX_EVENTS) -> Batch:
        if not self.loaded:
            self._load()
        resp = self.request({"op": "read", "volume": self.volume, "journal": self.journal, "usn": self.pos, "limit": limit})
        if not isinstance(resp, dict):
            raise FeedError("bad answer")
        if "error" in resp:
            raise FeedError(resp["error"])
        if resp.get("warming"):
            return Batch([], False, False)
        had = self.pos is not None
        self.journal, self.pos = int(resp["journal"]), int(resp["next"])
        scan = bool(resp.get("reset")) and had
        if resp.get("reset") or resp.get("start"):
            self.commit()  # nothing waits from before this point
        return Batch(resp.get("events") or [], scan, bool(resp.get("more")))

    def commit(self):
        if self.pos is not None and self.pos != self.saved:
            self.save(f"{self.journal}:{self.pos}")
            self.saved = self.pos


def volume_of(path: str):
    """'F:' for a path on a drive letter, None for \\\\server\\share and the like."""
    p = (path or "").replace("/", "\\")
    if len(p) >= 2 and p[1] == ":" and p[0].isalpha() and (len(p) == 2 or p[2] == "\\"):
        return p[0].upper() + ":"
    return None
