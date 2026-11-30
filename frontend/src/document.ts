// Operations on the editor document. They work on a copy (see `edit` in the
// history below) and never decide what is valid: that is the SK-F generator's job.
// They only keep the document well formed: no dangling references, a direct
// link always joins exactly two ports.

import type { LabDocument, LabNode, Network, NodeType, Point, Port } from "./types";

export function newId(prefix: string): string {
  const random = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID().replace(/-/g, "").slice(0, 10)
    : Math.random().toString(36).slice(2, 12);
  return `${prefix}${random}`;
}

export function emptyDocument(name = "nuovo_lab"): LabDocument {
  return {
    version: 1,
    revision: 0,
    lab: { name, description: "" },
    addressing: {},
    networks: [],
    nodes: [],
    layout: { nodes: {}, networks: {} },
  };
}

function takenNames(doc: LabDocument): Set<string> {
  return new Set([...doc.nodes.map((n) => n.name), ...doc.networks.map((n) => n.name)]);
}

/** The first free name prefix1, prefix2, ... among nodes and networks. */
export function freeName(doc: LabDocument, prefix: string): string {
  const taken = takenNames(doc);
  for (let index = 1; ; index += 1) {
    const name = `${prefix}${index}`;
    if (!taken.has(name)) return name;
  }
}

export function portLabel(index: number): string {
  return `eth${index}`;
}

/** A routing reference to a name the lab does not have ("?<name>"). */
export function isMissing(ref: string): boolean {
  return ref.startsWith("?") && ref.length > 1;
}

export function findNode(doc: LabDocument, id: string): LabNode | undefined {
  return doc.nodes.find((node) => node.id === id);
}

export function findNetwork(doc: LabDocument, id: string): Network | undefined {
  return doc.networks.find((network) => network.id === id);
}

/** Ports attached to a network, with their node and interface index. */
export function members(doc: LabDocument, networkId: string) {
  const found: { node: LabNode; index: number; portId: string }[] = [];
  for (const node of doc.nodes) {
    node.ports.forEach((port, index) => {
      if (port.network && port.network === networkId) found.push({ node, index, portId: port.id });
    });
  }
  return found;
}

/** The subnet of the first explicit address on a network ("10.0.1.7/24" -> "10.0.1.0/24"), as SK-F derives it. */
export function impliedSubnet(doc: LabDocument, networkId: string): string | null {
  for (const node of doc.nodes) {
    for (const port of node.ports) {
      if (port.network !== networkId || !port.ip || port.ip === "auto") continue;
      const match = port.ip.match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)\/(\d+)$/);
      if (!match) continue;
      const prefix = Number(match[5]);
      if (prefix > 32 || match.slice(1, 5).some((part) => Number(part) > 255)) continue;
      const address = match.slice(1, 5).reduce((value, part) => value * 256 + Number(part), 0);
      const mask = prefix === 0 ? 0 : 2 ** 32 - 2 ** (32 - prefix);
      const network = Math.floor(address / 2 ** (32 - prefix)) * 2 ** (32 - prefix) & mask;
      const base = (network >>> 0).toString(2).padStart(32, "0");
      const octets = [0, 8, 16, 24].map((start) => parseInt(base.slice(start, start + 8), 2));
      return `${octets.join(".")}/${prefix}`;
    }
  }
  return null;
}

// -- edits (mutate the copy they are given) ------------------------------------

export function addNode(doc: LabDocument, id: string, type: NodeType, at: Point): void {
  const name = freeName(doc, type === "router" ? "r" : type === "switch" ? "sw" : "pc");
  doc.nodes.push(type === "switch" ? { id, name, type, ports: [], subnet: freeSubnet(doc) } : { id, name, type, ports: [] });
  doc.layout.nodes[id] = { x: Math.round(at.x), y: Math.round(at.y) };
}

/** A /24 of 10.0.0.0/16 no LAN or switch declares, for a new one (the user can change it). */
export function freeSubnet(doc: LabDocument): string | null {
  const declared = [...doc.networks.map((network) => network.subnet), ...doc.nodes.map((node) => node.subnet)];
  const used = new Set(declared.map((subnet) => subnet?.match(/^10\.0\.(\d+)\./)?.[1]).filter(Boolean));
  for (let third = 1; third < 255; third += 1) if (!used.has(String(third))) return `10.0.${third}.0/24`;
  return null;
}

export function addLan(doc: LabDocument, id: string, at: Point): void {
  const name = freeName(doc, "lan");
  doc.networks.push({ id, name, kind: "lan", subnet: freeSubnet(doc), capture: false });
  doc.layout.networks[id] = { x: Math.round(at.x), y: Math.round(at.y) };
}

export function isSwitch(node: LabNode | undefined): boolean {
  return node?.type === "switch";
}

