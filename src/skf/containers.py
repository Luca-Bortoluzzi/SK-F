"""Docker containers of a running Katharà lab.

Katharà labels every container with ``app=kathara``, ``lab_hash`` (derived from
the lab's path, see ``labs.lab_hash``) and ``name`` (the node). Filtering on
those labels finds the container of a node in one lab, even when another
running lab has a node with the same name.

Run as a module, it prints the container of a node for ``simulate.sh``, or
waits until the spanning tree of the lab's switches has converged:

    python3 -m skf.containers <lab> <node>
    python3 -m skf.containers wait-stp <lab>
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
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


# -- switches ----------------------------------------------------------------

STP_TIMEOUT = 120  # seconds: 802.1D converges in about 30 s (2 x forward delay), 50 s after a failure
_PORT_STATE = re.compile(r"^\d+:\s+(\S+?)(?:@\S+)?:.*\bmaster br0\b.*\bstate (\w+)")


def stp_switches(lab_dir: Path) -> list[str]:
    """Switches of a generated lab that run spanning tree (from switches.conf)."""
    path = Path(lab_dir) / "switches.conf"
    if not path.is_file():
        return []
    switches = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith("#") and fields[1] == "stp":
            switches.append(fields[0])
    return switches


def port_states(container: str) -> dict[str, str] | None:
    """Spanning-tree state of each port of a switch, or None while its bridge does not exist yet."""
    try:
        result = subprocess.run(["docker", "exec", container, "bridge", "link", "show"],
                                capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    states = {}
    for line in result.stdout.splitlines():
        match = _PORT_STATE.match(line.strip())
        if match:
            states[match.group(1)] = match.group(2)
    return states or None


def wait_for_spanning_tree(lab_dir: Path, timeout: float = STP_TIMEOUT, poll: float = 2.0, report=print) -> bool:
    """Wait until no switch port is still listening or learning, as on real switches after power-on.

    Until then frames are dropped and measurements would see an outage that is
    only the spanning tree starting. The state must hold for two polls in a row:
    right after the bridge starts, its ports are briefly all blocking.
    """
    switches = stp_switches(lab_dir)
    if not switches:
        return True
    start = time.monotonic()
    settled_once = False
    while True:
        containers = lab_containers(lab_dir)
        waiting = []
        for switch in switches:
            states = port_states(containers[switch]) if switch in containers else None
            if states is None or any(state in ("listening", "learning") for state in states.values()) \
                    or "forwarding" not in states.values():
                waiting.append(switch)
        elapsed = time.monotonic() - start
        if not waiting:
            if settled_once:
                report(f"[OK] spanning tree converged on {', '.join(switches)} ({elapsed:.0f} s)")
                return True
            settled_once = True
        else:
            settled_once = False
            report(f"[..] spanning tree starting on {', '.join(waiting)} ({elapsed:.0f} s): ports are not forwarding yet")
        if elapsed > timeout:
            report(f"[WARN] spanning tree still converging after {timeout:.0f} s on {', '.join(waiting)}")
            return False
        time.sleep(poll)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "wait-stp":
        try:
            lab_dir = find_lab(argv[1])
        except LabError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
        return 0 if wait_for_spanning_tree(lab_dir) else 1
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
