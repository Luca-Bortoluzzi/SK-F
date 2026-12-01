"""SKaF runtime: shared functions behind the ``skaf`` command (labs, roles, containers, results)."""

from pathlib import Path

# Repository root: generated labs live in ROOT/labs, measurements in ROOT/results and ROOT/logs.
ROOT = Path(__file__).resolve().parents[2]
