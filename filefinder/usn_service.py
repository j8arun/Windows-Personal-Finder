"""The File finder service (0.1.6): reads the NTFS change journal for File finder.

Reading a drive's change journal needs administrator rights, so, like Everything, File
finder can install a small Windows service for it. The service:
- runs as its own small program, FileFinderService.exe, copied to
  C:\\Program Files\\FileFinder Service when you install it from Settings (Windows asks for
  administrator permission once). Only administrators can change files there.
- only answers File finder on this PC, through the named pipe \\\\.\\pipe\\FileFinderUSN,
  and only the Windows user who installed it (plus SYSTEM and administrators) can use it.
- only sends file and folder paths of local NTFS drives that File finder asks for. It does
  not read files, and File finder still applies its own folders, exclusions and file types.
- logs to C:\\ProgramData\\FileFinder\\usn-service.log.

The parts that read the journal and turn it into paths are in usn.py (tested anywhere)
and usn_win.py (Windows calls). This file is the service host and the install helpers.
"""
import ctypes
import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__, usn

log = logging.getLogger("usn_service")
IS_WIN = sys.platform == "win32"

SERVICE_NAME = "FileFinderUSN"
DISPLAY_NAME = "File finder change journal"
DESCRIPTION = ("Reads the NTFS change journal of local drives so File finder sees new, changed and deleted "
               "files at once, also those changed while it was closed. Remove it from File finder's Settings.")
SERVICE_EXE = "FileFinderService.exe"
SERVICE_DIR_NAME = "FileFinder Service"
_SID = re.compile(r"^S-1-[0-9]+(-[0-9]+){1,14}$")

try:  # pywin32; only needed on Windows
    import pywintypes  # noqa: F401
    import servicemanager
    import win32event
    import win32file
    import win32pipe
    import win32security
    import win32service
    import win32serviceutil
    HAVE_PYWIN32 = True
except Exception:  # pragma: no cover - depends on the PC
    HAVE_PYWIN32 = False
    win32serviceutil = None


# ---------------------------------------------------------------- small pure helpers (tested)

def valid_sid(sid: str) -> bool:
    return bool(sid) and bool(_SID.match(sid))


def pipe_sddl(owner_sid: str) -> str:
    """Who may talk to the service: SYSTEM, administrators and the user who installed it."""
    rules = "(A;;GA;;;SY)(A;;GA;;;BA)"
    if valid_sid(owner_sid):
        rules += f"(A;;GRGW;;;{owner_sid})"
    else:
        rules += "(A;;GRGW;;;IU)"  # interactive users; only when no owner was given
    return "D:P" + rules


def owner_from_args(argv) -> str:
    for i, a in enumerate(argv):
        if a == "--owner-sid" and i + 1 < len(argv) and valid_sid(argv[i + 1]):
            return argv[i + 1]
    return ""


def service_command(dest_dir: Path, owner_sid: str) -> str:
    """The command line Windows runs for the service."""
    exe = Path(dest_dir) / SERVICE_EXE
    cmd = f'"{exe}"'
    if valid_sid(owner_sid):
        cmd += f" --owner-sid {owner_sid}"
    return cmd


def install_dir() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / SERVICE_DIR_NAME


def log_dir() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "FileFinder"


def bundled_service_dir(app_dir: Path) -> Path:
    """Where build_exe.bat puts the service program next to File finder."""
    return Path(app_dir) / "service"


# ---------------------------------------------------------------- state, as File finder sees it

STATE_TEXT = {
    "running": "installed and running",
    "old": "installed, but an older version: press Update service",
    "stopped": "installed, but not running",
    "missing": "not installed",
    "nopywin32": "needs the pywin32 package (run setup_packages.bat)",
    "notwindows": "only on Windows",
}


