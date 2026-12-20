"""Small Windows-only helpers, all through ctypes so nothing extra is installed.
Every function degrades quietly on other systems so the rest can be tested."""
import ctypes
import logging
import os
import subprocess
import sys

log = logging.getLogger("winutil")
IS_WIN = sys.platform == "win32"

if IS_WIN:
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    user32.GetClipboardOwner.restype = wintypes.HWND
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]


# ---- secrets: encrypted with the Windows login (DPAPI) --------------------

_ENTROPY = b"FileFinder-notes"


def secure_storage() -> bool:
    return IS_WIN


def encrypt(data: bytes) -> bytes:
    if not IS_WIN:
        return b"PLAIN!" + data  # test fallback only, never used on Windows
    buf_in = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    buf_e = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_e = DATA_BLOB(len(_ENTROPY), ctypes.cast(buf_e, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), "FileFinder", ctypes.byref(blob_e), None, None, 0, ctypes.byref(blob_out)):
        raise OSError("Windows could not encrypt the note")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def decrypt(data: bytes) -> bytes:
    if not IS_WIN:
        return data[len(b"PLAIN!"):]
    buf_in = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    buf_e = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_e = DATA_BLOB(len(_ENTROPY), ctypes.cast(buf_e, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(blob_e), None, None, 0, ctypes.byref(blob_out)):
        raise OSError("This note was encrypted by another Windows account or PC and cannot be opened here")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


# ---- clipboard ------------------------------------------------------------

def clipboard_is_private() -> bool:
    """True when the app that copied asked Windows not to record it (password managers do)."""
    if not IS_WIN:
        return False
    try:
        fmt = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
        if user32.IsClipboardFormatAvailable(fmt):
            return True
        fmt2 = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
        if user32.IsClipboardFormatAvailable(fmt2) and user32.OpenClipboard(None):
            try:
                h = user32.GetClipboardData(fmt2)
                if h:
                    ptr = kernel32.GlobalLock(h)
                    if ptr:
                        val = ctypes.c_uint32.from_address(ptr).value
                        kernel32.GlobalUnlock(h)
                        return val == 0
            finally:
                user32.CloseClipboard()
    except Exception:
        log.exception("clipboard privacy check failed")
    return False


def clipboard_owner_app() -> str:
    """File name of the program that last set the clipboard, e.g. 'EXCEL.EXE'."""
    if not IS_WIN:
        return ""
    try:
        hwnd = user32.GetClipboardOwner()
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        log.exception("clipboard owner lookup failed")
    return ""


# ---- opening things -------------------------------------------------------

def open_path(path: str) -> None:
    if IS_WIN:
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def open_folder(path: str) -> None:
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    open_path(folder)


def reveal_in_explorer(path: str) -> None:
    if IS_WIN:
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        open_folder(path)


def force_foreground(hwnd: int) -> None:
    """Windows only lets the active program take focus; borrow its input queue for a moment."""
    if not IS_WIN:
        return
    try:
        fg = user32.GetForegroundWindow()
        cur = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(fg_tid, cur, True)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(fg_tid, cur, False)
    except Exception:
        log.exception("could not bring the window to the front")


def lower_thread_priority() -> None:
    if IS_WIN:
        try:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), -1)  # below normal
        except Exception:
            pass


def message_box(title: str, text: str) -> None:
    if IS_WIN:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40 | 0x1000)
    else:
        print(title, text)


# ---- global hotkey and mouse ---------------------------------------------

MOD = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
VK = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
      "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
      "`": 0xC0}


def parse_hotkey(spec: str):
    mods, vk = 0, None
    for part in [p.strip().lower() for p in spec.split("+") if p.strip()]:
        if part in MOD:
            mods |= MOD[part]
        elif part in VK:
            vk = VK[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
    if vk is None:
        raise ValueError(f"Cannot read hotkey '{spec}'")
    return mods, vk


def ctrl_is_down() -> bool:
    return bool(IS_WIN and (user32.GetAsyncKeyState(0x11) & 0x8000))
