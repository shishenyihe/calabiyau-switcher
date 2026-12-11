from __future__ import annotations

import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))))
else:
    ROOT = Path(__file__).resolve().parent
    sys.path.insert(0, str(ROOT / "src"))

from app import main

if __name__ == "__main__":
    main()