def ping(timeout_s: float = 2.0):
    """The service's version when it answers, else None."""
    if not IS_WIN:
        return None
    t = usn.PipeTransport()
    result = {}

    def go():
        try:
            result["r"] = t.request({"op": "ping"})
        except Exception:
            pass
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(timeout_s)
    t.close()
    r = result.get("r") or {}
    return r.get("version") if r.get("ok") else None


def service_state() -> str:
    """running, old, stopped, missing, nopywin32 or notwindows."""
    if not IS_WIN:
        return "notwindows"
    if not HAVE_PYWIN32:
        return "nopywin32"
    try:
        st = win32serviceutil.QueryServiceStatus(SERVICE_NAME)[1]
    except Exception:
        return "missing"
    if st != win32service.SERVICE_RUNNING:
        return "stopped"
    v = ping()
    if v is not None and v != __version__:
        return "old"
    return "running"


# ---------------------------------------------------------------- asking Windows for admin rights

def current_user_sid() -> str:
    """The SID of the user running File finder (not elevated), passed to the installer."""
    if not IS_WIN:
        return ""
    if HAVE_PYWIN32:
        try:
            import win32api
            tok = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
            sid = win32security.GetTokenInformation(tok, win32security.TokenUser)[0]
            return win32security.ConvertSidToStringSid(sid)
        except Exception:
            log.exception("could not read the user's SID")
    try:
        out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=10,
                             creationflags=0x08000000).stdout
        sid = out.strip().split(",")[-1].strip().strip('"')
        return sid if valid_sid(sid) else ""
    except Exception:
        return ""


def elevated_command(action: str, owner_sid: str = ""):
    """(program, parameters, folder) to run File finder elevated for install or remove."""
    from .config import APP_DIR
    args = f"--{action}-service"
    if valid_sid(owner_sid):
        args += f" --owner-sid {owner_sid}"
    if getattr(sys, "frozen", False):
        return sys.executable, args, str(APP_DIR)
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-len("pythonw.exe")] + "python.exe"
    return exe, f'"{APP_DIR / "launcher.py"}" {args}', str(APP_DIR)


def run_elevated(program: str, params: str, folder: str, timeout_s: int = 120):
    """Runs a program as administrator (Windows shows its permission prompt) and waits.
    Returns its exit code, or None when the prompt was declined or it could not start."""
    if not IS_WIN:
        return None
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00008000  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NO_CONSOLE
    info.lpVerb, info.lpFile, info.lpParameters, info.lpDirectory = "runas", program, params, folder
    info.nShow = 0  # hidden
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        log.info("elevated start refused, error %s", ctypes.get_last_error())
        return None
    try:
        k32.WaitForSingleObject(info.hProcess, timeout_s * 1000)
        code = wintypes.DWORD(259)
        k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return code.value
    finally:
        k32.CloseHandle(info.hProcess)


RESULT_TEXT = {
    0: "",
    2: "the pywin32 package is missing (run setup_packages.bat)",
    3: "the service program is missing; build the exe with build_exe.bat and run install_to_c.bat",
    4: "Windows did not let File finder install the service (see usn-service.log in C:\\ProgramData\\FileFinder)",
    259: "it is still working; check Settings again in a minute",
}


def install_elevated():
    """(ok, message). Asks Windows for admin rights and installs or updates the service."""
    if not IS_WIN:
        return False, "The service works only on Windows."
    code = run_elevated(*elevated_command("install", current_user_sid()))
    if code is None:
        return False, "The service was not installed: the administrator prompt was declined or could not open."
    if code == 0:
        return True, "The service is installed and running."
    return False, "The service was not installed: " + RESULT_TEXT.get(code, f"error {code} (see usn-service.log)") + "."


def remove_elevated():
    if not IS_WIN:
        return False, "The service works only on Windows."
    code = run_elevated(*elevated_command("remove"))
    if code is None:
        return False, "The service was not removed: the administrator prompt was declined or could not open."
    if code == 0:
        return True, "The service is removed."
    return False, "The service was not removed: " + RESULT_TEXT.get(code, f"error {code} (see usn-service.log)") + "."


