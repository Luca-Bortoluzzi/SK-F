// The drawing: hosts and routers with one socket per interface, LANs (networks
// shared by several nodes) drawn as a compact bar, cables
// as straight lines that converge on the device they reach. A cable dropped on a socket
// uses that interface; dropped on a device it takes the first free interface (or
// a new one); between two devices it is a direct link, a network of its own.

import {
  Background,
  BackgroundVariant,
  BaseEdge,
  ConnectionMode,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  applyNodeChanges,
  useInternalNode,
  useReactFlow,
  useUpdateNodeInternals,
  type Connection,
  type Edge,
  type EdgeProps,
  type FinalConnectionState,
  type InternalNode,
  type Node,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import { memo, useCallback, useEffect, useMemo, useState, type DragEvent } from "react";

import { findNetwork, impliedSubnet, isFree, isSwitch, members, portLabel, switchCables, switchSubnet, type Endpoint } from "./document";
import { worst, type IssueIndex } from "./issues";
import type { Analysis, LabDocument, LabNode, Network, Point, Selection } from "./types";

// -- node and edge data ----------------------------------------------------------

interface SocketView {
  id: string;
  label: string;
  connected: boolean;
  state: "error" | "warning" | null;
}

type DeviceData = {
  node: LabNode;
  subnet?: { subnet: string; from: string | null } | null; // switches: subnet of their network
  sockets: SocketView[];
  state: "error" | "warning" | null;
  issueCount: number;
};

type LanData = {
  network: Network;
  implied: string | null;
  width: number;
  state: "error" | "warning" | null;
  memberCount: number;
};

type CableData = {
  toLan: boolean;
  offset?: number; // px, to draw parallel cables between the same two elements side by side
  sourceLabel: string;
  sourceAddress: string | null;
  sourceDerived: boolean;
  targetLabel?: string;
  targetAddress?: string | null;
  targetDerived?: boolean;
  state: "error" | "warning" | null;
};

type DeviceFlowNode = Node<DeviceData, "device">;
type LanFlowNode = Node<LanData, "lan">;
type FlowNode = DeviceFlowNode | LanFlowNode;
type CableEdge = Edge<CableData, "cable">;

export const LAN_HEIGHT = 30;

/** Width of a LAN drawing: it grows only a little with its links. */
export function lanWidth(links: number): number {
  return Math.min(300, 190 + Math.max(0, links - 2) * 15);
}

// -- glyphs ------------------------------------------------------------------------

export function RouterGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="14" fill="currentColor" />
      <g stroke="#fff" strokeWidth="2.2" strokeLinecap="round" fill="none">
        <path d="M9 12h8M14 9l3 3-3 3" />
        <path d="M23 20h-8M18 17l-3 3 3 3" />
      </g>
    </svg>
  );
}

export function HostGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="4" y="5" width="24" height="16" rx="2" fill="currentColor" />
      <rect x="7" y="8" width="18" height="10" rx="1" fill="#fff" opacity="0.9" />
      <path d="M12 26h8M16 21v5" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}

/** The usual switch symbol: a box with two pairs of opposite arrows. */
export function SwitchGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="2" y="7" width="28" height="18" rx="3" fill="currentColor" />
      <g stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill="none">
        <path d="M7 13h16M20 10.5l3 2.5-3 2.5" />
        <path d="M25 19H9M12 16.5L9 19l3 2.5" />
      </g>
    </svg>
  );
}

export function LanGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="2" y="13" width="28" height="7" rx="3.5" fill="currentColor" />
      <path d="M8 13V6M16 13V6M24 20v7" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}

// -- nodes ---------------------------------------------------------------------------

