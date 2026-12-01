#!/usr/bin/env python3
"""Syntax, structure and semantic analysis of an SKaF lab file.

The Parser receives the token tree built by the Lexer and works in two phases.

1. Syntax and structure, driven by the dictionary: each key must be allowed
   in the section where it appears, required keys must be present, lists,
   mappings and sections must have the right shape and every value must have
   the right type. Node keys may belong to some node types only (``only`` in
   the dictionary: routing for routers, ports for switches), and an interface
   is cabled to a network or to a switch.

2. Semantics: the lab is turned into a model (``Lab``, ``Node``,
   ``Interface``) and checked against the semantic rules listed in
   docs/configuration.md (section Validation).
   Everything the framework derives by itself is computed here, once:
   default gateways, the interfaces where each protocol runs, BGP session
   addresses, loopbacks and redistribution. The translator only renders the
   model.
"""

from __future__ import annotations

import difflib
import ipaddress
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from skf.generator.issues import ConfigPath, IssueReport, Position
from skf.generator.lexer import Lexer, Mapping, Node as Token, Scalar, Sequence, describe, tokenize
from skf.generator.loader import Dictionary, Key, Section, default_dictionary

IPv4Interface = ipaddress.IPv4Interface
IPv4Address = ipaddress.IPv4Address
IPv4Network = ipaddress.IPv4Network


# ---------------------------------------------------------------------------
# Lab model
# ---------------------------------------------------------------------------


@dataclass
class Interface:
    index: int
    network: str  # the IP network: a LAN, a direct link, or the network of a switch
    ip: IPv4Interface | None
    auto: bool = False  # ip: auto, assigned by the Parser from the network's subnet
    routing: list[str] = field(default_factory=list)  # protocols running on this interface
    area: int | str | None = None  # OSPF area, when OSPF runs here
    switch: str | None = None  # the switch the interface is cabled to
    domain: str = ""  # Katharà collision domain (the cable): the network itself, or a switch port's cable

    def __post_init__(self) -> None:
        if not self.domain:
            self.domain = self.network

    @property
    def name(self) -> str:
        return f"eth{self.index}"

    def runs(self, protocol: str) -> bool:
        return self.ip is not None and protocol in self.routing


@dataclass
class SwitchPort:
    index: int
    connect: str  # node at the other end of the cable
    domain: str = ""  # Katharà collision domain of the cable, set when the cables are paired

    @property
    def name(self) -> str:
        return f"eth{self.index}"


@dataclass
class Route:
    to: IPv4Network
    via: IPv4Address


@dataclass
class BgpNeighbor:
    address: IPv4Address
    remote_as: int
    peer: str
    internal: bool  # iBGP (same AS)
    update_source: IPv4Address | None = None  # iBGP over OSPF: own router ID as source
    next_hop_self: bool = False


@dataclass
class Node:
    name: str
    type: str
    image: str
    interfaces: list[Interface]
    ports: list[SwitchPort] = field(default_factory=list)  # switches only
    stp: bool = True  # switches only: spanning tree
    gateway: IPv4Address | None = None
    gateway_derived: bool = False
    routes: list[Route] = field(default_factory=list)
    files: Path | None = None
    startup: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    kathara: dict[str, Any] = field(default_factory=dict)
    frr_config: str | None = None
    ospf: dict[str, Any] | None = None  # the node's sections, as written
    rip: dict[str, Any] | None = None
    bgp: dict[str, Any] | None = None
    # Derived by the Parser
    routing: list[str] = field(default_factory=list)  # protocols with a section, in ospf, rip, bgp order
    asn: int | None = None
    ospf_router_id: IPv4Address | None = None
    bgp_router_id: IPv4Address | None = None
    ospf_areas: list[tuple[int | str, str]] = field(default_factory=list)  # (area, type)
    bgp_networks: list[IPv4Network] = field(default_factory=list)
    loopback: IPv4Address | None = None  # address added to lo and announced in OSPF
    bgp_neighbors: list[BgpNeighbor] = field(default_factory=list)
    redistribute: dict[str, list[str]] = field(default_factory=dict)

    @property
    def is_router(self) -> bool:
        return self.type == "router"

    @property
    def is_switch(self) -> bool:
        return self.type == "switch"

    @property
    def runs_frr(self) -> bool:
        return self.is_router and bool(self.routing or self.frr_config)


@dataclass
class Lab:
    name: str
    source: Path
    nodes: dict[str, Node]
    description: str | None = None
    version: str | None = None
    author: str | None = None
    email: str | None = None
    web: str | None = None
    capture: list[str] = field(default_factory=list)
    subnets: dict[str, IPv4Network] = field(default_factory=dict)  # addressing.subnets
    point_to_point: IPv4Network | None = None  # addressing.point_to_point

    def networks(self) -> dict[str, list[tuple[Node, Interface]]]:
        """IP networks in order of appearance, with the interfaces attached to each.

        A LAN or a direct link is one collision domain; the network of a switch
        (or of connected switches) spans the cables of all its ports.
        """
        result: dict[str, list[tuple[Node, Interface]]] = {}
        for node in self.nodes.values():
            for interface in node.interfaces:
                result.setdefault(interface.network, []).append((node, interface))
        return result

    def switch_networks(self) -> set[str]:
        """Networks made by switches (named after a switch)."""
        return {interface.network for node in self.nodes.values() for interface in node.interfaces if interface.switch}


def area_number(area: int | str) -> int:
    """OSPF area as a 32-bit number: 10 and 0.0.0.10 are the same area."""
    return area if isinstance(area, int) else int(IPv4Address(area))


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


_NODE_TYPE_PLURALS = {"host": "hosts", "router": "routers", "switch": "switches"}


def _node_types_phrase(types: tuple[str, ...]) -> str:
    """("host", "router") -> "hosts and routers"."""
    return " and ".join(_NODE_TYPE_PLURALS.get(item, f"{item}s") for item in types)