/** A port with no cable: a switch port without connect, an interface without network or switch. */
export function isFree(node: LabNode, port: Port): boolean {
  return isSwitch(node) ? !port.connect : !port.network && !port.switch;
}

/**
 * A cable to a switch, paired as SK-F pairs them: the k-th port of the switch that
 * connects a node goes with the k-th interface of that node on the switch (or with
 * the k-th port of the other switch that connects back).
 */
export interface SwitchCable {
  id: string; // edge id: "w:<switch port id>"
  switchNode: LabNode;
  switchIndex: number;
  peer: LabNode;
  peerIndex: number;
}

export function switchCables(doc: LabDocument): SwitchCable[] {
  const order = new Map(doc.nodes.map((node, index) => [node.id, index]));
  const cables: SwitchCable[] = [];
  for (const node of doc.nodes) {
    if (!isSwitch(node)) continue;
    const byPeer = new Map<string, number[]>();
    node.ports.forEach((port, index) => {
      if (port.connect && port.connect !== node.id) byPeer.set(port.connect, [...(byPeer.get(port.connect) ?? []), index]);
    });
    for (const [peerId, indexes] of byPeer) {
      const peer = findNode(doc, peerId);
      if (!peer) continue;
      if (isSwitch(peer) && (order.get(peer.id) ?? 0) < (order.get(node.id) ?? 0)) continue; // listed from the other side
      const back: number[] = [];
      peer.ports.forEach((port, index) => {
        if (isSwitch(peer) ? port.connect === node.id : port.switch === node.id) back.push(index);
      });
      for (let k = 0; k < Math.min(indexes.length, back.length); k += 1) {
        cables.push({ id: `w:${node.ports[indexes[k]].id}`, switchNode: node, switchIndex: indexes[k], peer, peerIndex: back[k] });
      }
    }
  }
  return cables;
}

/** The switches cabled together with this one (it included): together they make one network. */
export function switchGroup(doc: LabDocument, switchId: string): LabNode[] {
  const group = new Map<string, LabNode>();
  const queue = [switchId];
  while (queue.length) {
    const node = findNode(doc, queue.pop()!);
    if (!node || !isSwitch(node) || group.has(node.id)) continue;
    group.set(node.id, node);
    for (const port of node.ports) if (port.connect) queue.push(port.connect);
    for (const other of doc.nodes) if (isSwitch(other) && other.ports.some((port) => port.connect === node.id)) queue.push(other.id);
  }
  return [...group.values()];
}

/** The subnet of a switch's network: its own, or the one declared on another switch of its group. */
export function switchSubnet(doc: LabDocument, switchId: string): { subnet: string; from: string | null } | null {
  const own = findNode(doc, switchId);
  if (own?.subnet) return { subnet: own.subnet, from: null };
  const other = switchGroup(doc, switchId).find((node) => node.subnet);
  return other?.subnet ? { subnet: other.subnet, from: other.name } : null;
}

/** Remove one cable to a switch: the switch port goes, the other end is freed (or goes, on a switch). */
function cutSwitchCable(doc: LabDocument, cable: SwitchCable): void {
  const switchPortId = cable.switchNode.ports[cable.switchIndex].id;
  const peerPortId = cable.peer.ports[cable.peerIndex].id;
  const switchNode = findNode(doc, cable.switchNode.id)!;
  const peer = findNode(doc, cable.peer.id)!;
  switchNode.ports = switchNode.ports.filter((port) => port.id !== switchPortId);
  if (isSwitch(peer)) peer.ports = peer.ports.filter((port) => port.id !== peerPortId);
  else {
    const port = peer.ports.find((item) => item.id === peerPortId);
    if (port) port.switch = null;
  }
}

/** Cable an interface to a network, to a switch ("sw:<id>"), or to nothing (""), from the node's form. */
export function setPortLink(doc: LabDocument, nodeId: string, portId: string, target: string, newPortId: string): void {
  const node = findNode(doc, nodeId);
  const port = node?.ports.find((item) => item.id === portId);
  if (!node || !port) return;
  const cable = switchCables(doc).find((item) => item.peer.id === nodeId && item.peer.ports[item.peerIndex].id === portId);
  if (cable) cutSwitchCable(doc, cable);
  port.network = null;
  port.switch = null;
  if (target.startsWith("sw:")) {
    const switchNode = findNode(doc, target.slice(3));
    if (!switchNode) return;
    port.switch = switchNode.id;
    switchNode.ports.push({ id: newPortId, connect: nodeId });
  } else if (target) {
    port.network = target;
  }
}

export type Endpoint =
  | { kind: "lan"; network: string }
  | { kind: "port"; node: string; port: string }
  | { kind: "new-port"; node: string };