const DeviceNode = memo(function DeviceNode({ id, data, selected }: NodeProps<DeviceFlowNode>) {
  const updateNodeInternals = useUpdateNodeInternals();
  const socketKey = data.sockets.map((s) => s.id).join(",");
  useEffect(() => updateNodeInternals(id), [id, socketKey, updateNodeInternals]);
  const { node } = data;
  return (
    <div
      className={`device device-${node.type}${selected ? " is-selected" : ""}${data.state ? ` has-${data.state}` : ""}`}
      title={data.issueCount ? `${data.issueCount} problemi: vedi il pannello in basso` : undefined}
    >
      <Handle type="source" id="anchor" position={Position.Top} className="anchor" isConnectable={false} />
      <div className="device-head">
        <span className="device-glyph">
          {node.type === "router" ? <RouterGlyph /> : node.type === "switch" ? <SwitchGlyph /> : <HostGlyph />}
        </span>
        <span className="device-name">{node.name}</span>
        {data.issueCount > 0 && <span className={`badge badge-${data.state}`}>{data.issueCount}</span>}
      </div>
      {node.type === "switch" && (
        <div className="device-meta mono">
          {data.subnet ? (
            <span className={data.subnet.from ? "is-implied" : ""} title={data.subnet.from ? `Dichiarata su ${data.subnet.from}: stessa rete` : undefined}>
              {data.subnet.subnet}
            </span>
          ) : (
            "nessuna subnet"
          )}
          {node.stp === false ? ", senza STP" : ""}
        </div>
      )}
      <div className="sockets">
        {data.sockets.map((socket) => (
          <span
            key={socket.id}
            className={`socket${socket.connected ? " is-connected" : ""}${socket.state ? ` has-${socket.state}` : ""}`}
          >
            <Handle type="source" id={socket.id} position={Position.Bottom} className="socket-handle" />
            {socket.label}
          </span>
        ))}
        <span className="socket socket-new" title={node.type === "switch" ? "Trascina da qui per collegare un nodo a una nuova porta" : "Trascina da qui per collegare una nuova interfaccia"}>
          <Handle type="source" id="new" position={Position.Bottom} className="socket-handle" />+
        </span>
      </div>
    </div>
  );
});

const LanNode = memo(function LanNode({ data, selected }: NodeProps<LanFlowNode>) {
  const { network } = data;
  return (
    <div
      className={`lan${selected ? " is-selected" : ""}${data.state ? ` has-${data.state}` : ""}`}
      style={{ width: data.width }}
    >
      <Handle type="source" id="anchor" position={Position.Top} className="anchor" isConnectable={false} />
      <div className="lan-bar" style={{ height: LAN_HEIGHT }}>
        <span className="lan-name">{network.name}</span>
        <span className={`lan-subnet${network.subnet ? "" : " is-implied"}`}>
          {network.subnet || data.implied || "nessuna subnet"}
        </span>
        {network.capture && <span className="lan-capture" title="Catturata con Wireshark">cattura</span>}
        <span className="lan-plug" title="Trascina da qui per collegare un nodo">
          <Handle type="source" id="plug" position={Position.Right} className="socket-handle" />+
        </span>
      </div>
    </div>
  );
});

// -- cable edge -------------------------------------------------------------------------

function center(node: InternalNode): Point & { w: number; h: number } {
  const w = node.measured.width ?? 0;
  const h = node.measured.height ?? 0;
  return { x: node.internals.positionAbsolute.x + w / 2, y: node.internals.positionAbsolute.y + h / 2, w, h };
}

/** Where the line from the centre of a box towards `toward` leaves the box. */
function border(box: Point & { w: number; h: number }, toward: Point): Point {
  const dx = toward.x - box.x;
  const dy = toward.y - box.y;
  if (dx === 0 && dy === 0) return box;
  const scale = Math.min(Math.abs(box.w / 2 / (dx || 1e-9)), Math.abs(box.h / 2 / (dy || 1e-9)));
  return { x: box.x + dx * Math.min(scale, 1), y: box.y + dy * Math.min(scale, 1) };
}

