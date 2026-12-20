"""Entry point used by PyInstaller. Running the exe with no arguments starts the supervisor."""
import sys
from filefinder.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