/** Connect two endpoints. Returns a message when the connection makes no sense. */
export function connect(doc: LabDocument, a: Endpoint, b: Endpoint, ids: { port: string[]; link: string }): string | null {
  if (a.kind === "lan" && b.kind === "lan") return "Due LAN non si collegano tra loro: serve un router in mezzo.";
  if (a.kind !== "lan" && b.kind !== "lan" && a.node === b.node) return "Un nodo non si collega a sé stesso.";
  const switchEnd = [a, b].some((end) => end.kind !== "lan" && isSwitch(findNode(doc, end.node)));
  if (switchEnd && (a.kind === "lan" || b.kind === "lan")) {
    return "Uno switch si collega con un cavo a host, router o altri switch, non a una LAN.";
  }

  let nextPortId = 0;
  const resolve = (end: Endpoint): { node: LabNode; portId: string } | { network: string } | string => {
    if (end.kind === "lan") return { network: end.network };
    const node = findNode(doc, end.node);
    if (!node) return "Nodo sconosciuto.";
    if (end.kind === "new-port") {
      const portId = ids.port[nextPortId++];
      node.ports.push(isSwitch(node) ? { id: portId, connect: null } : { id: portId, network: null, ip: "auto" });
      return { node, portId };
    }
    const port = node.ports.find((p) => p.id === end.port);
    if (!port) return "Interfaccia sconosciuta.";
    if (!isFree(node, port)) {
      return `${node.name}:${portLabel(node.ports.indexOf(port))} è già collegata: scollegala o usa una nuova porta.`;
    }
    return { node, portId: port.id };
  };

  const first = resolve(a);
  if (typeof first === "string") return first;
  const second = resolve(b);
  if (typeof second === "string") return second;

  const attach = (end: { node: LabNode; portId: string }, network: string) => {
    const port = end.node.ports.find((p) => p.id === end.portId)!;
    port.network = network;
  };
  const portOf = (end: { node: LabNode; portId: string }) => end.node.ports.find((p) => p.id === end.portId)!;

  if ("node" in first && "node" in second && (isSwitch(first.node) || isSwitch(second.node))) {
    // A cable to a switch: the switch port connects the node at the other end.
    for (const [own, other] of [[first, second], [second, first]] as const) {
      if (isSwitch(own.node)) portOf(own).connect = other.node.id;
      else portOf(own).switch = other.node.id;
    }
  } else if ("network" in first && "node" in second) attach(second, first.network);
  else if ("network" in second && "node" in first) attach(first, second.network);
  else if ("node" in first && "node" in second) {
    // A cable between two devices: a point-to-point network of its own.
    const name = uniqueLinkName(doc, first.node.name, second.node.name);
    doc.networks.push({ id: ids.link, name, kind: "link", subnet: null, capture: false });
    attach(first, ids.link);
    attach(second, ids.link);
  }
  return null;
}

function uniqueLinkName(doc: LabDocument, a: string, b: string): string {
  const taken = takenNames(doc);
  const base = `${a}_${b}`.replace(/[^A-Za-z0-9_.-]/g, "_");
  if (!taken.has(base)) return base;
  for (let index = 2; ; index += 1) if (!taken.has(`${base}_${index}`)) return `${base}_${index}`;
}

/** Edge ids: "p:<port id>" for a port on a LAN, "k:<network id>" for a direct link, "w:<switch port id>" for a cable to a switch. */
export function removeEdge(doc: LabDocument, edgeId: string): void {
  if (edgeId.startsWith("w:")) {
    const cable = switchCables(doc).find((item) => item.id === edgeId);
    if (cable) cutSwitchCable(doc, cable);
  } else if (edgeId.startsWith("p:")) {
    const portId = edgeId.slice(2);
    for (const node of doc.nodes) for (const port of node.ports) if (port.id === portId) port.network = null;
  } else if (edgeId.startsWith("k:")) {
    removeNetwork(doc, edgeId.slice(2));
  }
}

export function removeNode(doc: LabDocument, nodeId: string): void {
  doc.nodes = doc.nodes.filter((node) => node.id !== nodeId);
  delete doc.layout.nodes[nodeId];
}

export function removeNetwork(doc: LabDocument, networkId: string): void {
  doc.networks = doc.networks.filter((network) => network.id !== networkId);
  delete doc.layout.networks[networkId];
  for (const node of doc.nodes) for (const port of node.ports) if (port.network === networkId) port.network = null;
}

export function removePort(doc: LabDocument, nodeId: string, portId: string): void {
  // A port cabled to a switch takes its cable with it.
  const cable = switchCables(doc).find(
    (item) =>
      (item.switchNode.id === nodeId && item.switchNode.ports[item.switchIndex].id === portId) ||
      (item.peer.id === nodeId && item.peer.ports[item.peerIndex].id === portId),
  );
  if (cable) cutSwitchCable(doc, cable);
  const node = findNode(doc, nodeId);
  if (node) node.ports = node.ports.filter((port) => port.id !== portId);
}