function along(a: Point, b: Point, distance: number): Point {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const t = Math.min(distance / length, 0.45);
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

function AddressTag({ at, label, address, derived }: { at: Point; label: string; address: string | null; derived: boolean }) {
  return (
    <div className="cable-tag" style={{ transform: `translate(-50%, -50%) translate(${at.x}px, ${at.y}px)` }}>
      <span className="cable-port">{label}</span>
      {address && <span className={`cable-address${derived ? " is-derived" : ""}`}>{address}</span>}
    </div>
  );
}

const CableEdgeView = memo(function CableEdgeView({ id, source, target, data, selected }: EdgeProps<CableEdge>) {
  const from = useInternalNode(source);
  const to = useInternalNode(target);
  if (!from || !to || !data) return null;
  const a = center(from);
  const b = center(to);
  // Centre to centre, cut at the edge of each element: the links of a LAN
  // form a star around it. Parallel cables are shifted sideways.
  const shift = data.offset ?? 0;
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const nx = (-(b.y - a.y) / length) * shift;
  const ny = ((b.x - a.x) / length) * shift;
  const from2 = { ...a, x: a.x + nx, y: a.y + ny };
  const to2 = { ...b, x: b.x + nx, y: b.y + ny };
  const start = border(from2, to2);
  const end = border(to2, from2);
  const path = `M ${start.x},${start.y} L ${end.x},${end.y}`;
  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        interactionWidth={18}
        className={`cable${selected ? " is-selected" : ""}${data.state ? ` has-${data.state}` : ""}${data.toLan ? "" : " is-link"}`}
      />
      <EdgeLabelRenderer>
        <AddressTag at={along(start, end, 46)} label={data.sourceLabel} address={data.sourceAddress} derived={data.sourceDerived} />
        {!data.toLan && data.targetLabel && (
          <AddressTag
            at={along(end, start, 46)}
            label={data.targetLabel}
            address={data.targetAddress ?? null}
            derived={Boolean(data.targetDerived)}
          />
        )}
      </EdgeLabelRenderer>
    </>
  );
});

const nodeTypes = { device: DeviceNode, lan: LanNode };
const edgeTypes = { cable: CableEdgeView };

// -- building the flow from the document ------------------------------------------------

function address(doc: LabDocument, analysis: Analysis | null, nodeId: string, portId: string) {
  const port = doc.nodes.find((n) => n.id === nodeId)?.ports.find((p) => p.id === portId);
  if (!port) return { address: null, derived: false };
  if (port.ip && port.ip !== "auto") return { address: port.ip, derived: false };
  const derived = analysis?.derived.ports[portId];
  if (port.ip === "auto") return { address: derived ?? "auto", derived: true };
  return { address: null, derived: false };
}

function buildNodes(doc: LabDocument, selection: Selection, issues: IssueIndex): FlowNode[] {
  const devices: FlowNode[] = doc.nodes.map((node) => {
    const nodeIssues = issues.node.get(node.id);
    return {
      id: node.id,
      type: "device",
      position: doc.layout.nodes[node.id] ?? { x: 0, y: 0 },
      selected: selection?.kind === "node" && selection.id === node.id,
      data: {
        node,
        subnet: isSwitch(node) ? switchSubnet(doc, node.id) : undefined,
        sockets: node.ports.map((port, index) => ({
          id: port.id,
          label: portLabel(index),
          connected: !isFree(node, port),
          state: worst(issues.port.get(port.id)),
        })),
        state: worst(nodeIssues),
        issueCount: nodeIssues?.length ?? 0,
      },
    };
  });
  const lans: FlowNode[] = doc.networks
    .filter((network) => network.kind === "lan")
    .map((network) => {
      const count = members(doc, network.id).length;
      return {
        id: network.id,
        type: "lan",
        position: doc.layout.networks[network.id] ?? { x: 0, y: 0 },
        selected: selection?.kind === "network" && selection.id === network.id,
        data: { network, implied: impliedSubnet(doc, network.id), width: lanWidth(count), state: worst(issues.network.get(network.id)), memberCount: count },
      };
    });
  return [...lans, ...devices];
}