# ---------------------------------------------------------------- run elevated: install and remove

def _setup_log():
    d = log_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(d / "usn-service.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        if not any(isinstance(x, logging.handlers.RotatingFileHandler) for x in root.handlers):
            root.addHandler(h)
    except OSError:
        pass


def _stop_and_wait(hs, seconds=20):
    try:
        st = win32service.QueryServiceStatus(hs)[1]
        if st != win32service.SERVICE_STOPPED:
            win32service.ControlService(hs, win32service.SERVICE_CONTROL_STOP)
    except Exception:
        pass
    end = time.time() + seconds
    while time.time() < end:
        try:
            if win32service.QueryServiceStatus(hs)[1] == win32service.SERVICE_STOPPED:
                return True
        except Exception:
            return True
        time.sleep(0.5)
    return False


def cli_install(argv) -> int:
    """Runs elevated: copy the service program to Program Files, register it, start it."""
    _setup_log()
    if not HAVE_PYWIN32:
        log.error("install: pywin32 is missing")
        return 2
    from .config import APP_DIR
    src = bundled_service_dir(APP_DIR)
    if not (src / SERVICE_EXE).exists():
        log.error("install: %s not found", src / SERVICE_EXE)
        return 3
    owner = owner_from_args(argv)
    dest = install_dir()
    try:
        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)
        try:
            try:
                hs = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS)
            except Exception:
                hs = None
            if hs is not None:
                _stop_and_wait(hs)
            for i in range(10):  # the old program may take a moment to let go of its files
                try:
                    shutil.copytree(src, dest, dirs_exist_ok=True)
                    break
                except OSError:
                    if i == 9:
                        raise
                    time.sleep(1)
            cmd = service_command(dest, owner)
            if hs is None:
                hs = win32service.CreateService(
                    scm, SERVICE_NAME, DISPLAY_NAME, win32service.SERVICE_ALL_ACCESS,
                    win32service.SERVICE_WIN32_OWN_PROCESS, win32service.SERVICE_AUTO_START,
                    win32service.SERVICE_ERROR_NORMAL, cmd, None, 0, None, None, None)
            else:
                win32service.ChangeServiceConfig(
                    hs, win32service.SERVICE_WIN32_OWN_PROCESS, win32service.SERVICE_AUTO_START,
                    win32service.SERVICE_ERROR_NORMAL, cmd, None, 0, None, None, None, DISPLAY_NAME)
            try:
                win32service.ChangeServiceConfig2(hs, win32service.SERVICE_CONFIG_DESCRIPTION, DESCRIPTION)
                win32service.ChangeServiceConfig2(hs, win32service.SERVICE_CONFIG_FAILURE_ACTIONS, {
                    "ResetPeriod": 24 * 3600, "RebootMsg": None, "Command": None,
                    "Actions": [(win32service.SC_ACTION_RESTART, 60000)] * 3})
            except Exception:
                log.exception("install: could not set the description or restart rule")
            win32service.StartService(hs, None)
            win32service.CloseServiceHandle(hs)
        finally:
            win32service.CloseServiceHandle(scm)
    except Exception:
        log.exception("install failed")
        return 4
    log.info("installed %s %s in %s (owner %s)", SERVICE_NAME, __version__, dest, owner or "interactive users")
    return 0


def cli_remove(argv=()) -> int:
    _setup_log()
    if not HAVE_PYWIN32:
        return 2
    try:
        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)
        try:
            try:
                hs = win32service.OpenService(scm, SERVICE_NAME, win32service.SERVICE_ALL_ACCESS)
            except Exception:
                hs = None
            if hs is not None:
                _stop_and_wait(hs)
                win32service.DeleteService(hs)
                win32service.CloseServiceHandle(hs)
        finally:
            win32service.CloseServiceHandle(scm)
    except Exception:
        log.exception("remove failed")
        return 4
    dest = install_dir()
    for _ in range(10):
        try:
            if dest.exists():
                shutil.rmtree(dest)
            break
        except OSError:
            time.sleep(1)
    log.info("removed %s", SERVICE_NAME)
    return 0


