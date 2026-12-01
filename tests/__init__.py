"""SKaF test suite: run with ``python3 -m unittest discover -s tests -t .`` from the repository root."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

# The package lives in src/skf; tests run without an editable installation.
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
