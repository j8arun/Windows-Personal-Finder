"""Thin Windows wrappers for reading one drive's change journal (0.1.6).

Used only inside the File finder service, which runs with the rights that opening a
drive needs. Everything that can be tested without Windows is in usn.py; this file is
only the DeviceIoControl calls, through ctypes.
"""
import ctypes
import logging
import struct
import sys

from . import usn

log = logging.getLogger("usn_win")
IS_WIN = sys.platform == "win32"

FSCTL_ENUM_USN_DATA = 0x000900B3
FSCTL_READ_USN_JOURNAL = 0x000900BB
FSCTL_CREATE_USN_JOURNAL = 0x000900E7
FSCTL_QUERY_USN_JOURNAL = 0x000900F4

ERROR_HANDLE_EOF = 38
ERROR_JOURNAL_DELETE_IN_PROGRESS = 1178
ERROR_JOURNAL_NOT_ACTIVE = 1179
ERROR_JOURNAL_ENTRY_DELETED = 1181

GENERIC_READ = 0x80000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 0x1, 0x2
OPEN_EXISTING = 3
DRIVE_FIXED = 3
BUF_SIZE = 1024 * 1024

if IS_WIN:
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.DeviceIoControl.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    k32.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                          ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                          wintypes.DWORD]
    INVALID = wintypes.HANDLE(-1).value


def _err(what: str) -> OSError:
    code = ctypes.get_last_error() if IS_WIN else 0
    msg = ctypes.FormatError(code).strip() if IS_WIN and code else what
    e = OSError(code, f"{what}: {msg}")
    e.winerror_code = code
    return e


def check_drive(volume: str) -> str:
    """'' when the drive is a local NTFS drive, otherwise why it is not."""
    if not IS_WIN:
        return "only on Windows"
    root = volume + "\\"
    kind = k32.GetDriveTypeW(root)
    if kind != DRIVE_FIXED:
        return "not a local drive"
    fs = ctypes.create_unicode_buffer(64)
    if not k32.GetVolumeInformationW(root, None, 0, None, None, None, fs, 64):
        return "cannot read the drive"
    if fs.value.upper() != "NTFS":
        return f"a {fs.value} drive, not NTFS"
    return ""


class Volume:
    """One open drive. Raises OSError with a readable message when something fails."""

    def __init__(self, volume: str, create_journal: bool = True):
        why = check_drive(volume)
        if why:
            raise OSError(0, why)
        self.volume = volume
        self.h = k32.CreateFileW("\\\\.\\" + volume, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                                 OPEN_EXISTING, 0, None)
        if self.h == INVALID or not self.h:
            raise _err(f"cannot open {volume}")
        try:
            self.query()
        except OSError as e:
            if getattr(e, "winerror_code", 0) == ERROR_JOURNAL_NOT_ACTIVE and create_journal:
                self._create()
                self.query()
            else:
                self.close()
                raise

    def _ioctl(self, code, inp: bytes, out_size: int):
        # a buffer per call: the folder listing and the journal reads run on different threads
        got = wintypes.DWORD(0)
        ibuf = ctypes.create_string_buffer(inp, len(inp)) if inp else None
        obuf = ctypes.create_string_buffer(max(out_size, 1))
        ok = k32.DeviceIoControl(self.h, code, ibuf, len(inp) if inp else 0, obuf if out_size else None, out_size,
                                 ctypes.byref(got), None)
        if not ok:
            return None, ctypes.get_last_error()
        return obuf.raw[:got.value], 0

    def _create(self):
        # CREATE_USN_JOURNAL_DATA: 32 MB journal, grows 8 MB at a time (the Windows defaults)
        data, code = self._ioctl(FSCTL_CREATE_USN_JOURNAL, struct.pack("<QQ", 32 << 20, 8 << 20), 0)
        if data is None:
            ctypes.set_last_error(code)
            raise _err(f"cannot switch on the change journal of {self.volume}")
        log.info("switched on the change journal of %s", self.volume)

    def query(self) -> usn.JournalInfo:
        data, code = self._ioctl(FSCTL_QUERY_USN_JOURNAL, b"", 80)
        if data is None:
            ctypes.set_last_error(code)
            raise _err(f"cannot read the change journal of {self.volume}")
        jid, first, nxt = struct.unpack_from("<Qqq", data, 0)
        return usn.JournalInfo(jid, first, nxt)

    def read(self, start: int, journal_id: int):
        """One buffer of records from start: (next_usn, [UsnRecord])."""
        # READ_USN_JOURNAL_DATA_V0: StartUsn, ReasonMask, ReturnOnlyOnClose, Timeout, BytesToWaitFor, UsnJournalID
        inp = struct.pack("<qIIQQQ", start, 0xFFFFFFFF, 0, 0, 0, journal_id)
        data, code = self._ioctl(FSCTL_READ_USN_JOURNAL, inp, BUF_SIZE)
        if data is None:
            ctypes.set_last_error(code)
            raise _err(f"cannot read the change journal of {self.volume}")
        return usn.next_position(data), usn.parse_records(data)

    def enum_dirs(self):
        """Every folder on the drive, read from the Master File Table."""
        start, out = 0, []
        while True:
            # MFT_ENUM_DATA_V0: StartFileReferenceNumber, LowUsn, HighUsn
            data, code = self._ioctl(FSCTL_ENUM_USN_DATA, struct.pack("<Qqq", start, 0, 0x7FFFFFFFFFFFFFFF), BUF_SIZE)
            if data is None:
                if code == ERROR_HANDLE_EOF:
                    return out
                ctypes.set_last_error(code)
                raise _err(f"cannot list the folders of {self.volume}")
            nxt = usn.next_position(data)
            out.extend(usn.parse_records(data, dirs_only=True))
            if nxt == start or len(data) <= 8:
                return out
            start = nxt

    def close(self):
        h, self.h = getattr(self, "h", None), None
        if h and h != INVALID:
            k32.CloseHandle(h)