# ---------------------------------------------------------------- the service itself (Windows only)

class PipeServer:
    """Answers File finder on the named pipe, one thread per connection."""

    def __init__(self, server: usn.JournalServer, owner_sid: str):
        self.server = server
        self.sddl = pipe_sddl(owner_sid)
        self.stopping = threading.Event()

    def _new_pipe(self):
        sa = win32security.SECURITY_ATTRIBUTES()
        sa.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            self.sddl, win32security.SDDL_REVISION_1)
        return win32pipe.CreateNamedPipe(
            usn.PIPE_PATH, win32pipe.PIPE_ACCESS_DUPLEX,
            win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT | 0x8,  # 0x8: no remote clients
            win32pipe.PIPE_UNLIMITED_INSTANCES, 1 << 20, 1 << 16, 0, sa)

    def serve(self):
        while not self.stopping.is_set():
            h = self._new_pipe()
            try:
                win32pipe.ConnectNamedPipe(h, None)
            except pywintypes.error as e:
                if e.winerror != 535:  # ERROR_PIPE_CONNECTED is fine
                    win32file.CloseHandle(h)
                    if not self.stopping.is_set():
                        log.warning("pipe connect failed: %s", e)
                        time.sleep(1)
                    continue
            if self.stopping.is_set():
                win32file.CloseHandle(h)
                break
            threading.Thread(target=self._client, args=(h,), daemon=True, name="usn-client").start()

    def _client(self, h):
        lines = usn.LineBuffer(1 << 20)
        try:
            while not self.stopping.is_set():
                _, data = win32file.ReadFile(h, 65536)
                if not data:
                    break
                for req in lines.feed(bytes(data)):
                    win32file.WriteFile(h, usn.encode(self.server.handle(req)))
        except pywintypes.error:
            pass  # File finder closed its end
        except Exception:
            log.exception("client error")
        finally:
            try:
                win32pipe.DisconnectNamedPipe(h)
            except Exception:
                pass
            win32file.CloseHandle(h)

    def stop(self):
        self.stopping.set()
        try:  # wake the thread waiting in ConnectNamedPipe
            with open(usn.PIPE_PATH, "r+b", buffering=0):
                pass
        except OSError:
            pass


if HAVE_PYWIN32:
    class UsnService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = DISPLAY_NAME
        _svc_description_ = DESCRIPTION

        def __init__(self, args):
            super().__init__(args)
            self.stop_evt = win32event.CreateEvent(None, 0, 0, None)
            self.pipe = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            if self.pipe is not None:
                self.pipe.stop()
            win32event.SetEvent(self.stop_evt)

        def SvcDoRun(self):
            from . import usn_win
            _setup_log()
            owner = owner_from_args(sys.argv)
            log.info("service %s starting, owner %s", __version__, owner or "interactive users")
            server = usn.JournalServer(usn_win.Volume, version=__version__)
            self.pipe = PipeServer(server, owner)
            t = threading.Thread(target=self.pipe.serve, daemon=True, name="usn-pipe")
            t.start()
            win32event.WaitForSingleObject(self.stop_evt, win32event.INFINITE)
            log.info("service stopping")


def service_main() -> int:
    """Entry point of FileFinderService.exe. Windows starts it; run by hand it says so."""
    if not (IS_WIN and HAVE_PYWIN32):
        print("The File finder service runs only on Windows, with pywin32.")
        return 2
    if any(a in ("--install-service", "--remove-service") for a in sys.argv[1:]):
        print("Install or remove the service from File finder's Settings.")
        return 2
    try:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(UsnService)
        servicemanager.StartServiceCtrlDispatcher()
    except pywintypes.error as e:
        if e.winerror == 1063:  # started by hand, not by Windows
            print("This is the File finder service. Windows starts it; install it from File finder's Settings.")
            return 1
        raise
    return 0
