"""Docker containers of a running Katharà lab.

Katharà labels every container with ``app=kathara``, ``lab_hash`` (derived from
the lab's path, see ``labs.lab_hash``) and ``name`` (the node). Filtering on
those labels finds the container of a node in one lab, even when another
running lab has a node with the same name.

Run as a module, it prints the container of a node for ``simulate.sh``:

    python3 -m skf.containers <lab> <node>
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from skf.labs import LabError, find_lab, lab_hash


def lab_containers(lab_dir: Path) -> dict[str, str]:
    """Running containers of a lab, by node name. Empty if Docker is not reachable."""
    command = [
        "docker", "ps",
        "--filter", "label=app=kathara",
        "--filter", f"label=lab_hash={lab_hash(lab_dir)}",
        "--format", '{{.Label "name"}} {{.Names}}',
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    containers: dict[str, str] = {}
    for line in result.stdout.splitlines():
        node, _, name = line.partition(" ")
        if node and name:
            containers[node] = name
    return containers


def container_of(lab_dir: Path, node: str) -> str | None:
    return lab_containers(lab_dir).get(node)


def is_running(lab_dir: Path) -> bool:
    return bool(lab_containers(lab_dir))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: python3 -m skf.containers <lab> <node>", file=sys.stderr)
        return 2
    try:
        container = container_of(find_lab(argv[0]), argv[1])
    except LabError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    if container is None:
        return 1
    print(container)
    return 0


if __name__ == "__main__":
    sys.exit(main())