function buildEdges(doc: LabDocument, analysis: Analysis | null, selection: Selection, issues: IssueIndex): CableEdge[] {
  const edges: CableEdge[] = [];
  const isSelected = (edgeId: string, networkId: string) =>
    (selection?.kind === "edge" && selection.id === edgeId) || (selection?.kind === "network" && selection.id === networkId);
  for (const network of doc.networks) {
    const attached = members(doc, network.id);
    if (network.kind === "link" && attached.length === 2) {
      const [a, b] = attached;
      const first = address(doc, analysis, a.node.id, a.portId);
      const second = address(doc, analysis, b.node.id, b.portId);
      const id = `k:${network.id}`;
      edges.push({
        id,
        type: "cable",
        source: a.node.id,
        sourceHandle: "anchor",
        target: b.node.id,
        targetHandle: "anchor",
        selected: isSelected(id, network.id),
        data: {
          toLan: false,
          sourceLabel: portLabel(a.index),
          sourceAddress: first.address,
          sourceDerived: first.derived,
          targetLabel: portLabel(b.index),
          targetAddress: second.address,
          targetDerived: second.derived,
          state: worst([...(issues.port.get(a.portId) ?? []), ...(issues.port.get(b.portId) ?? []), ...(issues.network.get(network.id) ?? [])]),
        },
      });
    } else if (network.kind === "lan") {
      for (const member of attached) {
        const shown = address(doc, analysis, member.node.id, member.portId);
        const id = `p:${member.portId}`;
        edges.push({
          id,
          type: "cable",
          source: member.node.id,
          sourceHandle: "anchor",
          target: network.id,
          targetHandle: "anchor",
          selected: isSelected(id, ""),
          data: {
            toLan: true,
            sourceLabel: portLabel(member.index),
            sourceAddress: shown.address,
            sourceDerived: shown.derived,
            state: worst(issues.port.get(member.portId)),
          },
        });
      }
    }
  }
  // Cables to switches: from the node (its interface and address) to the switch port.
  for (const cable of switchCables(doc)) {
    const peerPort = cable.peer.ports[cable.peerIndex];
    const switchPort = cable.switchNode.ports[cable.switchIndex];
    const peerIsSwitch = isSwitch(cable.peer);
    const shown = peerIsSwitch ? { address: null, derived: false } : address(doc, analysis, cable.peer.id, peerPort.id);
    edges.push({
      id: cable.id,
      type: "cable",
      source: cable.peer.id,
      sourceHandle: "anchor",
      target: cable.switchNode.id,
      targetHandle: "anchor",
      selected: isSelected(cable.id, ""),
      data: {
        toLan: false,
        sourceLabel: portLabel(cable.peerIndex),
        sourceAddress: shown.address,
        sourceDerived: shown.derived,
        targetLabel: portLabel(cable.switchIndex),
        targetAddress: null,
        targetDerived: false,
        state: worst([...(issues.port.get(peerPort.id) ?? []), ...(issues.port.get(switchPort.id) ?? [])]),
      },
    });
  }
  // Cables between the same two elements: spread them so each one shows.
  const pairs = new Map<string, CableEdge[]>();
  for (const edge of edges) {
    const key = [edge.source, edge.target].sort().join("|");
    pairs.set(key, [...(pairs.get(key) ?? []), edge]);
  }
  for (const group of pairs.values()) {
    if (group.length < 2) continue;
    group.forEach((edge, index) => {
      const sign = edge.source < edge.target ? 1 : -1; // the same side whichever way the edge points
      edge.data = { ...edge.data!, offset: sign * (index - (group.length - 1) / 2) * 14 };
    });
  }
  return edges;
}

// -- the canvas -------------------------------------------------------------------------

export type CanvasSelection = Selection;

interface CanvasProps {
  doc: LabDocument;
  analysis: Analysis | null;
  issues: IssueIndex;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  onMove: (moved: { id: string; kind: "node" | "network"; position: Point }[]) => void;
  onConnect: (a: Endpoint, b: Endpoint) => void;
  onAdd: (kind: "host" | "router" | "switch" | "lan", at: Point) => void;
}

