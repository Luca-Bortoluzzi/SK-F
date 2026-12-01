"""UI project documents and their conversion to and from SKaF YAML.

The browser edits a *document*: a JSON object with stable ids for nodes, ports
and networks, and the positions of the drawing. Only the YAML is saved: the
drawing is not, and a lab is always opened with an automatic layout. This module

* checks the shape of a document (``check_document``) and reports repeated
  names as diagnostics (``naming_issues``);
* converts it to the plain SKaF configuration (``document_to_config``) and to
  YAML text (``render_yaml``), keeping the comments and formatting of an
  existing file when one is given;
* builds a document from an existing YAML file (``open_config``), with an
  automatic layout, refusing files it could not write back unchanged;
* maps the generator's diagnostics (paths such as
  ``nodes.r1.interfaces[0].ip``) back to document elements and fields;
* writes files inside the workspace only, atomically.

The SKaF generator stays the only authority on what is valid: this module
never re-implements its rules. In particular it never *fixes* a file: keys the
editor does not know and references to missing names are carried through, so
the generator still reports them.

Document, version 1::

    {
      "version": 1, "revision": 7,
      "lab": {"name": "...", "description": "...", ...},
      "addressing": {"point_to_point": "10.0.255.0/24"},     # optional
      "networks": [{"id": "l1", "name": "lan_a", "kind": "lan" | "link",
                    "subnet": "10.0.1.0/24" | null, "capture": false}],
      "nodes": [{"id": "n1", "name": "r1", "type": "host" | "router",
                 "ports": [{"id": "p1", "network": "l1" | null, "ip": "10.0.1.1/24" | "auto" | null}],
                 "image", "gateway", "routes", "files", "startup", "roles",
                 "kathara", "frr_config", "ospf", "rip", "bgp": ...}],
      "capture_order": ["l1", ...],     # optional: order of capture.networks in the file
      "extra": {"top": {...}, "lab": {...}, "addressing": {...}, "capture": {...}},
      "layout": {"nodes": {"n1": {"x": 0, "y": 0}}, "networks": {...}, "viewport": {...}}
    }

Routing sections refer to ids, not names (``ospf.areas[].networks``,
``rip.networks`` and ``bgp.networks`` hold network ids, ``bgp.neighbors`` node
ids), so renaming an element never breaks a reference. A reference to a name
the lab does not have is kept as ``"?<name>"``. Keys the editor does not model
are kept in ``extra`` objects (on the document, nodes, ports, routing sections
and areas) and written back as they were.
"""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DOCUMENT_VERSION = 1
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
LAB_FIELDS = ("name", "description", "version", "author", "email", "web")
# Node keys copied as they are between document and YAML (no id translation).
PLAIN_NODE_KEYS = ("image", "gateway", "routes", "files", "startup", "roles", "kathara", "frr_config")
NODE_KEYS = ("type", "interfaces", "ports", "stp", *PLAIN_NODE_KEYS, "ospf", "rip", "bgp")
NODE_TYPES = ("host", "router", "switch")
TOP_KEYS = ("lab", "capture", "addressing", "nodes")
MISSING = "?"  # prefix of a routing reference to a name the lab does not have
EXTRA_SECTIONS = ("top", "lab", "addressing", "capture")


class DocumentError(ValueError):
    """The document is not well formed (a bug in the client, not a network error)."""


class NotRepresentable(ValueError):
    """A YAML file the editor cannot open without changing it."""


# ---------------------------------------------------------------------------
# Shape of a document
# ---------------------------------------------------------------------------


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DocumentError(message)


def _optional(value: Any, kind: type | tuple[type, ...]) -> bool:
    return value is None or isinstance(value, kind)


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _extra_ok(owner: dict[str, Any], what: str) -> None:
    _require(_optional(owner.get("extra"), dict), f"{what}: extra must be an object")


def _ref_ok(ref: str, known: set[str]) -> bool:
    return ref in known or (ref.startswith(MISSING) and len(ref) > 1)