export function movePort(doc: LabDocument, nodeId: string, portId: string, step: -1 | 1): void {
  const node = findNode(doc, nodeId);
  if (!node) return;
  const index = node.ports.findIndex((port) => port.id === portId);
  const target = index + step;
  if (index < 0 || target < 0 || target >= node.ports.length) return;
  [node.ports[index], node.ports[target]] = [node.ports[target], node.ports[index]];
}

/**
 * Keep the document well formed after any edit: a direct link with fewer than two
 * ports disappears, one with more becomes a LAN; references to removed elements go.
 */
export function normalize(doc: LabDocument): void {
  for (const network of [...doc.networks]) {
    if (network.kind !== "link") continue;
    const attached = members(doc, network.id);
    if (attached.length < 2) {
      removeNetwork(doc, network.id);
    } else if (attached.length > 2) {
      network.kind = "lan";
      const points = attached.map((m) => doc.layout.nodes[m.node.id]).filter(Boolean);
      const x = points.reduce((sum, p) => sum + p.x, 0) / Math.max(points.length, 1);
      const y = points.reduce((sum, p) => sum + p.y, 0) / Math.max(points.length, 1);
      doc.layout.networks[network.id] = { x: Math.round(x), y: Math.round(y) - 80 };
    }
  }
  // References to elements deleted here go; "?<name>" references (names missing
  // from the file) stay, so the generator keeps reporting them.
  const networkIds = new Set(doc.networks.map((n) => n.id));
  const nodeIds = new Set(doc.nodes.map((n) => n.id));
  const switchIds = new Set(doc.nodes.filter(isSwitch).map((n) => n.id));
  // A switch is also the name of its network: routing may refer to it.
  const keepNetwork = (id: string) => networkIds.has(id) || switchIds.has(id) || isMissing(id);
  const keepNode = (id: string) => nodeIds.has(id) || isMissing(id);
  for (const node of doc.nodes) {
    for (const port of node.ports) if (port.network && !networkIds.has(port.network)) port.network = null;
    // Cables to a node or switch that is gone.
    if (isSwitch(node)) node.ports = node.ports.filter((port) => !port.connect || isMissing(port.connect) || (nodeIds.has(port.connect) && port.connect !== node.id));
    else for (const port of node.ports) if (port.switch && !isMissing(port.switch) && !switchIds.has(port.switch)) port.switch = null;
    if (node.ospf) for (const area of node.ospf.areas) area.networks = area.networks.filter(keepNetwork);
    if (node.rip) node.rip.networks = node.rip.networks.filter(keepNetwork);
    if (node.bgp) {
      node.bgp.networks = node.bgp.networks.filter(keepNetwork);
      node.bgp.neighbors = node.bgp.neighbors.filter(keepNode);
    }
  }
  for (const id of Object.keys(doc.layout.nodes)) if (!nodeIds.has(id)) delete doc.layout.nodes[id];
  for (const id of Object.keys(doc.layout.networks)) if (!networkIds.has(id)) delete doc.layout.networks[id];
}

// -- history ---------------------------------------------------------------------

const HISTORY_LIMIT = 200;

export interface History {
  past: LabDocument[];
  present: LabDocument;
  future: LabDocument[];
  /** Consecutive edits with the same key (typing in one field) are one undo step. */
  group: string | null;
}

export type HistoryAction =
  | { type: "edit"; change: (doc: LabDocument) => void; group?: string }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "reset"; doc: LabDocument };

export function startHistory(doc: LabDocument): History {
  return { past: [], present: doc, future: [], group: null };
}

export function historyReducer(state: History, action: HistoryAction): History {
  switch (action.type) {
    case "edit": {
      const next = structuredClone(state.present);
      action.change(next);
      normalize(next);
      next.revision = state.present.revision + 1;
      const sameGroup = action.group !== undefined && action.group === state.group;
      return {
        past: sameGroup ? state.past : [...state.past, state.present].slice(-HISTORY_LIMIT),
        present: next,
        future: [],
        group: action.group ?? null,
      };
    }
    case "undo": {
      if (!state.past.length) return state;
      const previous = state.past[state.past.length - 1];
      return {
        past: state.past.slice(0, -1),
        present: { ...previous, revision: state.present.revision + 1 },
        future: [state.present, ...state.future],
        group: null,
      };
    }
    case "redo": {
      if (!state.future.length) return state;
      const [next, ...rest] = state.future;
      return {
        past: [...state.past, state.present],
        present: { ...next, revision: state.present.revision + 1 },
        future: rest,
        group: null,
      };
    }
    case "reset":
      return startHistory(action.doc);
  }
}

/** The document without what does not count as a change (for the "unsaved" mark). */
export function fingerprint(doc: LabDocument): string {
  const { revision: _revision, ...rest } = doc;
  return JSON.stringify(rest);
}
