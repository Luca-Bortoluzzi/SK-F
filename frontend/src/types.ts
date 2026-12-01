// The editor document (version 1). It mirrors skf/web/project.py: elements have
// stable ids, and routing sections refer to ids, so a rename never breaks a reference.

export type NodeType = "host" | "router" | "switch";
export type NetworkKind = "lan" | "link";

// On a host or router, a port is an interface: cabled to a network (LAN or direct
// link) or to a switch. On a switch, a port is cabled to one node (connect).
export interface Port {
  id: string;
  extra?: Extra;
  network?: string | null; // network id
  switch?: string | null; // node id of the switch the interface is cabled to
  connect?: string | null; // switch ports: node id at the other end of the cable
  ip?: string | null; // "10.0.1.1/24", "auto" or null (connected, not configured)
}

export interface Route {
  to: string;
  via: string;
}

// Keys the editor does not model, kept as they were read and written back unchanged.
export type Extra = Record<string, unknown>;

// A routing reference is an element id, or "?<name>" for a name the lab does not
// have: kept so the generator still reports it.
export interface OspfArea {
  id: string | number | null;
  type: string | null; // null: not written (normal)
  extra?: Extra;
  networks: string[]; // network ids
}

export interface BgpPeer {
  ip: string;
  asn: number | string;
  description?: string;
}

export interface LabNode {
  id: string;
  name: string;
  type: NodeType;
  explicit_type?: boolean; // the file says "type: host": keep writing it
  stp?: boolean; // switches: spanning tree (default true)
  subnet?: string | null; // switches: subnet of the switch's network (addressing.subnets.<switch>)
  extra?: Extra;
  ports: Port[];
  image?: string;
  gateway?: string;
  routes?: Route[];
  files?: string;
  startup?: string[];
  roles?: string[];
  kathara?: Record<string, unknown>;
  frr_config?: string;
  ospf?: { router_id: string | null; areas: OspfArea[]; extra?: Extra };
  rip?: { networks: string[]; extra?: Extra };
  bgp?: {
    asn: number | string | null;
    router_id: string | null;
    neighbors: string[]; // node ids
    peers: BgpPeer[];
    networks: string[]; // network ids
    extra?: Extra;
  };
}

export interface Network {
  id: string;
  name: string;
  kind: NetworkKind;
  subnet: string | null;
  capture: boolean;
}

export interface Point {
  x: number;
  y: number;
}

export interface Layout {
  nodes: Record<string, Point>;
  networks: Record<string, Point>;
  viewport?: { x: number; y: number; zoom: number };
}

export interface LabInfo {
  name?: string;
  description?: string;
  version?: string;
  author?: string;
  email?: string;
  web?: string;
}

export interface LabDocument {
  version: 1;
  revision: number;
  lab: LabInfo;
  addressing: { point_to_point?: string | null };
  networks: Network[];
  nodes: LabNode[];
  capture_order?: string[]; // order of capture.networks in the file
  extra?: { top?: Extra; lab?: Extra; addressing?: Extra; capture?: Extra };
  layout: Layout;
}

// -- API answers ---------------------------------------------------------------

export type TargetKind = "document" | "lab" | "node" | "port" | "network" | "addressing";

export interface Target {
  kind: TargetKind;
  id?: string;
  node?: string; // for ports: the node id
  field?: string | null;
  path?: string[];
}

export interface Issue {
  severity: "error" | "warning";
  message: string;
  path: string;
  line: number | null;
  target: Target;
}

export interface Analysis {
  revision: number;
  valid: boolean;
  yaml: string;
  issues: Issue[];
  derived: {
    ports: Record<string, string>; // port id -> address SKaF assigned
    gateways: Record<string, { ip: string; derived: boolean }>; // node id -> gateway
  };
}

export interface Schema {
  node_types: NodeType[];
  area_types: string[];
  images: Record<string, string>;
  name_pattern: string | null;
  sections: Record<string, Record<string, { description: string; required: boolean }>>;
}

export interface ProjectEntry {
  name: string;
  lab: string | null;
}

export type Selection =
  | { kind: "node"; id: string }
  | { kind: "network"; id: string }
  | { kind: "edge"; id: string } // "p:<port id>" (port on a LAN) or "k:<network id>" (direct link)
  | null;