def check_document(document: Any) -> None:
    """Raise DocumentError if the document does not have the expected shape.

    Only the shape is checked here (what the conversion relies on); values such
    as addresses or names are the generator's business.
    """
    _require(isinstance(document, dict), "the document must be an object")
    _require(document.get("version") == DOCUMENT_VERSION, f"unsupported document version {document.get('version')!r}")
    _require(isinstance(document.get("lab"), dict), "lab must be an object")
    _require(_optional(document.get("addressing"), dict), "addressing must be an object")
    _require(_optional(document.get("layout"), dict), "layout must be an object")
    _require(document.get("capture_order") is None or _string_list(document["capture_order"]), "capture_order must be a list of ids")
    extra = document.get("extra")
    _require(_optional(extra, dict), "extra must be an object")
    for section, value in (extra or {}).items():
        _require(section in EXTRA_SECTIONS and isinstance(value, dict), f"extra.{section} is not a known object")
    networks = document.get("networks")
    nodes = document.get("nodes")
    _require(isinstance(networks, list) and isinstance(nodes, list), "networks and nodes must be lists")

    network_ids: set[str] = set()
    for network in networks:
        _require(isinstance(network, dict) and isinstance(network.get("id"), str), "every network needs an id")
        what = f"network {network['id']}"
        _require(network["id"] not in network_ids, f"{what}: the id is repeated")
        _require(isinstance(network.get("name"), str), f"{what} needs a name")
        _require(network.get("kind", "lan") in ("lan", "link"), f"{what} has an unknown kind")
        _require(_optional(network.get("subnet"), str), f"{what}: subnet must be a string or null")
        _require(_optional(network.get("capture"), bool), f"{what}: capture must be true or false")
        network_ids.add(network["id"])

    node_ids: set[str] = set()
    port_ids: set[str] = set()
    for node in nodes:
        _require(isinstance(node, dict) and isinstance(node.get("id"), str), "every node needs an id")
        what = f"node {node['id']}"
        _require(node["id"] not in node_ids, f"{what}: the id is repeated")
        _require(isinstance(node.get("name"), str), f"{what} needs a name")
        _require(node.get("type", "host") in NODE_TYPES, f"{what} has an unknown type")
        _require(_optional(node.get("stp"), bool), f"{what}: stp must be true or false")
        _require(_optional(node.get("subnet"), str), f"{what}: subnet must be a string or null")
        _require(_optional(node.get("explicit_type"), bool), f"{what}: explicit_type must be true or false")
        _require(isinstance(node.get("ports", []), list), f"{what}: ports must be a list")
        _extra_ok(node, what)
        node_ids.add(node["id"])
        for port in node.get("ports", []):
            _require(isinstance(port, dict) and isinstance(port.get("id"), str), f"{what}: every port needs an id")
            _require(port["id"] not in port_ids, f"port {port['id']}: the id is repeated")
            _require(port.get("network") is None or port["network"] in network_ids, f"port {port['id']} refers to an unknown network")
            _require(_optional(port.get("switch"), str), f"port {port['id']}: switch must be a node id or null")
            _require(_optional(port.get("connect"), str), f"port {port['id']}: connect must be a node id or null")
            _require(not (port.get("network") and port.get("switch")), f"port {port['id']}: a network or a switch, not both")
            _require(_optional(port.get("ip"), (str, int, float)), f"port {port['id']}: ip must be a string or null")
            _extra_ok(port, f"port {port['id']}")
            port_ids.add(port["id"])
        for section in ("ospf", "rip", "bgp"):
            _require(_optional(node.get(section), dict), f"{what}: {section} must be an object or null")
            if node.get(section) is not None:
                _extra_ok(node[section], f"{what} {section}")
        ospf = node.get("ospf")
        if ospf is not None:
            _require(isinstance(ospf.get("areas", []), list), f"{what}: ospf.areas must be a list")
            for area in ospf.get("areas", []):
                _require(isinstance(area, dict), f"{what}: every OSPF area must be an object")
                _require(_string_list(area.get("networks", [])), f"{what}: OSPF area networks must be a list of ids")
                _require(_optional(area.get("type"), str), f"{what}: OSPF area type must be a string")
                _extra_ok(area, f"{what} OSPF area")
        if node.get("rip") is not None:
            _require(_string_list(node["rip"].get("networks", [])), f"{what}: rip.networks must be a list of ids")
        bgp = node.get("bgp")
        if bgp is not None:
            for key in ("neighbors", "networks"):
                _require(_string_list(bgp.get(key, [])), f"{what}: bgp.{key} must be a list of ids")
            _require(isinstance(bgp.get("peers", []), list), f"{what}: bgp.peers must be a list")

    # A switch is also the name of its network: routing may refer to it.
    switch_ids = {node["id"] for node in nodes if node.get("type") == "switch"}
    for node in nodes:
        for port in node.get("ports", []):
            for key in ("switch", "connect"):
                if port.get(key) is not None:
                    _require(_ref_ok(port[key], node_ids), f"port {port['id']}: {key} refers to an unknown node id")
        for network_id in _routing_network_refs(node):
            _require(_ref_ok(network_id, network_ids | switch_ids), f"node {node['name']}: routing refers to an unknown network id")
        for node_id in (node.get("bgp") or {}).get("neighbors", []):
            _require(_ref_ok(node_id, node_ids), f"node {node['name']}: a BGP neighbor refers to an unknown node id")


