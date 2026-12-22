"""Entry point of FileFinderService.exe (0.1.6), the small program the File finder service runs.
It is built by build_exe.bat without the window parts, and Settings copies it to Program Files."""
import sys

from filefinder.usn_service import service_main

if __name__ == "__main__":
    sys.exit(service_main())