class Parser:
    def __init__(self, dictionary: Dictionary, report: IssueReport, source: Path) -> None:
        self.dictionary = dictionary
        self.report = report
        self.source = source
        self.value_positions: dict[ConfigPath, Position] = {}
        self.key_positions: dict[ConfigPath, Position] = {}
        self._subnets: dict[str, IPv4Network] = {}  # network name -> subnet, filled by _check_addresses
        self._switch_network: dict[str, str] = {}  # switch -> name of its network, filled by _merge_switch_networks

    def parse(self, root: Token) -> Lab | None:
        values = self._section(self.dictionary.root, root, ())
        if not self.report.valid or values is None:
            return None
        self._merge_switch_networks(values)
        if not self.report.valid:
            return None
        lab = self._build(values)
        self._cable_switches(lab)
        if not self.report.valid:
            return None
        self._analyse(lab, values)
        return lab

    # -- positions ------------------------------------------------------------

    def _at(self, path: ConfigPath) -> Position | None:
        while path not in self.value_positions and path:
            path = path[:-1]
        return self.value_positions.get(path)

    def _at_key(self, path: ConfigPath) -> Position | None:
        return self.key_positions.get(path) or self._at(path)

    def _error(self, message: str, path: ConfigPath, at_key: bool = False) -> None:
        self.report.error(message, self._at_key(path) if at_key else self._at(path), path)

    def _warning(self, message: str, path: ConfigPath, at_key: bool = False) -> None:
        self.report.warning(message, self._at_key(path) if at_key else self._at(path), path)

    # =========================================================================
    # Phase 1: syntax and structure
    # =========================================================================

    def _shape_name(self, token: Token) -> str:
        if isinstance(token, Mapping):
            return "a mapping"
        if isinstance(token, Sequence):
            return "a list"
        return describe(token.value)

    def _section(self, section: Section, token: Token, path: ConfigPath) -> dict[str, Any] | None:
        self.value_positions[path] = token.position
        if not isinstance(token, Mapping):
            self._error(f"expected {section.description} (a mapping), got {self._shape_name(token)}", path)
            return None

        # Node keys may belong to some node types only ("only" in the dictionary).
        node_type = self._declared_node_type(token) if section.name == "node" else None

        def applies(key: Key) -> bool:
            return not key.only or (node_type is not None and key.allowed_for(node_type))

        values: dict[str, Any] = {}
        for word, entry in token.entries.items():
            child = path + (word,)
            self.key_positions[child] = entry.key_position
            key = section.keys.get(word)
            if key is None:
                owners = [other.description for other in self.dictionary.sections_with_key(word)]
                self._error(
                    f"'{word}' is not allowed in {section.description}; it belongs to {' or '.join(owners)}",
                    child,
                    at_key=True,
                )
                continue
            if node_type is not None and not key.allowed_for(node_type):
                self._error(f"'{word}' is only for {_node_types_phrase(key.only)} ('{path[-1]}' is a {node_type})", child, at_key=True)
                continue
            value = self._value(key, entry.value, child)
            if value is not None:
                values[word] = value

        for name, key in section.keys.items():
            if name in token.entries:
                continue
            if key.required and applies(key):
                if not self._misspelled(token, name):  # already reported by the Lexer as an unknown key
                    self._error(f"missing required key '{name}' in {section.description}", path)
            elif key.default is not None and applies(key):
                values[name] = key.default

        if section.name == "interface":
            self._check_interface_link(token, path)
        return values

    @staticmethod
    def _misspelled(token: Mapping, name: str) -> bool:
        return any(
            isinstance(rejected, str) and difflib.get_close_matches(rejected, [name], cutoff=0.6)
            for rejected in token.rejected
        )

    def _declared_node_type(self, token: Mapping) -> str | None:
        """The type a node declares (the default when it declares none); None if it is not a known type."""
        entry = token.entries.get("type")
        if entry is None:
            return self.dictionary.sections["node"].keys["type"].default
        value = entry.value.value if isinstance(entry.value, Scalar) else None
        known = self.dictionary.types["node_type"].enum or ()
        return value if value in known else None  # an unknown type is reported on its own

    def _check_interface_link(self, token: Mapping, path: ConfigPath) -> None:
        """An interface is cabled to exactly one thing: a network or a switch."""
        has_network, has_switch = "network" in token.entries, "switch" in token.entries
        if has_network and has_switch:
            self._error("an interface connects to a network or to a switch, not both", path + ("switch",), at_key=True)
        elif not has_network and not has_switch:
            if not (self._misspelled(token, "network") or self._misspelled(token, "switch")):
                self._error("an interface needs 'network' (a LAN or a direct link) or 'switch'", path)

    def _value(self, key: Key, token: Token, path: ConfigPath) -> Any:
        self.value_positions[path] = token.position

        if key.shape == "section":
            return self._section(self.dictionary.sections[key.target], token, path)

        if key.shape == "map":
            if not isinstance(token, Mapping):
                self._error(f"expected a mapping of names, got {self._shape_name(token)}", path)
                return None
            if len(token.entries) < key.min_items and not token.rejected:
                self._error(f"'{key.name}' needs at least {key.min_items} element(s)", path)
            result = {}
            for name, entry in token.entries.items():
                self.key_positions[path + (name,)] = entry.key_position
                if self.dictionary.is_section(key.target):
                    result[name] = self._section(self.dictionary.sections[key.target], entry.value, path + (name,))
                else:
                    result[name] = self._scalar(key.target, entry.value, path + (name,))
            return result

        if key.shape == "list":
            if not isinstance(token, Sequence):
                self._error(f"expected a list, got {self._shape_name(token)}", path)
                return None
            if len(token.items) < key.min_items:
                self._error(f"'{key.name}' needs at least {key.min_items} element(s)", path)
            items = []
            for index, item in enumerate(token.items):
                item_path = path + (index,)
                if self.dictionary.is_section(key.target):
                    items.append(self._section(self.dictionary.sections[key.target], item, item_path))
                else:
                    items.append(self._scalar(key.target, item, item_path))
            return items

        return self._scalar(key.target, token, path)

    def _scalar(self, type_name: str, token: Token, path: ConfigPath) -> Any:
        self.value_positions[path] = token.position
        value_type = self.dictionary.types[type_name]
        if not isinstance(token, Scalar):
            self._error(f"expected {value_type.description}, got {self._shape_name(token)}", path)
            return None
        if token.malformed:
            return None  # already reported by the Lexer
        if type_name not in token.types:
            self._error(f"expected {value_type.description}, got {describe(token.value)}", path)
            return None
        return token.value

    # =========================================================================
    # Phase 2: model
    # =========================================================================

    def _build(self, values: dict[str, Any]) -> Lab:
        lab_values = values["lab"]
        images = self.dictionary.settings["images"]
        nodes: dict[str, Node] = {}

        for name, raw in values["nodes"].items():
            node_type = raw["type"]
            interfaces = [
                Interface(
                    index=index,
                    # A switch makes one network, named after it (or after the first
                    # switch of a group of connected switches).
                    network=item["network"] if "network" in item else self._switch_network.get(item["switch"], item["switch"]),
                    ip=IPv4Interface(item["ip"]) if item.get("ip") not in (None, "auto") else None,
                    auto=item.get("ip") == "auto",
                    switch=item.get("switch"),
                )
                for index, item in enumerate(raw.get("interfaces", []))
            ]
            nodes[name] = Node(
                name=name,
                type=node_type,
                image=raw.get("image", images[node_type]),
                interfaces=interfaces,
                ports=[SwitchPort(index, item["connect"]) for index, item in enumerate(raw.get("ports", []))],
                stp=bool(raw.get("stp", True)),
                gateway=IPv4Address(raw["gateway"]) if "gateway" in raw else None,
                routes=[Route(IPv4Network(item["to"]), IPv4Address(item["via"])) for item in raw.get("routes", [])],
                files=(self.source.parent / raw["files"]) if "files" in raw else None,
                startup=[str(command) for command in raw.get("startup", [])],
                roles=list(raw.get("roles", [])),
                kathara=dict(raw.get("kathara", {})),
                frr_config=raw.get("frr_config") if node_type == "router" else None,
            )
            node = nodes[name]
            if node.is_router:
                node.ospf, node.rip, node.bgp = raw.get("ospf"), raw.get("rip"), raw.get("bgp")
                node.routing = [protocol for protocol in ("ospf", "rip", "bgp") if protocol in raw]
                if node.ospf:
                    node.ospf_router_id = IPv4Address(node.ospf["router_id"])
                if node.bgp:
                    node.asn = node.bgp["asn"]
                    node.bgp_router_id = IPv4Address(node.bgp["router_id"])

        return Lab(
            name=lab_values["name"],
            source=self.source,
            nodes=nodes,
            description=lab_values.get("description"),
            version=lab_values.get("version"),
            author=lab_values.get("author"),
            email=lab_values.get("email"),
            web=lab_values.get("web"),
            capture=list(values.get("capture", {}).get("networks", [])),
            subnets={name: IPv4Network(subnet) for name, subnet in values.get("addressing", {}).get("subnets", {}).items()},
            point_to_point=(
                IPv4Network(values["addressing"]["point_to_point"])
                if "point_to_point" in values.get("addressing", {})
                else None
            ),
        )

    # =========================================================================
    # Switches: one network per group of connected switches, one cable per port
    # =========================================================================

    def _merge_switch_networks(self, values: dict[str, Any]) -> None:
        """Name the network of each group of connected switches and rewrite references to it.

        A switch makes one network, named after it. Switches cabled to each other
        make a single network, named after the first of them in the file; any of
        their names refers to it, in addressing.subnets and in the routing sections.
        """
        nodes = values["nodes"]
        switches = [name for name, raw in nodes.items() if raw.get("type") == "switch"]
        if not switches:
            return
        order = {name: index for index, name in enumerate(switches)}
        parent = {name: name for name in switches}

        def root(name: str) -> str:
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for name in switches:
            for port in nodes[name].get("ports", []):
                other = port.get("connect")
                if other in parent and other != name:
                    first, second = sorted((root(name), root(other)), key=order.__getitem__)
                    parent[second] = first
        self._switch_network = {name: root(name) for name in switches}
        network_of = self._switch_network

        # A LAN may not take a switch's name: that name is the switch's network.
        for name, raw in nodes.items():
            for index, interface in enumerate(raw.get("interfaces", [])):
                network = interface.get("network")
                if network in network_of:
                    self._error(
                        f"'{network}' is a switch: cable the interface to it with 'switch: {network}'",
                        ("nodes", name, "interfaces", index, "network"),
                    )

        subnets = values.get("addressing", {}).get("subnets")
        if subnets:
            merged: dict[str, Any] = {}
            declared_by: dict[str, str] = {}
            for name, subnet in subnets.items():
                network = network_of.get(name, name)
                if network in merged:
                    self._error(
                        f"'{name}' and '{declared_by[network]}' are connected switches, one network: declare its subnet once",
                        ("addressing", "subnets", name),
                        at_key=True,
                    )
                    continue
                merged[network] = subnet
                declared_by[network] = name
            values["addressing"]["subnets"] = merged

        for index, name in enumerate(values.get("capture", {}).get("networks", [])):
            if name in network_of:
                self._error(
                    f"capturing the network of switch '{name}' is not supported yet: capture a LAN or a direct link",
                    ("capture", "networks", index),
                )

        def rewrite(names: list[Any]) -> None:
            for position, name in enumerate(names):
                if name in network_of:
                    names[position] = network_of[name]

        for raw in nodes.values():
            for area in (raw.get("ospf") or {}).get("areas", []):
                rewrite(area.get("networks", []))
            rewrite((raw.get("rip") or {}).get("networks", []))
            rewrite((raw.get("bgp") or {}).get("networks", []))

    def _cable_switches(self, lab: Lab) -> None:
        """Pair every switch port with the interface (or the other switch's port) at the other end.

        When a node has several cables to the same switch, the first port that
        connects it pairs with its first interface on that switch, and so on. Each
        cable becomes a collision domain named <switch>_eth<port>.
        """
        switches = [node for node in lab.nodes.values() if node.is_switch]
        names = list(lab.nodes)

        for switch in switches:
            for port in switch.ports:
                path = ("nodes", switch.name, "ports", port.index, "connect")
                if port.connect == switch.name:
                    self._error(f"port {port.name} of '{switch.name}' is cabled to the switch itself", path)
                elif port.connect not in lab.nodes:
                    close = difflib.get_close_matches(port.connect, names, n=1, cutoff=0.6)
                    self._error(f"node '{port.connect}' does not exist" + (f": did you mean '{close[0]}'?" if close else ""), path)

        for node in lab.nodes.values():
            for interface in node.interfaces:
                if interface.switch is None:
                    continue
                path = ("nodes", node.name, "interfaces", interface.index, "switch")
                target = lab.nodes.get(interface.switch)
                if target is None:
                    close = difflib.get_close_matches(interface.switch, [s.name for s in switches], n=1, cutoff=0.6)
                    self._error(f"switch '{interface.switch}' does not exist" + (f": did you mean '{close[0]}'?" if close else ""), path)
                elif not target.is_switch:
                    self._error(
                        f"'{interface.switch}' is a {target.type}, not a switch: cable the two with 'network:' (a direct link or a LAN)",
                        path,
                    )
        if not self.report.valid or not switches:
            return

        order = {node.name: index for index, node in enumerate(lab.nodes.values())}
        for switch in switches:
            by_peer: dict[str, list[SwitchPort]] = {}
            for port in switch.ports:
                by_peer.setdefault(port.connect, []).append(port)
            for peer_name, ports in by_peer.items():
                peer = lab.nodes[peer_name]
                path = ("nodes", switch.name, "ports", ports[0].index, "connect")
                if peer.is_switch:
                    if order[peer_name] < order[switch.name]:
                        continue  # paired from the peer's side
                    back = [port for port in peer.ports if port.connect == switch.name]
                    if len(back) != len(ports):
                        self._error(
                            f"'{switch.name}' has {len(ports)} port(s) cabled to '{peer_name}', "
                            f"but '{peer_name}' has {len(back)} cabled to '{switch.name}'",
                            path,
                        )
                        continue
                    for own, other in zip(ports, back):
                        own.domain = other.domain = f"{switch.name}_{own.name}"
                else:
                    interfaces = [interface for interface in peer.interfaces if interface.switch == switch.name]
                    if len(interfaces) != len(ports):
                        self._error(
                            f"'{switch.name}' has {len(ports)} port(s) cabled to '{peer_name}', "
                            f"but '{peer_name}' has {len(interfaces)} interface(s) on '{switch.name}'",
                            path,
                        )
                        continue
                    for port, interface in zip(ports, interfaces):
                        port.domain = interface.domain = f"{switch.name}_{port.name}"

        # An interface on a switch that has no port for its node.
        for node in lab.nodes.values():
            for interface in node.interfaces:
                if interface.switch and not any(port.connect == node.name for port in lab.nodes[interface.switch].ports):
                    self._error(
                        f"'{node.name}' is cabled to '{interface.switch}', but no port of '{interface.switch}' connects it: "
                        f"add {{connect: {node.name}}} to its ports",
                        ("nodes", node.name, "interfaces", interface.index, "switch"),
                    )
                    break

        # The cables' collision domains must not take the name of a network of the file.
        networks = {interface.network: (node.name, interface.index)
                    for node in lab.nodes.values() for interface in node.interfaces if interface.switch is None}
        for switch in switches:
            for port in switch.ports:
                if port.domain in networks:
                    owner, index = networks[port.domain]
                    self._error(
                        f"network '{port.domain}' has the name SKaF gives the cable on port {port.name} of '{switch.name}': rename the network",
                        ("nodes", owner, "interfaces", index, "network"),
                    )

        self._check_switch_loops(lab, switches)

    def _check_switch_loops(self, lab: Lab, switches: list[Node]) -> None:
        """Switches cabled in a loop need spanning tree on every one of them, or frames circle forever."""
        groups: dict[str, list[Node]] = {}
        for switch in switches:
            groups.setdefault(self._switch_network[switch.name], []).append(switch)
        for members in groups.values():
            names = {switch.name for switch in members}
            cables = sum(1 for switch in members for port in switch.ports if port.connect in names) // 2
            if cables < len(members):
                continue  # a tree: no loop
            without = [switch.name for switch in members if not switch.stp]
            if without:
                self._warning(
                    f"switches {', '.join(sorted(names))} are cabled in a loop and {', '.join(without)} "
                    "run(s) without spanning tree: broadcast frames will circle forever (broadcast storm)",
                    ("nodes", without[0], "stp"),
                    at_key=True,
                )

    # =========================================================================
    # Phase 2: semantic rules and derivations
    # =========================================================================

    def _analyse(self, lab: Lab, values: dict[str, Any]) -> None:
        self._assign_addresses(lab)  # ip: auto, before anything that reads addresses
        self._check_hosts_addressed(lab)  # hosts with no address at all
        self._resolve_protocols(lab)  # networks of ospf/rip, area 0 type, frr_config
        self._check_addresses(lab)  # duplicates, network/broadcast, subnets, overlaps
        self._check_capture(lab)
        self._resolve_gateways(lab)  # explicit, derived or missing gateways
        self._check_routes(lab)  # static route next hops
        self._check_routers(lab)  # single-interface routers, routers with no routing
        self._check_files(lab)  # files folders
        self._check_ospf(lab)  # areas per network, area types, area 0, router IDs
        self._resolve_bgp(lab)  # neighbors, sessions, networks, loopbacks, full mesh
        self._resolve_redistribution(lab)  # OSPF/RIP mutual redistribution
        self._check_unrouted_lans(lab)  # LANs with hosts that no routing section announces

    # -- networks of the ospf and rip sections ---------------------------------

    def _interfaces_on(self, node: Node, network: str, path: ConfigPath) -> list[Interface]:
        """The node's addressed interfaces on ``network``; reports why there are none."""
        attached = [interface for interface in node.interfaces if interface.network == network]
        if not attached:
            own = list(dict.fromkeys(interface.network for interface in node.interfaces))
            close = difflib.get_close_matches(network, own, n=1, cutoff=0.6)
            hint = f": did you mean '{close[0]}'?" if close else f" (its networks: {', '.join(own)})"
            self._error(f"'{node.name}' has no interface on network '{network}'{hint}", path)
            return []
        addressed = [interface for interface in attached if interface.ip is not None]
        if not addressed:
            self._error(f"the interface of '{node.name}' on network '{network}' has no ip", path)
        return addressed

    def _check_repeated(self, names: list[str], path: ConfigPath, what: str) -> None:
        for index, name in enumerate(names):
            if name in names[:index]:
                self._error(f"{what} '{name}' is listed twice", path + (index,))

    def _resolve_protocols(self, lab: Lab) -> None:
        """Mark the interfaces where OSPF and RIP run, with their OSPF area."""
        for node in lab.nodes.values():
            if not node.is_router:
                continue
            base = ("nodes", node.name)
            if node.frr_config is not None and node.routing:
                self._error(
                    f"frr_config together with {', '.join(node.routing)}: write the routing in frr_config",
                    base + ("frr_config",),
                    at_key=True,
                )
                continue

            if node.ospf:
                area_of: dict[str, int | str] = {}
                seen_areas: dict[int, int] = {}
                for index, area in enumerate(node.ospf["areas"]):
                    path = base + ("ospf", "areas", index)
                    number = area_number(area["id"])
                    if number in seen_areas:
                        self._error(f"area {area['id']} is listed twice", path + ("id",))
                        continue
                    seen_areas[number] = index
                    if number == 0 and area["type"] != "normal":
                        self._error(f"area 0 is the backbone and cannot be {area['type']}", path + ("type",))
                    node.ospf_areas.append((area["id"], area["type"]))
                    for position, network in enumerate(area["networks"]):
                        network_path = path + ("networks", position)
                        if network in area["networks"][:position]:
                            self._error(f"network '{network}' is listed twice", network_path)
                            continue
                        if network in area_of:
                            self._error(f"network '{network}' is already in area {area_of[network]}", network_path)
                            continue
                        area_of[network] = area["id"]
                        for interface in self._interfaces_on(node, network, network_path):
                            interface.routing.append("ospf")
                            interface.area = area["id"]

            if node.rip:
                networks = node.rip["networks"]
                self._check_repeated(networks, base + ("rip", "networks"), "network")
                for position, network in enumerate(dict.fromkeys(networks)):
                    for interface in self._interfaces_on(node, network, base + ("rip", "networks", networks.index(network))):
                        interface.routing.append("rip")

    # -- ip: auto ----------------------------------------------------------------

    def _assign_addresses(self, lab: Lab) -> None:
        """Give an address to every interface with ``ip: auto``.

        The subnet of a network is, in order: the one declared under
        addressing.subnets, the one of its interfaces with an explicit ip, or,
        for a network of exactly two interfaces, the next free /30 of
        addressing.point_to_point. Within the subnet, routers take the first
        free addresses in file order; hosts start from the tenth address of the
        subnet (.10 in a /24) when there is room, otherwise right after the routers.
        """
        networks = lab.networks()
        for name in lab.subnets:
            if name not in networks:
                close = difflib.get_close_matches(name, list(networks), n=1, cutoff=0.6)
                self._error(
                    f"network '{name}' does not exist" + (f": did you mean '{close[0]}'?" if close else ""),
                    ("addressing", "subnets", name),
                    at_key=True,
                )

        used: list[IPv4Network] = list(lab.subnets.values()) + [
            interface.ip.network for node in lab.nodes.values() for interface in node.interfaces if interface.ip
        ]
        pool = list(lab.point_to_point.subnets(new_prefix=30)) if lab.point_to_point and lab.point_to_point.prefixlen <= 30 else []

        for name, attachments in networks.items():
            auto = [(node, interface) for node, interface in attachments if interface.auto]
            if not auto:
                continue
            explicit = [interface.ip for _, interface in attachments if interface.ip is not None]
            subnet = lab.subnets.get(name) or (explicit[0].network if explicit else None)
            if subnet is None and len(attachments) == 2 and pool:
                subnet = next((candidate for candidate in pool if not any(candidate.overlaps(other) for other in used)), None)
                if subnet is None:
                    self._error(f"addressing.point_to_point {lab.point_to_point} has no free /30 left for network '{name}'", ("addressing", "point_to_point"))
                    continue
                used.append(subnet)
            if subnet is None:
                node, interface = auto[0]
                hint = " or addressing.point_to_point (two interfaces only)" if len(attachments) == 2 else ""
                self._error(
                    f"network '{name}' has no subnet for ip auto: declare it under addressing.subnets{hint}",
                    ("nodes", node.name, "interfaces", interface.index, "ip"),
                )
                continue

            taken = {ip.ip for ip in explicit}
            free = [address for address in subnet.hosts() if address not in taken] if subnet.prefixlen < 31 else [a for a in subnet if a not in taken]
            routers = [(node, interface) for node, interface in auto if node.is_router]
            hosts = [(node, interface) for node, interface in auto if not node.is_router]
            if len(routers) + len(hosts) > len(free):
                node, interface = auto[0]
                self._error(
                    f"network '{name}' ({subnet}) has {len(free)} free addresses for {len(auto)} interfaces with ip auto",
                    ("nodes", node.name, "interfaces", interface.index, "ip"),
                )
                continue
            router_addresses, rest = free[: len(routers)], free[len(routers):]
            # Hosts from the tenth address of the subnet (.10 in a /24) when there is room.
            tenth = int(subnet.network_address) + 10
            host_addresses = [address for address in rest if int(address) >= tenth][: len(hosts)]
            if len(host_addresses) < len(hosts):
                host_addresses = rest[: len(hosts)]
            for (_, interface), address in zip(routers + hosts, router_addresses + host_addresses):
                interface.ip = IPv4Interface(f"{address}/{subnet.prefixlen}")

    def _check_hosts_addressed(self, lab: Lab) -> None:
        """A host whose interfaces all lack an address is cabled but cannot talk over IP."""
        for node in lab.nodes.values():
            if node.type == "host" and node.interfaces and all(interface.ip is None for interface in node.interfaces):
                self._warning(
                    "host with no IP address on any interface: it cannot communicate over IP "
                    "(write 'ip' on an interface, or 'ip: auto' with a subnet)",
                    ("nodes", node.name),
                    at_key=True,
                )

    # -- addresses and subnets -------------------------------------------------

    def _check_addresses(self, lab: Lab) -> None:
        owners: dict[IPv4Address, list[str]] = defaultdict(list)
        for node in lab.nodes.values():
            for interface in node.interfaces:
                if interface.ip is None:
                    continue
                path = ("nodes", node.name, "interfaces", interface.index, "ip")
                owners[interface.ip.ip].append(f"{node.name}:{interface.name}")
                if len(owners[interface.ip.ip]) > 1:
                    self._error(f"{interface.ip.ip} is already used by {owners[interface.ip.ip][0]}", path)
                network = interface.ip.network
                if network.prefixlen < 31 and interface.ip.ip in (network.network_address, network.broadcast_address):
                    kind = "network" if interface.ip.ip == network.network_address else "broadcast"
                    self._error(f"{interface.ip} is the {kind} address of {network}", path)

        subnets: dict[str, IPv4Network] = {}
        for network_name, attachments in lab.networks().items():
            node, interface = attachments[0]
            if len(attachments) == 1:
                self._warning(
                    f"network '{network_name}' has only one node attached",
                    ("nodes", node.name, "interfaces", interface.index, "network"),
                )
            seen: dict[IPv4Network, str] = {}
            for node, interface in attachments:
                if interface.ip is None:
                    continue
                subnet = interface.ip.network
                if seen and subnet not in seen:
                    first_subnet, first_owner = next(iter(seen.items()))
                    self._error(
                        f"network '{network_name}' uses {first_subnet} on {first_owner}, but {subnet} here",
                        ("nodes", node.name, "interfaces", interface.index, "ip"),
                    )
                seen.setdefault(subnet, f"{node.name}:{interface.name}")
            if seen:
                subnets[network_name] = next(iter(seen))

        for (left, left_net), (right, right_net) in combinations(subnets.items(), 2):
            if left_net.overlaps(right_net):
                node, interface = lab.networks()[right][0]
                self.report.error(
                    f"networks '{left}' ({left_net}) and '{right}' ({right_net}) overlap",
                    self._at(("nodes", node.name, "interfaces", interface.index, "ip")),
                )
        self._subnets = subnets

    # -- capture ----------------------------------------------------------------

    def _check_capture(self, lab: Lab) -> None:
        networks = lab.networks()
        for index, network in enumerate(lab.capture):
            if network not in networks:
                self._error(f"network '{network}' does not exist", ("capture", "networks", index))
        capture_node = self.dictionary.settings["capture"]["node"]
        if lab.capture and capture_node in lab.nodes:
            self._error(
                f"a node is named '{capture_node}', the name of the capture node: rename it",
                ("nodes", capture_node),
                at_key=True,
            )

    # -- gateways --------------------------------------------------------------

    @staticmethod
    def _local_subnets(node: Node) -> list[IPv4Network]:
        return [interface.ip.network for interface in node.interfaces if interface.ip is not None]

    def _check_gateway(self, node: Node, networks: dict[str, list[tuple[Node, Interface]]], path: ConfigPath) -> None:
        """An explicit gateway must be another node's address on one of the node's networks."""
        gateway = node.gateway
        local = [interface for interface in node.interfaces if interface.ip is not None and gateway in interface.ip.network]
        if not local:
            self._error(f"gateway {gateway} is outside every local subnet", path)
            return
        if any(gateway == interface.ip.ip for interface in node.interfaces if interface.ip is not None):
            self._error(f"gateway {gateway} is an address of '{node.name}' itself", path)
            return
        subnet = local[0].ip.network
        if subnet.prefixlen < 31 and gateway in (subnet.network_address, subnet.broadcast_address):
            kind = "network" if gateway == subnet.network_address else "broadcast"
            self._error(f"gateway {gateway} is the {kind} address of {subnet}", path)
            return
        owners = {
            other_interface.ip.ip
            for interface in local
            for other, other_interface in networks[interface.network]
            if other is not node and other_interface.ip is not None
        }
        if gateway not in owners:
            self._error(f"gateway {gateway} is not an address of any node on network '{local[0].network}'", path)

    def _resolve_gateways(self, lab: Lab) -> None:
        networks = lab.networks()
        for node in lab.nodes.values():
            path = ("nodes", node.name)
            if node.gateway is not None:
                self._check_gateway(node, networks, path + ("gateway",))
                continue
            if node.is_router or not self._local_subnets(node):
                continue

            candidates: list[tuple[str, IPv4Address]] = []
            for interface in node.interfaces:
                if interface.ip is None:
                    continue
                for other, other_interface in networks[interface.network]:
                    if other.is_router and other_interface.ip is not None:
                        candidates.append((other.name, other_interface.ip.ip))
            if len(candidates) == 1:
                node.gateway = candidates[0][1]
                node.gateway_derived = True
            elif not candidates:
                if not node.routes:
                    self._warning(
                        "host without gateway: no router on its LANs and no 'gateway' or 'routes', "
                        "so it reaches only the networks it is attached to",
                        path,
                        at_key=True,
                    )
            else:
                routers = ", ".join(f"{router} ({address})" for router, address in candidates)
                self._error(f"more than one router on the host's LANs ({routers}): set 'gateway'", path, at_key=True)

    # -- static routes ---------------------------------------------------------

    def _check_routes(self, lab: Lab) -> None:
        for node in lab.nodes.values():
            for index, route in enumerate(node.routes):
                if not any(route.via in subnet for subnet in self._local_subnets(node)):
                    self._error(f"next hop {route.via} is outside every local subnet", ("nodes", node.name, "routes", index, "via"))

    # -- routers ---------------------------------------------------------------

    def _check_routers(self, lab: Lab) -> None:
        networks = lab.networks()
        for node in lab.nodes.values():
            if not node.is_router:
                continue
            path = ("nodes", node.name)
            if len(node.interfaces) < 2:
                self._warning("router with a single interface: it cannot forward between networks", path, at_key=True)
            if node.routing or node.frr_config is not None or node.routes or node.gateway is not None:
                continue
            neighbors = sorted({
                other.name
                for interface in node.interfaces
                if interface.ip is not None
                for other, other_interface in networks[interface.network]
                if other is not node and other.is_router and other_interface.ip is not None
            })
            if neighbors:
                self._warning(
                    f"router with no routing protocol, static route or gateway, connected to {', '.join(neighbors)}: "
                    "the networks behind them are unreachable from it",
                    path,
                    at_key=True,
                )

    # -- files folders ---------------------------------------------------------

    def _check_files(self, lab: Lab) -> None:
        for node in lab.nodes.values():
            if node.files is not None and not node.files.is_dir():
                written = node.files.relative_to(lab.source.parent)
                self._error(f"folder '{written}' does not exist next to {lab.source.name}", ("nodes", node.name, "files"))

    # -- OSPF areas and router IDs --------------------------------------------

    def _check_router_ids(self, lab: Lab, protocol: str) -> None:
        owners: dict[IPv4Address, str] = {}
        for node in lab.nodes.values():
            router_id = node.ospf_router_id if protocol == "ospf" else node.bgp_router_id
            if router_id is None or node.frr_config is not None:
                continue
            if router_id in owners:
                self._error(
                    f"{protocol.upper()} router ID {router_id} is already used by '{owners[router_id]}'",
                    ("nodes", node.name, protocol, "router_id"),
                )
            owners.setdefault(router_id, node.name)

    def _check_ospf(self, lab: Lab) -> None:
        # The routers on a network must put it in the same area.
        for network_name, attachments in lab.networks().items():
            areas: dict[int, tuple[int | str, str]] = {}
            for node, interface in attachments:
                if not interface.runs("ospf"):
                    continue
                number = area_number(interface.area)
                if areas and number not in areas:
                    first_area, first_owner = next(iter(areas.values()))
                    self._error(
                        f"network '{network_name}' is in area {interface.area} on '{node.name}' "
                        f"but in area {first_area} on '{first_owner}'",
                        self._area_network_path(node, network_name),
                    )
                areas.setdefault(number, (interface.area, node.name))

        # An OSPF domain is a set of routers linked by networks where OSPF runs on both
        # ends. Area IDs and types are checked inside each domain: separate domains may
        # reuse the same area ID.
        domain_of = self._routing_domains(lab)["ospf"]
        types: dict[tuple[str, int], tuple[str, str]] = {}
        areas_by_router: dict[str, set[int]] = {}
        first_use: dict[str, dict[int, ConfigPath]] = {}
        for node in lab.nodes.values():
            if not node.ospf or node.frr_config is not None:
                continue
            domain = domain_of[node.name]
            for index, (area, area_type) in enumerate(node.ospf_areas):
                number = area_number(area)
                path = ("nodes", node.name, "ospf", "areas", index)
                areas_by_router.setdefault(node.name, set()).add(number)
                first_use.setdefault(domain, {}).setdefault(number, path + ("id",))
                # Every router of an area declares the same type.
                if (domain, number) in types and types[(domain, number)][0] != area_type:
                    other_type, other = types[(domain, number)]
                    self._error(f"area {area} is {area_type} here but {other_type} on '{other}'", path + ("type",))
                types.setdefault((domain, number), (area_type, node.name))

        # A domain with several areas needs every area other than 0 attached to area 0.
        # A domain made of a single area, whatever its ID, needs no backbone.
        for domain, areas in first_use.items():
            if len(areas) < 2:
                continue
            routers = [areas_by_router[name] for name, owner in domain_of.items() if owner == domain and name in areas_by_router]
            for number, path in areas.items():
                if number != 0 and not any({0, number} <= router_areas for router_areas in routers):
                    self._error(f"no router connects area {self._area_label(number)} to area 0", path)

        # Router IDs are unique.
        self._check_router_ids(lab, "ospf")

    @staticmethod
    def _area_label(number: int) -> str:
        return str(number) if number < 256 else str(IPv4Address(number))

    @staticmethod
    def _area_network_path(node: Node, network: str) -> ConfigPath:
        for index, area in enumerate(node.ospf["areas"]):
            if network in area["networks"]:
                return ("nodes", node.name, "ospf", "areas", index, "networks", area["networks"].index(network))
        return ("nodes", node.name)

    # -- BGP -------------------------------------------------------------------

    def _resolve_bgp(self, lab: Lab) -> None:
        speakers = {node.name: node for node in lab.nodes.values() if node.bgp and node.frr_config is None}
        if not speakers:
            return
        self._check_router_ids(lab, "bgp")
        reported: set[frozenset[str]] = set()  # router pairs already reported as sharing no network

        for node in speakers.values():
            base = ("nodes", node.name, "bgp")
            if not node.bgp.get("neighbors") and not node.bgp.get("peers"):
                self._error("the bgp section needs 'neighbors' or 'peers'", base)
            names = node.bgp.get("neighbors", [])
            self._check_repeated(names, base + ("neighbors",), "neighbor")
            for index, peer_name in enumerate(names):
                if peer_name in names[:index]:
                    continue
                path = base + ("neighbors", index)
                peer = self._bgp_peer(lab, node, peer_name, path)
                if peer is None:
                    continue
                shared = [
                    (own, other)
                    for own in node.interfaces
                    for other in peer.interfaces
                    if own.network == other.network and own.ip is not None and other.ip is not None
                ]
                pair = frozenset((node.name, peer.name))
                if peer.asn != node.asn:
                    if not shared:  # eBGP needs a shared network
                        if pair in reported:
                            continue
                        reported.add(pair)
                        self._error(
                            f"'{node.name}' (AS {node.asn}) and '{peer_name}' (AS {peer.asn}) share no network: "
                            "eBGP multihop is outside the dictionary, use frr_config",
                            path,
                        )
                        continue
                    node.bgp_neighbors.append(BgpNeighbor(shared[0][1].ip.ip, peer.asn, peer.name, internal=False))
                elif node.ospf and peer.ospf:
                    # iBGP across the AS: sessions between router IDs, reachable through OSPF.
                    node.bgp_neighbors.append(
                        BgpNeighbor(peer.bgp_router_id, peer.asn, peer.name, internal=True, update_source=node.bgp_router_id)
                    )
                elif shared:
                    node.bgp_neighbors.append(BgpNeighbor(shared[0][1].ip.ip, peer.asn, peer.name, internal=True))
                elif pair not in reported:  # iBGP without OSPF needs a shared network
                    reported.add(pair)
                    self._error(
                        f"'{node.name}' and '{peer_name}' are both in AS {node.asn} but share no network: "
                        "give both an ospf section so the session can cross the AS",
                        path,
                    )

            self._resolve_bgp_peers(lab, node)
            if any(not neighbor.internal for neighbor in node.bgp_neighbors):
                for neighbor in node.bgp_neighbors:
                    neighbor.next_hop_self = neighbor.internal
            self._resolve_bgp_networks(lab, node)
            self._resolve_loopback(lab, node)

        self._check_full_mesh(speakers)

    def _bgp_peer(self, lab: Lab, node: Node, peer_name: str, path: ConfigPath) -> Node | None:
        if peer_name == node.name:
            self._error("a router cannot be its own BGP neighbor", path)
            return None
        peer = lab.nodes.get(peer_name)
        if peer is None:
            close = difflib.get_close_matches(peer_name, list(lab.nodes), n=1, cutoff=0.6)
            self._error(f"node '{peer_name}' does not exist" + (f": did you mean '{close[0]}'?" if close else ""), path)
            return None
        if peer.frr_config is not None:
            self._error(
                f"'{peer_name}' uses frr_config: declare it under 'peers' with its address and AS", path
            )
            return None
        if not peer.bgp:
            self._error(f"'{peer_name}' has no bgp section", path)
            return None
        if node.name not in peer.bgp.get("neighbors", []):
            self._error(f"the session is declared only here: add '{node.name}' to the neighbors of '{peer_name}'", path)
            return None
        return peer

    def _resolve_bgp_peers(self, lab: Lab, node: Node) -> None:
        """Peers not generated by SKaF: single-hop sessions to an address and an AS."""
        owner = {
            interface.ip.ip: (other, interface)
            for other in lab.nodes.values()
            for interface in other.interfaces
            if interface.ip is not None
        }
        sessions = {neighbor.address for neighbor in node.bgp_neighbors}
        for index, peer in enumerate(node.bgp.get("peers", [])):
            path = ("nodes", node.name, "bgp", "peers", index)
            address = IPv4Address(peer["ip"])
            if address in sessions:
                self._error(f"{address} already has a BGP session on '{node.name}'", path + ("ip",))
                continue
            if not any(address in subnet for subnet in self._local_subnets(node)):
                self._error(
                    f"peer {address} is outside every local subnet of '{node.name}': "
                    "multihop sessions are outside the dictionary, use frr_config",
                    path + ("ip",),
                )
                continue
            other = owner.get(address)
            if other is not None and other[0] is node:
                self._error(f"{address} is an address of '{node.name}' itself", path + ("ip",))
                continue
            if other is not None and other[0].bgp and other[0].frr_config is None:
                self._error(
                    f"{address} belongs to '{other[0].name}', which SKaF generates: list '{other[0].name}' in neighbors",
                    path + ("ip",),
                )
                continue
            if other is not None and other[0].is_router and not other[0].bgp and other[0].frr_config is None:
                self._error(
                    f"{address} belongs to '{other[0].name}', which has no bgp section: the session never comes up",
                    path + ("ip",),
                )
                continue
            label = peer.get("description") or (other[0].name if other else "external")
            node.bgp_neighbors.append(BgpNeighbor(address, peer["asn"], label, internal=peer["asn"] == node.asn))
            sessions.add(address)

    def _resolve_bgp_networks(self, lab: Lab, node: Node) -> None:
        names = node.bgp.get("networks", [])
        path = ("nodes", node.name, "bgp", "networks")
        self._check_repeated(names, path, "network")
        networks = lab.networks()
        for index, name in enumerate(names):
            if name in names[:index]:
                continue
            if name not in networks:
                close = difflib.get_close_matches(name, list(networks), n=1, cutoff=0.6)
                self._error(f"network '{name}' does not exist" + (f": did you mean '{close[0]}'?" if close else ""), path + (index,))
            elif name not in self._subnets:
                self._error(f"network '{name}' has no addressed interface, so it has no subnet to announce", path + (index,))
            elif not self._has_route_to(lab, node, name):
                # bgp network import-check: FRR announces only prefixes present in the routing table.
                self._error(
                    f"'{node.name}' has no interface on network '{name}' and does not learn it through ospf or rip: "
                    "BGP never announces it",
                    path + (index,),
                )
            else:
                node.bgp_networks.append(self._subnets[name])

    def _has_route_to(self, lab: Lab, node: Node, network: str) -> bool:
        """Whether the router has ``network`` in its routing table: connected, static or learned via OSPF/RIP."""
        if any(interface.network == network and interface.ip is not None for interface in node.interfaces):
            return True
        subnet = self._subnets[network]
        if node.gateway is not None or any(subnet.subnet_of(route.to) for route in node.routes):
            return True
        if any(other.frr_config is not None for other, _ in lab.networks()[network]):
            return True  # hand-written routing may announce it: the validator cannot tell
        return network in self._igp_networks(lab, node)

    def _igp_networks(self, lab: Lab, node: Node) -> set[str]:
        """Networks the router learns through OSPF or RIP, across routers that redistribute between the two."""
        protocols = ("ospf", "rip")
        domains = self._routing_domains(lab)

        def domains_of(router: Node) -> set[tuple[str, str]]:
            return {
                (protocol, domains[protocol][router.name])
                for protocol in protocols
                if any(interface.runs(protocol) for interface in router.interfaces)
            }

        reach = domains_of(node)
        bridges = [
            pairs
            for router in lab.nodes.values()
            if router.is_router and router.frr_config is None and len(pairs := domains_of(router)) > 1
        ]
        changed = True
        while changed:
            changed = False
            for pairs in bridges:
                if pairs & reach and not pairs <= reach:
                    reach |= pairs
                    changed = True

        return {
            network
            for network, attachments in lab.networks().items()
            for other, interface in attachments
            for protocol in protocols
            if interface.runs(protocol) and (protocol, domains[protocol][other.name]) in reach
        }

    def _resolve_loopback(self, lab: Lab, node: Node) -> None:
        """iBGP sessions across the AS use the router ID: it must be an address announced in OSPF."""
        if not any(neighbor.update_source for neighbor in node.bgp_neighbors):
            return
        router_id = node.bgp_router_id
        path = ("nodes", node.name, "bgp", "router_id")
        own = [interface for interface in node.interfaces if interface.ip is not None and interface.ip.ip == router_id]
        if own:
            if not own[0].runs("ospf"):
                self._error(
                    f"router ID {router_id} is the address of {own[0].name} ({own[0].network}), which is not in OSPF: "
                    "iBGP neighbors could not reach it",
                    path,
                )
            return
        for other in lab.nodes.values():
            for interface in other.interfaces:
                if interface.ip is not None and interface.ip.ip == router_id:
                    self._error(f"router ID {router_id} is the address of {other.name}:{interface.name}", path)
                    return
        for network, subnet in self._subnets.items():
            if router_id in subnet:
                self._error(f"router ID {router_id} is inside network '{network}' ({subnet})", path)
                return
        node.loopback = router_id

    def _check_full_mesh(self, speakers: dict[str, Node]) -> None:
        by_as: dict[int, list[Node]] = defaultdict(list)
        for node in speakers.values():
            by_as[node.asn].append(node)
        for asn, members in by_as.items():
            for left, right in combinations(members, 2):
                if right.name not in left.bgp.get("neighbors", []) and left.name not in right.bgp.get("neighbors", []):
                    self._warning(
                        f"'{left.name}' and '{right.name}' are both in AS {asn} but not BGP neighbors: "
                        "iBGP needs every pair of routers of the AS to be neighbors",
                        ("nodes", right.name, "bgp", "neighbors"),
                    )

    # -- redistribution --------------------------------------------------------

    @staticmethod
    def _routing_domains(lab: Lab) -> dict[str, dict[str, str]]:
        """For each protocol, the routing domain of every router: routers linked by that protocol share one."""
        parent: dict[tuple[str, str], tuple[str, str]] = {}

        def find(item: tuple[str, str]) -> tuple[str, str]:
            parent.setdefault(item, item)
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        def union(protocol: str, left: str, right: str) -> None:
            parent[find((protocol, left))] = find((protocol, right))

        for attachments in lab.networks().values():
            for protocol in ("ospf", "rip"):
                routers = [node.name for node, interface in attachments if node.is_router and interface.runs(protocol)]
                for other in routers[1:]:
                    union(protocol, routers[0], other)
        for node in lab.nodes.values():
            for neighbor in node.bgp_neighbors:
                union("bgp", node.name, neighbor.peer)

        return {
            protocol: {node.name: find((protocol, node.name))[1] for node in lab.nodes.values()}
            for protocol in ("ospf", "rip", "bgp")
        }

    def _check_unrouted_lans(self, lab: Lab) -> None:
        """Warn about a LAN with hosts whose routers run OSPF or RIP with neighbors but announce it nowhere."""
        domains = self._routing_domains(lab)
        domain_size = Counter(
            (protocol, domain) for protocol in ("ospf", "rip") for domain in domains[protocol].values()
        )
        announced_in_bgp = {subnet for node in lab.nodes.values() for subnet in node.bgp_networks}
        static = [route.to for node in lab.nodes.values() for route in node.routes if route.to.prefixlen > 0]

        for network, attachments in lab.networks().items():
            addressed = [(node, interface) for node, interface in attachments if interface.ip is not None]
            routers = [node for node, _ in addressed if node.is_router]
            if not routers or not any(not node.is_router and not node.is_switch for node, _ in addressed):
                continue
            if any(router.frr_config is not None for router in routers):
                continue  # its routing is hand-written
            if any(interface.routing for _, interface in addressed):
                continue  # OSPF or RIP runs on it
            subnet = addressed[0][1].ip.network
            if subnet in announced_in_bgp or any(subnet.subnet_of(route) for route in static):
                continue
            # Only routers with routing neighbors: a lone router already reaches all its LANs.
            speaking = [
                router
                for router in routers
                if any(
                    domain_size[(protocol, domains[protocol][router.name])] > 1
                    for protocol in ("ospf", "rip")
                    if getattr(router, protocol)
                )
            ]
            if speaking:
                self._warning(
                    f"network '{network}' has hosts but no router announces it (it is in no ospf, rip or bgp "
                    f"networks of {', '.join(router.name for router in speaking)}): the rest of the lab cannot reach them",
                    ("nodes", speaking[0].name),
                    at_key=True,
                )

    def _resolve_redistribution(self, lab: Lab) -> None:
        domains = self._routing_domains(lab)
        pairs: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
        for node in lab.nodes.values():
            if not node.is_router or node.frr_config is not None or len(node.routing) < 2:
                continue
            # BGP announces only its explicit networks; OSPF and RIP receive the routes of the others.
            node.redistribute = {
                protocol: [other for other in node.routing if other != protocol] for protocol in node.routing if protocol != "bgp"
            }
            if "ospf" in node.routing and "rip" in node.routing:
                # Routes can loop back only between routers in the same domain of both protocols.
                pairs[("ospf", "rip", domains["ospf"][node.name], domains["rip"][node.name])].append(node.name)

        for (left, right, _, _), routers in pairs.items():
            if len(routers) > 1:
                self.report.warning(
                    f"routers {', '.join(routers)} all redistribute between {left} and {right} in the same domains: "
                    "each route is redistributed at most once, but paths may be suboptimal; "
                    "use frr_config for finer control",
                    self._at_key(("nodes", routers[1])),
                    ("nodes", routers[1]),
                )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def read_lab(path: Path, dictionary: Dictionary | None = None) -> tuple[Lab | None, IssueReport]:
    """Run the Lexer and the Parser on a lab file. The lab is ``None`` if there are errors."""
    dictionary = dictionary or default_dictionary()
    report = IssueReport(source=path)
    tokens = tokenize(path, dictionary, report)
    lab = None
    if tokens is not None:
        lab = Parser(dictionary, report, path).parse(tokens)
    return (lab if report.valid else None), report


def read_lab_text(text: str, source: Path, dictionary: Dictionary | None = None) -> tuple[Lab | None, IssueReport]:
    """Like read_lab, for YAML text that is not (yet) a file.

    ``source`` is where the file is, or would be: ``files`` folders are resolved
    against its parent and messages name it. The text goes through the same
    Lexer and Parser as a file, so the two entry points cannot diverge.
    """
    dictionary = dictionary or default_dictionary()
    report = IssueReport(source=source)
    tokens = Lexer(dictionary, report).tokenize_text(text)
    lab = None
    if tokens is not None:
        lab = Parser(dictionary, report, source).parse(tokens)
    return (lab if report.valid else None), report