def _routing_network_refs(node: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for area in (node.get("ospf") or {}).get("areas", []):
        refs.extend(area.get("networks", []))
    refs.extend((node.get("rip") or {}).get("networks", []))
    refs.extend((node.get("bgp") or {}).get("networks", []))
    return refs


def naming_issues(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Errors for names used by more than one node or more than one network.

    In YAML a name is a key: two nodes called the same would become one, and two
    networks called the same would be joined into one collision domain. These are
    user errors, reported like the generator's, on every element involved.
    """
    issues: list[dict[str, Any]] = []
    for collection, kind, label in (("nodes", "node", "node"), ("networks", "network", "network")):
        seen: dict[str, list[str]] = {}
        for element in document[collection]:
            seen.setdefault(element["name"], []).append(element["id"])
        for name, element_ids in seen.items():
            if len(element_ids) < 2:
                continue
            for element_id in element_ids:
                issues.append({
                    "severity": "error",
                    "message": f"{len(element_ids)} {label}s are called '{name}': names must be unique",
                    "path": f"{collection}.{name}",
                    "line": None,
                    "target": {"kind": kind, "id": element_id, "field": "name"},
                })
    return issues


# ---------------------------------------------------------------------------
# Document -> SKaF configuration
# ---------------------------------------------------------------------------


@dataclass
class IdMap:
    """How YAML names and positions map back to document ids."""

    nodes: dict[str, str] = field(default_factory=dict)  # node name -> node id
    ports: dict[tuple[str, int], str] = field(default_factory=dict)  # (node name, interface index) -> port id
    networks: dict[str, str] = field(default_factory=dict)  # network name -> network id
    capture: list[str] = field(default_factory=list)  # capture.networks index -> network id


def _blank(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _with_extra(body: dict[str, Any], owner: dict[str, Any] | None) -> dict[str, Any]:
    """``body`` followed by the keys the editor does not model, as they were read."""
    for key, value in ((owner or {}).get("extra") or {}).items():
        if key not in body:
            body[key] = value
    return body


def document_to_config(document: dict[str, Any]) -> tuple[dict[str, Any], IdMap]:
    """The plain SKaF configuration of a document, and the map back to its ids."""
    check_document(document)
    repeated = naming_issues(document)
    if repeated:
        raise DocumentError(repeated[0]["message"])
    ids = IdMap()
    network_name = {network["id"]: network["name"] for network in document["networks"]}
    node_name = {node["id"]: node["name"] for node in document["nodes"]}
    extra = document.get("extra") or {}

    switch_name = {node["id"]: node["name"] for node in document["nodes"] if node.get("type") == "switch"}

    def network_ref(ref: str) -> str:
        """A network id, a switch id (the switch's network) or "?<name>" -> the name written in YAML."""
        if ref in network_name:
            return network_name[ref]
        if ref in switch_name:
            return switch_name[ref]
        return ref[len(MISSING):]

    def node_ref(ref: str) -> str:
        return ref[len(MISSING):] if ref not in node_name and ref.startswith(MISSING) else node_name[ref]

    for network in document["networks"]:
        ids.networks[network["name"]] = network["id"]

    config: dict[str, Any] = {}
    lab = {key: document["lab"][key] for key in LAB_FIELDS if not _blank(document["lab"].get(key))}
    config["lab"] = _with_extra(lab, {"extra": extra.get("lab")})

    captured = {network["id"]: network for network in document["networks"] if network.get("capture")}
    # The order of the file first (capture_order), then networks captured in the editor.
    order = [ref for ref in document.get("capture_order") or [] if ref in captured]
    capture = [captured[ref] for ref in dict.fromkeys(order + list(captured))]
    if capture or extra.get("capture"):
        section: dict[str, Any] = {}
        if capture:
            section["networks"] = [network["name"] for network in capture]
            ids.capture = [network["id"] for network in capture]
        config["capture"] = _with_extra(section, {"extra": extra.get("capture")})

    addressing: dict[str, Any] = {}
    pool = (document.get("addressing") or {}).get("point_to_point")
    if not _blank(pool):
        addressing["point_to_point"] = pool
    subnets = {network["name"]: network["subnet"] for network in document["networks"] if not _blank(network.get("subnet"))}
    # A switch's network is named after it: its subnet goes under the switch's name.
    subnets.update({node["name"]: node["subnet"] for node in document["nodes"]
                    if node.get("type") == "switch" and not _blank(node.get("subnet"))})
    if subnets:
        addressing["subnets"] = subnets
    _with_extra(addressing, {"extra": extra.get("addressing")})
    if addressing:
        config["addressing"] = addressing

    nodes: dict[str, Any] = {}
    for node in document["nodes"]:
        ids.nodes[node["name"]] = node["id"]
        body: dict[str, Any] = {}
        node_type = node.get("type", "host")
        if node_type != "host" or node.get("explicit_type"):
            body["type"] = node_type
        if node_type == "switch":
            if node.get("stp") is not None:
                body["stp"] = node["stp"]
            switch_ports = []
            for index, port in enumerate(node.get("ports", [])):
                ids.ports[(node["name"], index)] = port["id"]
                item: dict[str, Any] = {} if port.get("connect") is None else {"connect": node_ref(port["connect"])}
                switch_ports.append(_with_extra(item, port))
            body["ports"] = switch_ports
        else:
            interfaces = []
            for index, port in enumerate(node.get("ports", [])):
                ids.ports[(node["name"], index)] = port["id"]
                interface: dict[str, Any] = {}
                if port.get("network") is not None:
                    interface["network"] = network_name[port["network"]]
                if port.get("switch") is not None:
                    interface["switch"] = node_ref(port["switch"])
                if not _blank(port.get("ip")):
                    interface["ip"] = port["ip"]
                interfaces.append(_with_extra(interface, port))
            body["interfaces"] = interfaces
        for key in PLAIN_NODE_KEYS:
            value = node.get(key)
            if key == "startup" and isinstance(value, list):
                # The editor keeps the lines as typed; empty ones are not commands.
                value = [line for line in value if not (isinstance(line, str) and line.strip() == "")]
            if not _blank(value):
                body[key] = value
        if node.get("ospf") is not None:
            ospf = node["ospf"]
            section = {} if ospf.get("router_id") is None else {"router_id": ospf["router_id"]}
            areas = []
            for area in ospf.get("areas", []):
                item: dict[str, Any] = {} if area.get("id") is None else {"id": area["id"]}
                if area.get("type") is not None:
                    item["type"] = area["type"]
                item["networks"] = [network_ref(ref) for ref in area.get("networks", [])]
                areas.append(_with_extra(item, area))
            section["areas"] = areas
            body["ospf"] = _with_extra(section, ospf)
        if node.get("rip") is not None:
            body["rip"] = _with_extra({"networks": [network_ref(ref) for ref in node["rip"].get("networks", [])]}, node["rip"])
        if node.get("bgp") is not None:
            bgp = node["bgp"]
            section = {key: bgp[key] for key in ("asn", "router_id") if bgp.get(key) is not None}
            if bgp.get("neighbors"):
                section["neighbors"] = [node_ref(ref) for ref in bgp["neighbors"]]
            if bgp.get("peers"):
                section["peers"] = bgp["peers"]
            if bgp.get("networks"):
                section["networks"] = [network_ref(ref) for ref in bgp["networks"]]
            body["bgp"] = _with_extra(section, bgp)
        nodes[node["name"]] = _with_extra(body, node)
    config["nodes"] = nodes
    return _with_extra(config, {"extra": extra.get("top")}), ids


# ---------------------------------------------------------------------------
# YAML text, keeping the comments of an existing file
# ---------------------------------------------------------------------------


def _ruamel():
    try:
        from ruamel.yaml import YAML
        from ruamel.yaml.comments import CommentedMap, CommentedSeq
    except ImportError as exc:  # pragma: no cover - reported by skaf ui
        raise RuntimeError("the editor needs ruamel.yaml: pip install 'ruamel.yaml>=0.17'") from exc
    return YAML, CommentedMap, CommentedSeq


def _yaml():
    YAML, _, _ = _ruamel()
    yaml = YAML(typ="rt")
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    yaml.preserve_quotes = True
    return yaml


# Lists written on one line, as in the example configurations.
_FLOW_LISTS = {"networks", "neighbors", "roles", "sysctl", "env", "ports"}


def _commented(value: Any, key: str | None = None, parent: str | None = None) -> Any:
    """Plain data as ruamel nodes, in the style of the example configurations."""
    _, CommentedMap, CommentedSeq = _ruamel()
    if isinstance(value, dict):
        result = CommentedMap()
        for child_key, child in value.items():
            result[child_key] = _commented(child, child_key, key)
        # One interface, switch port, route or peer per line: {network: lan_a, ip: 10.0.1.1/24}
        if parent in ("interfaces", "ports", "routes", "peers"):
            result.fa.set_flow_style()
        return result
    if isinstance(value, list):
        result = CommentedSeq()
        for item in value:
            result.append(_commented(item, None, key))
        if key in _FLOW_LISTS and all(not isinstance(item, (dict, list)) for item in value):
            result.fa.set_flow_style()
        return result
    return value


def _merge(old: Any, new: Any, key: str | None = None, parent: str | None = None) -> Any:
    """Update ruamel data in place so that it equals ``new``, keeping comments and styles."""
    _, CommentedMap, CommentedSeq = _ruamel()
    if isinstance(new, dict) and isinstance(old, CommentedMap):
        # A key removed and one added in its place is a rename (e.g. a node renamed in
        # the editor): rename it in place so its comments and position stay.
        removed = [existing for existing in old.keys() if existing not in new]
        added = [wanted for wanted in new.keys() if wanted not in old]
        if removed and len(removed) == len(added):
            for old_key, new_key in zip(removed, added):
                position = list(old.keys()).index(old_key)
                value = old[old_key]
                comment = old.ca.items.pop(old_key, None)
                del old[old_key]
                old.insert(position, new_key, value)
                if comment is not None:
                    old.ca.items[new_key] = comment
        for existing in list(old.keys()):
            if existing not in new:
                del old[existing]
        for index, (child_key, child) in enumerate(new.items()):
            if child_key in old:
                old[child_key] = _merge(old[child_key], child, child_key, key)
            else:
                old.insert(min(index, len(old)), child_key, _commented(child, child_key, key))
        return old
    if isinstance(new, list) and isinstance(old, CommentedSeq):
        common = min(len(old), len(new))
        for index in range(common):
            old[index] = _merge(old[index], new[index], None, key)
        del old[len(new):]
        for item in new[common:]:
            old.append(_commented(item, None, key))
        return old
    if type(old) is not bool and old == new and type(new) is not bool:
        return old  # keep the original scalar: its quotes and formatting
    if isinstance(old, bool) and isinstance(new, bool) and old == new:
        return old
    return _commented(new, key, parent)


def render_yaml(config: dict[str, Any], existing: str | None = None) -> str:
    """YAML text of a configuration. With ``existing`` text, its comments and layout are kept."""
    yaml = _yaml()
    if existing and existing.strip():
        if load_yaml(existing) == json.loads(json.dumps(config, default=str)):
            return existing  # nothing changed: keep the file byte for byte
        data = yaml.load(existing)
        _, CommentedMap, _ = _ruamel()
        if isinstance(data, CommentedMap):
            data = _merge(data, config)
        else:
            data = _commented(config)
    else:
        data = _commented(config)
    stream = io.StringIO()
    yaml.dump(data, stream)
    return stream.getvalue()


def load_yaml(text: str) -> Any:
    """Plain Python data of YAML text (comments dropped)."""
    return json.loads(json.dumps(_yaml().load(text) or {}, default=str))


# ---------------------------------------------------------------------------
# SKaF configuration -> document
# ---------------------------------------------------------------------------


def _unmodelled(mapping: dict[str, Any], known: tuple[str, ...]) -> dict[str, Any]:
    return {key: value for key, value in mapping.items() if key not in known}


def _mapping(value: Any, where: str) -> dict[str, Any]:
    """A YAML mapping, or {} for an empty value; anything else cannot be shown as a drawing."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise NotRepresentable(f"{where} must be a mapping, not {type(value).__name__}")
    return value


def _sequence(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise NotRepresentable(f"{where} must be a list, not {type(value).__name__}")
    return value


def config_to_document(config: dict[str, Any]) -> dict[str, Any]:
    """A document for an existing configuration, with an automatic layout.

    Raises NotRepresentable when the file has a shape the editor cannot draw (a
    list where nodes are expected, an interface that is not a mapping, ...).
    Use ``open_config``, which also checks that nothing would be lost.
    """
    config = _mapping(config, "the file")

    raw_nodes = _mapping(config.get("nodes"), "nodes")
    addressing = _mapping(config.get("addressing"), "addressing")
    subnets = _mapping(addressing.get("subnets"), "addressing.subnets")
    capture_section = _mapping(config.get("capture"), "capture")
    capture_names = _sequence(capture_section.get("networks"), "capture.networks")
    lab_section = _mapping(config.get("lab"), "lab")
    bodies = {name: _mapping(body, f"nodes.{name}") for name, body in raw_nodes.items()}
    interfaces_of = {
        name: [_mapping(item, f"nodes.{name}.interfaces[{index}]")
               for index, item in enumerate(_sequence(body.get("interfaces"), f"nodes.{name}.interfaces"))]
        for name, body in bodies.items()
    }

    # Networks in order of appearance: interfaces first, then names only used elsewhere.
    order: list[str] = []
    attachments: dict[str, int] = {}
    for interfaces in interfaces_of.values():
        for interface in interfaces:
            name = interface.get("network")
            if isinstance(name, str):
                attachments[name] = attachments.get(name, 0) + 1
                if name not in order:
                    order.append(name)
    # A subnet under a switch's name belongs to the switch, not to a network.
    switch_names = {name for name, body in bodies.items() if body.get("type") == "switch"}
    for name in [name for name in subnets if name not in switch_names] + [name for name in capture_names if isinstance(name, str)]:
        if name not in order:
            order.append(name)

    networks = []
    network_id: dict[str, str] = {}
    for name in order:
        network_id[name] = f"l:{name}"
        kind = "link" if attachments.get(name) == 2 and name not in subnets else "lan"
        subnet = subnets.get(name)
        networks.append({
            "id": network_id[name],
            "name": name,
            "kind": kind,
            "subnet": subnet if isinstance(subnet, str) else None,
            "capture": name in capture_names,
        })

    node_id = {name: f"n:{name}" for name in bodies}

    def network_refs(values: Any, where: str) -> list[str]:
        """Network names -> network ids; a switch's name -> the switch's id; unknown -> "?<name>"."""
        return [
            network_id.get(ref) or (node_id[ref] if ref in switch_names else f"{MISSING}{ref}")
            for ref in _sequence(values, where)
        ]

    def node_ref(ref: Any) -> Any:
        return node_id.get(ref) or f"{MISSING}{ref}" if isinstance(ref, str) else ref

    nodes = []
    for name, body in bodies.items():
        node: dict[str, Any] = {
            "id": node_id[name],
            "name": name,
            "type": body.get("type") if body.get("type") in ("router", "switch") else "host",
            "ports": [],
        }
        if "type" in body:
            node["explicit_type"] = True
        if node["type"] == "switch":
            if "stp" in body:
                node["stp"] = body["stp"]
            if isinstance(subnets.get(name), str):
                node["subnet"] = subnets[name]
            for index, item in enumerate(_sequence(body.get("ports"), f"nodes.{name}.ports")):
                item = _mapping(item, f"nodes.{name}.ports[{index}]")
                port = {"id": f"{node_id[name]}:p{index}", "connect": node_ref(item["connect"]) if "connect" in item else None}
                extra = _unmodelled(item, ("connect",))
                if extra:
                    port["extra"] = extra
                node["ports"].append(port)
        for index, interface in enumerate(interfaces_of[name]):
            port = {
                "id": f"{node_id[name]}:p{index}",
                "network": network_id.get(interface.get("network")) if isinstance(interface.get("network"), str) else None,
                "ip": interface.get("ip"),
            }
            if "switch" in interface:
                port["switch"] = node_ref(interface["switch"])
            extra = _unmodelled(interface, ("network", "ip", "switch"))
            if extra:
                port["extra"] = extra
            node["ports"].append(port)
        for key in PLAIN_NODE_KEYS:
            if key in body:
                node[key] = body[key]
        if "ospf" in body:
            ospf = _mapping(body["ospf"], f"nodes.{name}.ospf")
            areas = []
            for index, area in enumerate(_sequence(ospf.get("areas"), f"nodes.{name}.ospf.areas")):
                area = _mapping(area, f"nodes.{name}.ospf.areas[{index}]")
                item: dict[str, Any] = {
                    "id": area.get("id"),
                    "type": area.get("type"),
                    "networks": network_refs(area.get("networks"), f"nodes.{name}.ospf.areas[{index}].networks"),
                }
                extra = _unmodelled(area, ("id", "type", "networks"))
                if extra:
                    item["extra"] = extra
                areas.append(item)
            node["ospf"] = {"router_id": ospf.get("router_id"), "areas": areas}
            extra = _unmodelled(ospf, ("router_id", "areas"))
            if extra:
                node["ospf"]["extra"] = extra
        if "rip" in body:
            rip = _mapping(body["rip"], f"nodes.{name}.rip")
            node["rip"] = {"networks": network_refs(rip.get("networks"), f"nodes.{name}.rip.networks")}
            extra = _unmodelled(rip, ("networks",))
            if extra:
                node["rip"]["extra"] = extra
        if "bgp" in body:
            bgp = _mapping(body["bgp"], f"nodes.{name}.bgp")
            node["bgp"] = {
                "asn": bgp.get("asn"),
                "router_id": bgp.get("router_id"),
                "neighbors": [node_id.get(ref) or f"{MISSING}{ref}" for ref in _sequence(bgp.get("neighbors"), f"nodes.{name}.bgp.neighbors")],
                "peers": _sequence(bgp.get("peers"), f"nodes.{name}.bgp.peers"),
                "networks": network_refs(bgp.get("networks"), f"nodes.{name}.bgp.networks"),
            }
            extra = _unmodelled(bgp, ("asn", "router_id", "neighbors", "peers", "networks"))
            if extra:
                node["bgp"]["extra"] = extra
        extra = _unmodelled(body, NODE_KEYS)
        if extra:
            node["extra"] = extra
        nodes.append(node)

    document_extra = {
        "top": _unmodelled(config, TOP_KEYS),
        "lab": _unmodelled(lab_section, LAB_FIELDS),
        "addressing": _unmodelled(addressing, ("point_to_point", "subnets")),
        "capture": _unmodelled(capture_section, ("networks",)),
    }
    document = {
        "version": DOCUMENT_VERSION,
        "revision": 0,
        "lab": {key: lab_section[key] for key in LAB_FIELDS if lab_section.get(key) is not None},
        "addressing": {"point_to_point": addressing["point_to_point"]} if addressing.get("point_to_point") is not None else {},
        "networks": networks,
        "nodes": nodes,
    }
    capture_order = [network_id[name] for name in capture_names if isinstance(name, str) and name in network_id]
    if capture_order:
        document["capture_order"] = capture_order
    if any(document_extra.values()):
        document["extra"] = {key: value for key, value in document_extra.items() if value}
    document["layout"] = auto_layout(document)
    return document


def _first_difference(old: Any, new: Any, path: str = "") -> str | None:
    """The first place where two plain values differ, as a readable path."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in list(old) + [key for key in new if key not in old]:
            where = f"{path}.{key}" if path else str(key)
            if key not in new:
                return f"{where} (would be dropped)"
            if key not in old:
                return f"{where} (would be added)"
            found = _first_difference(old[key], new[key], where)
            if found:
                return found
        return None
    if isinstance(old, list) and isinstance(new, list):
        for index, (a, b) in enumerate(zip(old, new)):
            found = _first_difference(a, b, f"{path}[{index}]")
            if found:
                return found
        return None if len(old) == len(new) else f"{path} (length changes)"
    if old != new or type(old) is not type(new):
        return f"{path} ({old!r} would become {new!r})"
    return None


def open_config(config: Any) -> dict[str, Any]:
    """The document of a YAML configuration, guaranteed to write the same configuration back.

    The editor must never change a file just by opening and saving it, least of
    all hide its errors: if the round trip is not exact, NotRepresentable says
    where, and the file has to be fixed as text.
    """
    try:
        document = config_to_document(config)
        written, _ = document_to_config(document)
    except NotRepresentable:
        raise
    except (DocumentError, AttributeError, TypeError, KeyError, ValueError) as exc:
        raise NotRepresentable(f"the editor cannot read this file: {exc}") from exc
    original = json.loads(json.dumps(config, default=str))
    difference = _first_difference(original, json.loads(json.dumps(written, default=str)))
    if difference:
        raise NotRepresentable(f"the editor would change the file at {difference}")
    return document


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def auto_layout(document: dict[str, Any]) -> dict[str, Any]:
    """A readable first placement: routers in a row, LANs and switches above and below them,
    hosts beside their LAN or switch, or under the router they are cabled to."""
    x_step, router_y, hub_rows, host_gap = 300, 360, (120, 600), 150
    routers = [node for node in document["nodes"] if node.get("type") == "router"]
    switches = [node for node in document["nodes"] if node.get("type") == "switch"]
    hosts = [node for node in document["nodes"] if node.get("type", "host") == "host"]
    lans = [network for network in document["networks"] if network.get("kind", "lan") == "lan"]

    nodes: dict[str, dict[str, float]] = {}
    for index, router in enumerate(routers):
        nodes[router["id"]] = {"x": index * x_step, "y": router_y}

    # What hangs on each LAN (network id) and on each switch (node id).
    members: dict[str, list[dict[str, Any]]] = {network["id"]: [] for network in document["networks"]}
    members.update({switch["id"]: [] for switch in switches})
    for node in document["nodes"]:
        for port in node.get("ports", []):
            hub = port.get("network") or port.get("switch")
            if hub in members:
                members[hub].append(node)

    # LANs and switches share the rows above and below the routers.
    networks: dict[str, dict[str, float]] = {}
    hub_position: dict[str, dict[str, float]] = {}
    used_x: dict[float, list[float]] = {}
    hubs = [(lan["id"], networks) for lan in lans] + [(switch["id"], nodes) for switch in switches]
    for index, (hub, table) in enumerate(hubs):
        attached_routers = [nodes[node["id"]]["x"] for node in members[hub] if node.get("type") == "router" and node["id"] in nodes]
        x = sum(attached_routers) / len(attached_routers) if attached_routers else index * x_step
        y = hub_rows[index % 2]
        while any(abs(x - other) < 200 for other in used_x.get(y, [])):
            x += 220
        used_x.setdefault(y, []).append(x)
        table[hub] = hub_position[hub] = {"x": x, "y": y}

    def first_hub(host: dict[str, Any]) -> str | None:
        return next((hub for port in host.get("ports", [])
                     for hub in (port.get("network"), port.get("switch")) if hub in hub_position), None)

    loose = 0
    under_router: dict[str, int] = {}
    for host in hosts:
        hub = first_hub(host)
        if hub is None:
            # A host on a direct link: under the router at the other end of the cable.
            router = next(
                (other for port in host.get("ports", []) for other in members.get(port.get("network"), [])
                 if other["id"] != host["id"] and other["id"] in nodes and other.get("type") == "router"),
                None,
            )
            if router is not None:
                count = under_router.get(router["id"], 0)
                under_router[router["id"]] = count + 1
                anchor = nodes[router["id"]]
                nodes[host["id"]] = {"x": anchor["x"] + count * host_gap, "y": router_y + 220 + count * 40}
            else:
                nodes[host["id"]] = {"x": loose * 180, "y": 840}
                loose += 1
            continue
        siblings = [other for other in hosts if first_hub(other) == hub]
        position = siblings.index(host)
        offset = (position - (len(siblings) - 1) / 2) * host_gap
        anchor = hub_position[hub]
        direction = -1 if anchor["y"] < router_y else 1
        nodes[host["id"]] = {"x": anchor["x"] + offset, "y": anchor["y"] + direction * 150}
    return {"nodes": nodes, "networks": networks}


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def locate(path: tuple, ids: IdMap) -> dict[str, Any]:
    """The document element (and field) a generator path such as nodes.r1.interfaces[0].ip refers to."""
    if not path:
        return {"kind": "document"}
    head = path[0]
    if head == "lab":
        return {"kind": "lab", "field": path[1] if len(path) > 1 else None}
    if head == "nodes" and len(path) > 1:
        node_id = ids.nodes.get(path[1])
        if node_id is None:
            return {"kind": "document"}
        rest = path[2:]
        if rest[:1] in (("interfaces",), ("ports",)) and len(rest) > 1 and isinstance(rest[1], int):
            port_id = ids.ports.get((path[1], rest[1]))
            if port_id is not None:
                return {"kind": "port", "node": node_id, "id": port_id, "field": rest[2] if len(rest) > 2 else None}
        section = rest[0] if rest else None
        return {"kind": "node", "id": node_id, "field": section, "path": [str(part) for part in rest]}
    if head == "addressing":
        if len(path) > 2 and path[1] == "subnets" and path[2] in ids.networks:
            return {"kind": "network", "id": ids.networks[path[2]], "field": "subnet"}
        return {"kind": "addressing", "field": path[1] if len(path) > 1 else None}
    if head == "capture" and len(path) > 2 and isinstance(path[2], int) and path[2] < len(ids.capture):
        return {"kind": "network", "id": ids.capture[path[2]], "field": "capture"}
    return {"kind": "document"}


def project_file(workspace: Path, name: str) -> Path:
    """configs/<name>.yml, refusing names and links that could lead outside the workspace.

    The editor reads and writes regular files directly inside the workspace
    only: a symbolic link is refused rather than followed, so saving can never
    modify a file elsewhere.
    """
    if not isinstance(name, str) or not NAME_RE.match(name) or ".." in name:
        raise DocumentError(f"invalid project name: {name!r}")
    root = workspace.resolve()
    path = root / f"{name}.yml"
    if path.is_symlink():
        raise DocumentError(f"{path.name} is a symbolic link: the editor only uses regular files in {root}")
    if path.exists() and not path.is_file():
        raise DocumentError(f"{path.name} is not a regular file")
    if path.resolve().parent != root:
        raise DocumentError(f"{path.name} is outside the workspace")
    return path


def write_atomically(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` in one step: readers see the old or the new file, never half of it.

    The text goes to a temporary file in the same directory, which then replaces
    the destination with os.replace. The destination keeps its permissions.
    """
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
