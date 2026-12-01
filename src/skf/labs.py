"""Generated labs: where they are, their nodes, addresses and roles.

A generated lab is a folder with ``lab.conf``, one ``<node>.startup`` per node
and, when the YAML declares roles, ``roles.conf``. These functions read that
folder; they are shared by ``skaf``, ``simulate.sh`` and the measurement tools,
so every tool picks the same server, target, attacker, zombies and clients.

Roles come from ``roles.conf``. Without roles, nodes are recognised by name
(server, attacker, zombie*, pc_*), as the tools did before roles existed.

Run as a module, it prints shell assignments for ``simulate.sh``:

    python3 -m skf.labs resolve <lab> [--server N] [--target T] [--clients "a b"]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

from skf import ROOT

LABS_DIR = ROOT / "labs"
_NODE_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\[")
_ADDRESS_LINE = re.compile(r"^ip\s+address\s+add\s+([0-9.]+)/\d+\s+dev\s+eth\d+")


class LabError(Exception):
    """A lab cannot be found or lacks a node the caller needs."""


def find_lab(name_or_path: str | Path) -> Path:
    """A generated lab by path, or by name under ROOT/labs. Returns its real path."""
    candidate = Path(name_or_path)
    for path in (candidate, LABS_DIR / str(name_or_path)):
        if (path / "lab.conf").is_file():
            return path.resolve()
    raise LabError(f"generated lab not found: {name_or_path} (looked for lab.conf in it and in {LABS_DIR})")


def list_labs() -> list[Path]:
    if not LABS_DIR.is_dir():
        return []
    return sorted((path.resolve() for path in LABS_DIR.iterdir() if (path / "lab.conf").is_file()), key=lambda p: p.name)


def lab_hash(lab_dir: Path) -> str:
    """The identifier Katharà gives a lab (the ``lab_hash`` label of its containers).

    URL-safe base64 of the MD5 of the lab's real path, keeping letters and digits
    only: Katharà drops the padding and also the ``-`` and ``_`` of the encoding.
    """
    digest = hashlib.md5(str(Path(lab_dir).resolve()).encode("utf-8", errors="ignore")).digest()
    return re.sub(r"[^0-9A-Za-z]+", "", base64.urlsafe_b64encode(digest).decode())


@dataclass
class LabInfo:
    path: Path
    nodes: list[str]  # in lab.conf order
    addresses: dict[str, str]  # node -> first interface address (from its .startup)
    roles: dict[str, list[str]]  # node -> roles (from roles.conf)

    @property
    def name(self) -> str:
        return self.path.name

    def with_role(self, role: str) -> list[str]:
        return [node for node in self.nodes if role in self.roles.get(node, [])]

    # -- defaults shared by every tool ------------------------------------------------

    def server(self) -> str | None:
        """Node running the service: role server, else the node named server."""
        return next(iter(self.with_role("server")), "server" if "server" in self.nodes else None)

    def target(self) -> str | None:
        """Endpoint the clients and the load target: role proxy, else the server."""
        return next(iter(self.with_role("proxy")), None) or self.server()

    def attacker(self) -> str | None:
        return next(iter(self.with_role("attacker")), "attacker" if "attacker" in self.nodes else None)

    def zombies(self) -> list[str]:
        return self.with_role("zombie") or [node for node in self.nodes if node.startswith("zombie")]

    def clients(self) -> list[str]:
        return self.with_role("client") or [node for node in self.nodes if re.match(r"^pc[_-]", node)]

    def resolve_address(self, node_or_ip: str, in_lab: bool = False) -> str:
        """An IP address as given, or the first address of a node.

        With ``in_lab`` an IP address must also be the first address of a node of the lab.
        """
        try:
            address = str(ipaddress.ip_address(node_or_ip))
        except ValueError:
            pass
        else:
            if in_lab and address not in self.addresses.values():
                raise LabError(f"{address} is not the address of any node in {self.name}")
            return address
        if node_or_ip not in self.addresses:
            raise LabError(f"'{node_or_ip}' is neither an IP address nor a node with an address in {self.name}")
        return self.addresses[node_or_ip]


def read_lab(name_or_path: str | Path) -> LabInfo:
    path = find_lab(name_or_path)
    nodes: list[str] = []
    for line in (path / "lab.conf").read_text(encoding="utf-8", errors="ignore").splitlines():
        match = _NODE_LINE.match(line.strip())
        if match and match.group(1) not in nodes:
            nodes.append(match.group(1))

    addresses: dict[str, str] = {}
    for node in nodes:
        startup = path / f"{node}.startup"
        if not startup.is_file():
            continue
        for line in startup.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = _ADDRESS_LINE.match(line.strip())
            if match:
                addresses[node] = match.group(1)
                break

    roles: dict[str, list[str]] = {}
    roles_file = path / "roles.conf"
    if roles_file.is_file():
        for line in roles_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            fields = line.split()
            if len(fields) >= 2 and not fields[0].startswith("#"):
                roles[fields[0]] = fields[1:]
    return LabInfo(path, nodes, addresses, roles)


# ---------------------------------------------------------------------------
# Shell interface for simulate.sh
# ---------------------------------------------------------------------------


def _resolve_for_shell(args: argparse.Namespace) -> str:
    """Shell assignments with every node simulate.sh needs; explicit options win over roles."""
    lab = read_lab(args.lab)
    missing = []
    if not (args.server or lab.server()):
        missing.append("a server (role server, or a node named server)")
    if not lab.attacker():
        missing.append("an attacker (role attacker, or a node named attacker)")
    if not lab.zombies():
        missing.append("zombies (role zombie, or nodes named zombie*)")
    if missing:
        raise LabError(
            f"{lab.name} is not an experiment lab, it lacks {'; '.join(missing)}. "
            f"To just start it, use: skaf run {lab.name} (without --mode)"
        )
    server = args.server or lab.server()
    target = args.target or next(iter(lab.with_role("proxy")), None) or server
    clients = args.clients.split() if args.clients else lab.clients()
    zombies = lab.zombies()
    values = {
        "LAB_DIR": str(lab.path),
        "SERVER": server,
        "TARGET": target,
        "TARGET_IP": lab.resolve_address(target, in_lab=True),
        "ATTACKER": lab.attacker() or "attacker",
        "CLIENTS": " ".join(clients),
        "ZOMBIES": " ".join(zombies),
        "ZOMBIE_IPS": " ".join(lab.addresses.get(node, "") for node in zombies),
        "NODES": " ".join(lab.nodes),
    }
    return "\n".join(f"{key}={shlex.quote(value)}" for key, value in values.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m skf.labs", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    resolve = sub.add_parser("resolve", help="print shell assignments of the lab's nodes")
    resolve.add_argument("lab")
    resolve.add_argument("--server")
    resolve.add_argument("--target")
    resolve.add_argument("--clients")
    args = parser.parse_args(argv)
    try:
        print(_resolve_for_shell(args))
    except LabError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
