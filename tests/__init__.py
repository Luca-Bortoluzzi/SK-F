"""SK-F test suite: run with ``python3 -m unittest discover -s tests -t .`` from the repository root."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