export function Canvas({ doc, analysis, issues, selection, onSelect, onMove, onConnect, onAdd }: CanvasProps) {
  const flow = useReactFlow();
  const [nodes, setNodes] = useState<FlowNode[]>([]);

  // Rebuild from the document, keeping the sizes React Flow measured.
  useEffect(() => {
    setNodes((previous) => {
      const measured = new Map(previous.map((node) => [node.id, node.measured]));
      return buildNodes(doc, selection, issues).map((node) => ({ ...node, measured: measured.get(node.id) }));
    });
  }, [doc, selection, issues]);

  const edges = useMemo(() => buildEdges(doc, analysis, selection, issues), [doc, analysis, selection, issues]);

  const onNodesChange = useCallback((changes: NodeChange<FlowNode>[]) => {
    // Positions while dragging and measured sizes; selection and removal are the editor's.
    const kept = changes.filter((change) => change.type === "position" || change.type === "dimensions");
    if (kept.length) setNodes((current) => applyNodeChanges(kept, current));
  }, []);

  const endpointOf = useCallback(
    (nodeId: string, handle: string | null): Endpoint | null => {
      if (findNetwork(doc, nodeId)) return { kind: "lan", network: nodeId };
      const node = doc.nodes.find((n) => n.id === nodeId);
      if (!node) return null;
      if (handle && handle !== "new" && handle !== "anchor") return { kind: "port", node: nodeId, port: handle };
      const free = node.ports.find((port) => isFree(node, port));
      return free ? { kind: "port", node: nodeId, port: free.id } : { kind: "new-port", node: nodeId };
    },
    [doc],
  );

  const handleConnect = useCallback(
    (connection: Connection) => {
      const from = endpointOf(connection.source, connection.sourceHandle ?? null);
      // Dropped on a socket of another device: "new" there means a new interface on that device.
      const to = connection.targetHandle === "new"
        ? ({ kind: "new-port", node: connection.target } as Endpoint)
        : endpointOf(connection.target, connection.targetHandle ?? null);
      if (from && to) onConnect(from, to);
    },
    [endpointOf, onConnect],
  );

  // A cable dropped on the body of a node rather than on a socket.
  const handleConnectEnd = useCallback(
    (event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
      if (state.isValid || !state.fromNode) return;
      const point = "changedTouches" in event ? event.changedTouches[0] : event;
      const element = document.elementFromPoint(point.clientX, point.clientY)?.closest(".react-flow__node");
      const targetId = element?.getAttribute("data-id");
      if (!targetId || targetId === state.fromNode.id) return;
      const from = endpointOf(state.fromNode.id, state.fromHandle?.id ?? null);
      const to = endpointOf(targetId, null);
      if (from && to) onConnect(from, to);
    },
    [endpointOf, onConnect],
  );

  const onDrop = useCallback(
    (event: DragEvent) => {
      const kind = event.dataTransfer.getData("application/x-skf");
      if (kind !== "host" && kind !== "router" && kind !== "switch" && kind !== "lan") return;
      event.preventDefault();
      const at = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
      onAdd(kind, { x: at.x - (kind === "lan" ? 110 : 50), y: at.y - 20 });
    },
    [flow, onAdd],
  );

  return (
    <ReactFlow<FlowNode, CableEdge>
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onNodesChange}
      onNodeClick={(_, node) => onSelect({ kind: node.type === "lan" ? "network" : "node", id: node.id })}
      onEdgeClick={(_, edge) => onSelect({ kind: "edge", id: edge.id })}
      onPaneClick={() => onSelect(null)}
      onNodeDragStop={(_, __, dragged) =>
        onMove(dragged.map((node) => ({ id: node.id, kind: node.type === "lan" ? "network" : "node", position: node.position })))
      }
      onConnect={handleConnect}
      onConnectEnd={handleConnectEnd}
      onDragOver={(event) => {
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDrop={onDrop}
      connectionMode={ConnectionMode.Loose}
      connectionRadius={28}
      connectionLineStyle={{ stroke: "var(--cable)", strokeWidth: 2, strokeDasharray: "6 4" }}
      deleteKeyCode={null}
      selectionKeyCode={null}
      multiSelectionKeyCode={null}
      minZoom={0.25}
      maxZoom={2}
      proOptions={{ hideAttribution: true }}
    >
      <Background variant={BackgroundVariant.Dots} gap={22} size={1.4} color="var(--grid)" />
      <Controls showInteractive={false} position="bottom-left" />
      <MiniMap
        pannable
        zoomable
        position="bottom-right"
        nodeColor={(node) => {
          if (node.type === "lan") return "var(--amber)";
          const type = (node as DeviceFlowNode).data.node.type;
          return type === "router" ? "var(--router)" : type === "switch" ? "var(--switch)" : "var(--host)";
        }}
        maskColor="rgba(233, 237, 240, 0.7)"
      />
    </ReactFlow>
  );
}
