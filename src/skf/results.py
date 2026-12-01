"""Saved measurements: ROOT/results/<lab>/simulation_<n>/ and ROOT/logs/<lab>/.

Layout written by simulate.sh and run_connection_tests.py:

    results/<lab>/simulation_0001/
        connection_results_<scenario>.csv
        server_metrics.csv
        server_container_metrics.csv
        plots/
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from skf import ROOT

RESULTS_DIR = ROOT / "results"
LOGS_DIR = ROOT / "logs"
_SIMULATION = re.compile(r"^simulation_(\d+)$")
_CONNECTION_CSV = re.compile(r"^connection_results_(.+)\.csv$")


@dataclass
class Simulation:
    lab: str
    number: int
    path: Path

    @property
    def connection_csvs(self) -> dict[str, Path]:
        """Connection results by scenario (baseline, dos, ...)."""
        found = {}
        for path in sorted(self.path.glob("connection_results_*.csv")):
            match = _CONNECTION_CSV.match(path.name)
            if match:
                found[match.group(1)] = path
        return found

    @property
    def server_metrics(self) -> Path | None:
        path = self.path / "server_metrics.csv"
        return path if path.is_file() and path.stat().st_size > 0 else None

    @property
    def container_metrics(self) -> Path | None:
        path = self.path / "server_container_metrics.csv"
        if not path.is_file():
            return None
        with path.open(encoding="utf-8", errors="ignore") as file:
            has_samples = sum(1 for _ in file) > 1  # more than the header
        return path if has_samples else None


def labs_with_results() -> list[str]:
    if not RESULTS_DIR.is_dir():
        return []
    return sorted(path.name for path in RESULTS_DIR.iterdir() if path.is_dir())


def simulations(lab: str) -> list[Simulation]:
    """Simulations of a lab, oldest first."""
    lab_dir = RESULTS_DIR / lab
    if not lab_dir.is_dir():
        return []
    found = []
    for path in lab_dir.iterdir():
        match = _SIMULATION.match(path.name)
        if match and path.is_dir():
            found.append(Simulation(lab, int(match.group(1)), path))
    return sorted(found, key=lambda simulation: simulation.number)


def simulation(lab: str, number: int | None = None) -> Simulation | None:
    """One simulation by number, or the latest one."""
    found = simulations(lab)
    if number is None:
        return found[-1] if found else None
    return next((item for item in found if item.number == number), None)
