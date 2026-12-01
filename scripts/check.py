#!/usr/bin/env python3
"""Check the checkout without starting containers or changing existing labs."""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from pathlib import Path

from _bootstrap import ROOT
from skf.generator.parser import read_lab


def run(*command: str) -> None:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stdout}{result.stderr}"
        )


def main() -> int:
    try:
        python_files = [ROOT / "skaf", ROOT / "generate_lab.py"]
        for directory in ("src", "scripts", "configs", "attacks"):
            python_files.extend((ROOT / directory).rglob("*.py"))
        for path in python_files:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for path in [ROOT / "simulate.sh", *sorted((ROOT / "scripts").glob("*.sh"))]:
            run("bash", "-n", str(path))
        print("[OK] Python and Bash syntax")

        run(sys.executable, str(ROOT / "skaf"), "--help")
        run(sys.executable, str(ROOT / "generate_lab.py"), "--help")
        for name in (
            "generate_lab.py", "run_connection_tests.py", "show_connection_results.py",
            "show_server_metrics.py", "zombies_start.py", "zombies_stop.py",
        ):
            run(sys.executable, str(ROOT / "scripts" / name), "--help")
        for name in ("simulate.sh", "del_lab.sh", "clear_results.sh"):
            run("bash", str(ROOT / "scripts" / name), "--help")
        print("[OK] Command entry points")

        with tempfile.TemporaryDirectory(prefix="skf-check-") as temporary:
            configs = sorted((ROOT / "configs").glob("*.yml"))
            if not configs:
                raise RuntimeError("No example configurations found")
            for config in configs:
                lab, report = read_lab(config)
                if lab is None:
                    report.print()
                    raise RuntimeError(f"Invalid example: {config}")
                run(sys.executable, str(ROOT / "skaf"), "generate", str(config), "--output-dir", temporary)
                generated = Path(temporary) / lab.name
                if not (generated / "lab.conf").is_file():
                    raise RuntimeError(f"Missing generated lab: {generated}")
                print(f"[OK] Validate and generate {config.name}")

            for name in ("dos_lab", "mitigation"):
                run("bash", str(ROOT / "simulate.sh"), str(Path(temporary) / name), "full", "--dry-run")
                print(f"[OK] Simulator dry run: {name}")
    except (OSError, RuntimeError, SyntaxError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    print("[OK] Repository checks complete; no containers were started")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
