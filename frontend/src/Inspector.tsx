// The side panel: what is selected, as a form. Every change goes through `edit`,
// so it can be undone; typing in one field is a single undo step.

import { useId, type ReactNode } from "react";

import {
  findNetwork,
  findNode,
  impliedSubnet,
  isSwitch,
  members,
  movePort,
  newId,
  portLabel,
  removeEdge,
  removeNetwork,
  removeNode,
  removePort,
  setPortLink,
  switchCables,
  switchGroup,
  switchSubnet,
} from "./document";
import { onField, type IssueIndex } from "./issues";
import type { Analysis, Issue, LabDocument, LabNode, Network, Schema, Selection } from "./types";

export type Edit = (change: (doc: LabDocument) => void, group?: string) => void;

const ROLES = ["client", "server", "proxy", "attacker", "zombie"];

// -- small form pieces -----------------------------------------------------------

function Problems({ issues }: { issues: Issue[] }) {
  if (!issues.length) return null;
  return (
    <ul className="field-problems">
      {issues.map((issue, index) => (
        <li key={index} className={`problem-${issue.severity}`}>
          {issue.message}
        </li>
      ))}
    </ul>
  );
}

interface TextFieldProps {
  label: string;
  value: string | null | undefined;
  onChange: (value: string) => void;
  placeholder?: string;
  issues?: Issue[];
  mono?: boolean;
  hint?: ReactNode;
  multiline?: boolean;
}

function TextField({ label, value, onChange, placeholder, issues = [], mono, hint, multiline }: TextFieldProps) {
  const id = useId();
  const className = `input${mono ? " mono" : ""}${issues.length ? ` has-${issues.some((i) => i.severity === "error") ? "error" : "warning"}` : ""}`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {multiline ? (
        <textarea id={id} className={className} value={value ?? ""} placeholder={placeholder} rows={4} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input id={id} className={className} value={value ?? ""} placeholder={placeholder} spellCheck={false} onChange={(e) => onChange(e.target.value)} />
      )}
      {hint && <p className="field-hint">{hint}</p>}
      <Problems issues={issues} />
    </div>
  );
}

function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="panel-section">
      <header>
        <h3>{title}</h3>
        {aside}
      </header>
      {children}
    </section>
  );
}

function optional(value: string): string | undefined {
  return value.trim() === "" ? undefined : value;
}

// -- lab ------------------------------------------------------------------------------

function LabPanel({ doc, edit, issues }: { doc: LabDocument; edit: Edit; issues: IssueIndex }) {
  const labIssues = issues.lab;
  const field = (key: keyof LabDocument["lab"], label: string, placeholder?: string) => (
    <TextField
      label={label}
      value={doc.lab[key]}
      placeholder={placeholder}
      issues={labIssues.filter((issue) => issue.target.kind === "lab" && issue.target.field === key)}
      onChange={(value) => edit((d) => void (d.lab[key] = value), `lab.${key}`)}
    />
  );
  const general = labIssues.filter((issue) => issue.target.kind === "document");
  return (
    <div className="panel">
      <h2 className="panel-title">Laboratorio</h2>
      {doc.nodes.length === 0 && (
        <p className="panel-intro">
          Trascina un router, un host, uno switch o una LAN dalla colonna a sinistra. Collega i nodi trascinando un cavo dalle
          loro interfacce (<span className="mono">eth0</span>, <span className="mono">+</span>) fino a uno switch, a una LAN o a un
          altro nodo.
        </p>
      )}
      <Section title="Dati del lab">
        {field("name", "Nome", "nome usato per la cartella labs/")}
        {field("description", "Descrizione")}
        <div className="field-row">
          {field("version", "Versione")}
          {field("author", "Autore")}
        </div>
        {field("email", "Email")}
        {field("web", "Sito")}
      </Section>
      <Section title="Indirizzi">
        <TextField
          label="Pool dei collegamenti diretti"
          mono
          value={doc.addressing.point_to_point}
          placeholder="10.255.0.0/24"
          hint="Le interfacce in auto dei collegamenti diretti senza subnet prendono una /30 da qui."
          issues={labIssues.filter((issue) => issue.target.kind === "addressing")}
          onChange={(value) => edit((d) => void (d.addressing.point_to_point = optional(value) ?? null), "addressing.pool")}
        />
      </Section>
      {doc.networks.length > 0 && (
        <Section title="Cattura con Wireshark">
          <div className="checks">
            {doc.networks.map((network) => (
              <label key={network.id} className="check">
                <input
                  type="checkbox"
                  checked={network.capture}
                  onChange={(e) => edit((d) => void (findNetwork(d, network.id)!.capture = e.target.checked))}
                />
                <span className="mono">{network.name}</span>
              </label>
            ))}
          </div>
        </Section>
      )}
      {general.length > 0 && (
        <Section title="Problemi generali">
          <Problems issues={general} />
        </Section>
      )}
    </div>
  );
}

// -- node -------------------------------------------------------------------------------

function IpEditor({ value, onChange, derived, issues, label }: {
  value: string | null;
  onChange: (value: string | null) => void;
  derived?: string;
  issues: Issue[];
  label: string;
}) {
  const mode = value === "auto" ? "auto" : value === null ? "none" : "manual";
  // "manuale" with nothing written leaves the interface without an address.
  const empty = mode === "manual" && !(value ?? "").trim();
  return (
    <>
    <div className="ip-editor">
      <select
        aria-label={`Indirizzo di ${label}`}
        className="input"
        value={mode}
        onChange={(e) => onChange(e.target.value === "auto" ? "auto" : e.target.value === "none" ? null : derived ?? "")}
      >
        <option value="auto">auto</option>
        <option value="manual">manuale</option>
        <option value="none">nessuno</option>
      </select>
      {mode === "manual" ? (
        <input
          aria-label={`Indirizzo e prefisso di ${label}`}
          className={`input mono${issues.length || empty ? " has-error" : ""}`}
          value={value ?? ""}
          placeholder="es. 10.0.1.10/24"
          spellCheck={false}
          autoFocus={empty}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <span className="ip-derived mono">{mode === "auto" ? derived ?? "da assegnare" : "non configurata"}</span>
      )}
    </div>
    {empty && (
      <ul className="field-problems">
        <li className="problem-error">Scrivi indirizzo e prefisso: così com'è l'interfaccia non riceve nessun IP.</li>
      </ul>
    )}
    </>
  );
}

function routingSummary(node: LabNode, doc: LabDocument): string[] {
  const name = (id: string) =>
    findNetwork(doc, id)?.name ?? findNode(doc, id)?.name ?? `${id.replace(/^\?/, "")} (non esiste)`;
  const lines: string[] = [];
  if (node.ospf) {
    lines.push(`OSPF, router ID ${node.ospf.router_id ?? "?"}`);
    for (const area of node.ospf.areas) {
      const kind = area.type && area.type !== "normal" ? ` (${area.type})` : "";
      lines.push(`  area ${area.id}${kind}: ${area.networks.map(name).join(", ")}`);
    }
  }
  if (node.rip) lines.push(`RIP su ${node.rip.networks.map(name).join(", ")}`);
  if (node.bgp) {
    const bgp = node.bgp;
    lines.push(`BGP, AS ${bgp.asn ?? "?"}, router ID ${bgp.router_id ?? "?"}`);
    if (bgp.neighbors.length) lines.push(`  vicini: ${bgp.neighbors.map((id) => findNode(doc, id)?.name ?? `${id.replace(/^\?/, "")} (non esiste)`).join(", ")}`);
    for (const peer of bgp.peers) lines.push(`  peer ${peer.ip} AS ${peer.asn}`);
    if (bgp.networks.length) lines.push(`  annuncia: ${bgp.networks.map(name).join(", ")}`);
  }
  if (node.frr_config) lines.push(`frr.conf scritto a mano: ${node.frr_config}`);
  return lines;
}

function NodePanel({ node, doc, edit, analysis, issues, schema, onSelect }: {
  node: LabNode;
  doc: LabDocument;
  edit: Edit;
  analysis: Analysis | null;
  issues: IssueIndex;
  schema: Schema | null;
  onSelect: (selection: Selection) => void;
}) {
  const nodeIssues = issues.node.get(node.id) ?? [];
  const own = nodeIssues.filter((issue) => issue.target.kind === "node");
  const change = (mutate: (n: LabNode) => void, group?: string) =>
    edit((d) => {
      const target = findNode(d, node.id);
      if (target) mutate(target);
    }, group);
  const gateway = analysis?.derived.gateways[node.id];
  const routing = routingSummary(node, doc);
  const routes = node.routes ?? [];
  const handled = new Set(["name", "type", "image", "interfaces", "gateway", "routes", "roles", "files", "startup"]);
  const otherIssues = own.filter((issue) => !handled.has(issue.target.field ?? ""));

  return (
    <div className="panel">
      <h2 className="panel-title">
        {node.type === "router" ? "Router" : "Host"} <span className="mono">{node.name}</span>
      </h2>
      <Section title="Generale">
        <TextField label="Nome" value={node.name} issues={onField(own, "name")} onChange={(v) => change((n) => void (n.name = v), `${node.id}.name`)} />
        <div className="field">
          <label htmlFor={`type-${node.id}`}>Tipo</label>
          <select
            id={`type-${node.id}`}
            className="input"
            value={node.type}
            onChange={(e) => change((n) => void (n.type = e.target.value as LabNode["type"]))}
          >
            <option value="host">host</option>
            <option value="router">router</option>
          </select>
          <Problems issues={onField(own, "type")} />
        </div>
        <TextField
          label="Immagine Docker"
          mono
          value={node.image}
          placeholder={schema?.images[node.type] ?? ""}
          issues={onField(own, "image")}
          onChange={(v) => change((n) => void (n.image = optional(v)), `${node.id}.image`)}
        />
      </Section>

      <Section
        title="Interfacce"
        aside={
          <button
            type="button"
            className="link-button"
            onClick={() => {
              const id = newId("p");
              change((n) => void n.ports.push({ id, network: null, ip: "auto" }));
            }}
          >
            Aggiungi
          </button>
        }
      >
        {node.ports.length === 0 && <p className="field-hint">Nessuna interfaccia: collega un cavo o aggiungine una.</p>}
        <ol className="ports">
          {node.ports.map((port, index) => {
            const portIssues = issues.port.get(port.id) ?? [];
            const label = `${node.name}:${portLabel(index)}`;
            return (
              <li key={port.id} className={`port${portIssues.length ? " has-error" : ""}`}>
                <div className="port-line">
                  <span className="port-name mono">{portLabel(index)}</span>
                  <select
                    aria-label={`Collegamento di ${label}`}
                    className="input"
                    value={port.switch ? `sw:${port.switch}` : port.network ?? ""}
                    onChange={(e) => {
                      const target = e.target.value;
                      const switchPortId = newId("p");
                      edit((d) => setPortLink(d, node.id, port.id, target, switchPortId));
                    }}
                  >
                    <option value="">non collegata</option>
                    {doc.networks.map((network) => (
                      <option key={network.id} value={network.id}>
                        {network.name}
                        {network.kind === "link" ? " (diretto)" : ""}
                      </option>
                    ))}
                    {doc.nodes.filter(isSwitch).map((item) => (
                      <option key={item.id} value={`sw:${item.id}`}>
                        switch {item.name}
                      </option>
                    ))}
                  </select>
                  <span className="port-tools">
                    <button type="button" aria-label={`Sposta ${label} su`} disabled={index === 0} onClick={() => edit((d) => movePort(d, node.id, port.id, -1))}>↑</button>
                    <button type="button" aria-label={`Sposta ${label} giù`} disabled={index === node.ports.length - 1} onClick={() => edit((d) => movePort(d, node.id, port.id, 1))}>↓</button>
                    <button type="button" aria-label={`Rimuovi ${label}`} onClick={() => edit((d) => removePort(d, node.id, port.id))}>✕</button>
                  </span>
                </div>
                <IpEditor
                  label={label}
                  value={port.ip ?? null}
                  derived={analysis?.derived.ports[port.id]}
                  issues={portIssues}
                  onChange={(value) => change((n) => void (n.ports[index].ip = value), `${port.id}.ip`)}
                />
                <Problems issues={portIssues} />
              </li>
            );
          })}
        </ol>
      </Section>

      {node.type === "host" && (
        <Section title="Gateway">
          <TextField
            label="Gateway predefinito"
            mono
            value={node.gateway}
            placeholder={gateway?.derived ? `derivato: ${gateway.ip}` : "nessuno"}
            hint={!node.gateway && gateway?.derived ? "SK-F lo ricava: sulla sua rete c'è un solo router." : undefined}
            issues={onField(own, "gateway")}
            onChange={(v) => change((n) => void (n.gateway = optional(v)), `${node.id}.gateway`)}
          />
        </Section>
      )}

      <Section
        title="Rotte statiche"
        aside={
          <button type="button" className="link-button" onClick={() => change((n) => void (n.routes = [...(n.routes ?? []), { to: "", via: "" }]))}>
            Aggiungi
          </button>
        }
      >
        {routes.length === 0 && <p className="field-hint">Nessuna rotta statica.</p>}
        {routes.map((route, index) => (
          <div key={index} className="route">
            <input
              aria-label={`Destinazione della rotta ${index + 1}`}
              className="input mono"
              placeholder="10.0.9.0/24"
              value={route.to}
              spellCheck={false}
              onChange={(e) => change((n) => void (n.routes![index].to = e.target.value), `${node.id}.routes.${index}.to`)}
            />
            <span className="route-via">via</span>
            <input
              aria-label={`Next hop della rotta ${index + 1}`}
              className="input mono"
              placeholder="10.0.1.1"
              value={route.via}
              spellCheck={false}
              onChange={(e) => change((n) => void (n.routes![index].via = e.target.value), `${node.id}.routes.${index}.via`)}
            />
            <button type="button" className="icon-button" aria-label={`Rimuovi la rotta ${index + 1}`} onClick={() => change((n) => void n.routes!.splice(index, 1))}>
              ✕
            </button>
          </div>
        ))}
        <Problems issues={onField(own, "routes")} />
      </Section>

      {node.type === "router" && (
        <Section title="Routing">
          {routing.length ? (
            <pre className="routing mono">{routing.join("\n")}</pre>
          ) : (
            <p className="field-hint">Nessun protocollo di routing: il router conosce solo le reti a cui è collegato.</p>
          )}
          <p className="field-hint">
            OSPF, RIP e BGP per ora si scrivono nel file YAML. L'editor li conserva quando salvi e segue le
            rinomine di nodi e reti.
          </p>
        </Section>
      )}

      <details className="panel-section advanced">
        <summary>Avanzate</summary>
        <div className="field">
          <span className="label">Ruoli</span>
          <div className="checks">
            {ROLES.map((role) => (
              <label key={role} className="check">
                <input
                  type="checkbox"
                  checked={(node.roles ?? []).includes(role)}
                  onChange={(e) =>
                    change((n) => {
                      const roles = new Set(n.roles ?? []);
                      if (e.target.checked) roles.add(role);
                      else roles.delete(role);
                      n.roles = ROLES.filter((r) => roles.has(r)).concat([...roles].filter((r) => !ROLES.includes(r)));
                    })
                  }
                />
                {role}
              </label>
            ))}
          </div>
          <p className="field-hint">Letti da skf run per capire chi misura e chi attacca.</p>
          <Problems issues={onField(own, "roles")} />
        </div>
        <TextField
          label="Cartella copiata nel container"
          mono
          value={node.files}
          placeholder="server/"
          hint="Relativa alla cartella configs/."
          issues={onField(own, "files")}
          onChange={(v) => change((n) => void (n.files = optional(v)), `${node.id}.files`)}
        />
        <TextField
          label="Comandi all'avvio"
          mono
          multiline
          value={(node.startup ?? []).join("\n")}
          placeholder="un comando per riga"
          issues={onField(own, "startup")}
          onChange={(v) => change((n) => void (n.startup = v === "" ? undefined : v.split("\n")), `${node.id}.startup`)}
        />
        {node.kathara && Object.keys(node.kathara).length > 0 && (
          <div className="field">
            <span className="label">Opzioni Katharà</span>
            <pre className="routing mono">{JSON.stringify(node.kathara, null, 1).replace(/[{}"]/g, "").trim()}</pre>
            <p className="field-hint">Conservate dal file YAML.</p>
          </div>
        )}
      </details>

      {otherIssues.length > 0 && (
        <Section title="Altri problemi">
          <Problems issues={otherIssues} />
        </Section>
      )}

      <div className="panel-actions">
        <button type="button" className="danger-button" onClick={() => { edit((d) => removeNode(d, node.id)); onSelect(null); }}>
          Elimina {node.name}
        </button>
      </div>
    </div>
  );
}

// -- switch -----------------------------------------------------------------------------------

function SwitchPanel({ node, doc, edit, analysis, issues, schema, onSelect }: {
  node: LabNode;
  doc: LabDocument;
  edit: Edit;
  analysis: Analysis | null;
  issues: IssueIndex;
  schema: Schema | null;
  onSelect: (selection: Selection) => void;
}) {
  const own = (issues.node.get(node.id) ?? []).filter((issue) => issue.target.kind === "node");
  const change = (mutate: (n: LabNode) => void, group?: string) =>
    edit((d) => {
      const target = findNode(d, node.id);
      if (target) mutate(target);
    }, group);
  const cables = switchCables(doc).filter((cable) => cable.switchNode.id === node.id || cable.peer.id === node.id);
  // The interfaces on this switch, for the list of addresses.
  const attached = cables
    .filter((cable) => cable.switchNode.id === node.id && !isSwitch(cable.peer))
    .map((cable) => ({ cable, port: cable.peer.ports[cable.peerIndex] }));
  const handled = new Set(["name", "stp", "image", "ports"]);
  const otherIssues = own.filter((issue) => !handled.has(issue.target.field ?? ""));
  return (
    <div className="panel">
      <h2 className="panel-title">
        Switch <span className="mono">{node.name}</span>
      </h2>
      <Section title="Generale">
        <TextField label="Nome" value={node.name} issues={onField(own, "name")} onChange={(v) => change((n) => void (n.name = v), `${node.id}.name`)} />
        <label className="check">
          <input
            type="checkbox"
            checked={node.stp !== false}
            onChange={(e) => change((n) => void (n.stp = e.target.checked ? undefined : false))}
          />
          Spanning tree (802.1D)
        </label>
        <p className="field-hint">
          {node.stp === false
            ? "Senza spanning tree un anello tra switch fa girare i broadcast all'infinito."
            : "All'avvio le porte restano bloccate circa 30 s: skf run aspetta che lo spanning tree sia pronto."}
        </p>
        <Problems issues={onField(own, "stp")} />
        <TextField
          label="Immagine Docker"
          mono
          value={node.image}
          placeholder={schema?.images.switch ?? "kathara/base"}
          issues={onField(own, "image")}
          onChange={(v) => change((n) => void (n.image = optional(v)), `${node.id}.image`)}
        />
      </Section>
      <Section title="Rete">
        <TextField
          label="Subnet"
          mono
          value={node.subnet}
          placeholder={switchSubnet(doc, node.id)?.from ? `${switchSubnet(doc, node.id)!.subnet}, da ${switchSubnet(doc, node.id)!.from}` : "10.0.1.0/24"}
          hint={
            switchGroup(doc, node.id).length > 1
              ? `${switchGroup(doc, node.id).map((item) => item.name).join(", ")} sono collegati: sono una rete sola, la sua subnet si dichiara su uno solo di loro.`
              : `La rete dello switch si chiama ${node.name}: le interfacce in auto prendono gli indirizzi da qui.`
          }
          issues={onField(own, "subnet")}
          onChange={(v) => change((n) => void (n.subnet = optional(v) ?? null), `${node.id}.subnet`)}
        />
      </Section>
      <Section title={`Porte (${node.ports.length})`}>
        {node.ports.length === 0 && <p className="field-hint">Nessuna porta: trascina un cavo da un nodo allo switch.</p>}
        <ul className="members">
          {node.ports.map((port, index) => {
            const peer = port.connect ? findNode(doc, port.connect) : undefined;
            const portIssues = issues.port.get(port.id) ?? [];
            return (
              <li key={port.id}>
                <span className="mono">{portLabel(index)}</span>
                {peer ? (
                  <button type="button" className="link-button" onClick={() => onSelect({ kind: "node", id: peer.id })}>
                    {peer.name}
                  </button>
                ) : (
                  <span className="mono">{port.connect ? `${port.connect.replace(/^\?/, "")} (non esiste)` : "libera"}</span>
                )}
                <button type="button" className="icon-button" aria-label={`Scollega ${node.name}:${portLabel(index)}`} onClick={() => edit((d) => removePort(d, node.id, port.id))}>
                  ✕
                </button>
                <Problems issues={portIssues} />
              </li>
            );
          })}
        </ul>
      </Section>
      {attached.length > 0 && (
        <Section title="Indirizzi sulla rete">
          <ul className="members">
            {attached.map(({ cable, port }) => {
              const ip = port.ip === "auto" ? analysis?.derived.ports[port.id] ?? "auto" : port.ip ?? "senza indirizzo";
              return (
                <li key={cable.id}>
                  <span className="mono">
                    {cable.peer.name}:{portLabel(cable.peerIndex)}
                  </span>
                  <span className={`mono${port.ip === "auto" ? " is-derived" : ""}`}>{ip}</span>
                </li>
              );
            })}
          </ul>
        </Section>
      )}
      {otherIssues.length > 0 && (
        <Section title="Altri problemi">
          <Problems issues={otherIssues} />
        </Section>
      )}
      <div className="panel-actions">
        <button type="button" className="danger-button" onClick={() => { edit((d) => removeNode(d, node.id)); onSelect(null); }}>
          Elimina {node.name}
        </button>
      </div>
    </div>
  );
}

// -- network --------------------------------------------------------------------------------

function NetworkPanel({ network, doc, edit, analysis, issues, onSelect }: {
  network: Network;
  doc: LabDocument;
  edit: Edit;
  analysis: Analysis | null;
  issues: IssueIndex;
  onSelect: (selection: Selection) => void;
}) {
  const own = issues.network.get(network.id) ?? [];
  const change = (mutate: (n: Network) => void, group?: string) =>
    edit((d) => {
      const target = findNetwork(d, network.id);
      if (target) mutate(target);
    }, group);
  const attached = members(doc, network.id);
  return (
    <div className="panel">
      <h2 className="panel-title">
        {network.kind === "lan" ? "LAN" : "Collegamento diretto"} <span className="mono">{network.name}</span>
      </h2>
      <Section title="Rete">
        <TextField label="Nome" value={network.name} issues={onField(own, "name")} onChange={(v) => change((n) => void (n.name = v), `${network.id}.name`)} />
        <TextField
          label="Subnet"
          mono
          value={network.subnet}
          placeholder={impliedSubnet(doc, network.id) ? `ricavata: ${impliedSubnet(doc, network.id)}` : network.kind === "link" ? "dal pool dei collegamenti" : "10.0.1.0/24"}
          hint="Serve alle interfacce in auto: SK-F assegna gli indirizzi in ordine."
          issues={onField(own, "subnet")}
          onChange={(v) => change((n) => void (n.subnet = optional(v) ?? null), `${network.id}.subnet`)}
        />
        <label className="check">
          <input type="checkbox" checked={network.capture} onChange={(e) => change((n) => void (n.capture = e.target.checked))} />
          Cattura il traffico con Wireshark
        </label>
        <Problems issues={own.filter((issue) => issue.target.field !== "subnet" && issue.target.field !== "name")} />
      </Section>
      <Section title={`Collegati (${attached.length})`}>
        {attached.length === 0 && <p className="field-hint">Nessun nodo collegato.</p>}
        <ul className="members">
          {attached.map((member) => {
            const port = member.node.ports[member.index];
            const ip = port.ip === "auto" ? analysis?.derived.ports[port.id] ?? "auto" : port.ip ?? "senza indirizzo";
            return (
              <li key={member.portId}>
                <button type="button" className="link-button" onClick={() => onSelect({ kind: "node", id: member.node.id })}>
                  {member.node.name}:{portLabel(member.index)}
                </button>
                <span className={`mono${port.ip === "auto" ? " is-derived" : ""}`}>{ip}</span>
              </li>
            );
          })}
        </ul>
      </Section>
      <div className="panel-actions">
        {network.kind === "link" && (
          <button
            type="button"
            className="plain-button"
            onClick={() =>
              edit((d) => {
                const target = findNetwork(d, network.id)!;
                target.kind = "lan";
                const points = members(d, network.id).map((m) => d.layout.nodes[m.node.id]).filter(Boolean);
                const x = points.reduce((sum, p) => sum + p.x, 0) / Math.max(points.length, 1);
                const y = points.reduce((sum, p) => sum + p.y, 0) / Math.max(points.length, 1);
                d.layout.networks[network.id] = { x: Math.round(x - 60), y: Math.round(y - 90) };
              })
            }
          >
            Trasforma in LAN
          </button>
        )}
        <button type="button" className="danger-button" onClick={() => { edit((d) => removeNetwork(d, network.id)); onSelect(null); }}>
          Elimina {network.name}
        </button>
      </div>
    </div>
  );
}

// -- cable ------------------------------------------------------------------------------------

function EdgePanel({ edgeId, doc, edit, onSelect }: { edgeId: string; doc: LabDocument; edit: Edit; onSelect: (s: Selection) => void }) {
  let description = "";
  if (edgeId.startsWith("p:")) {
    const portId = edgeId.slice(2);
    for (const node of doc.nodes) {
      const index = node.ports.findIndex((p) => p.id === portId);
      if (index >= 0) description = `${node.name}:${portLabel(index)} → ${findNetwork(doc, node.ports[index].network ?? "")?.name ?? "?"}`;
    }
  } else if (edgeId.startsWith("w:")) {
    const cable = switchCables(doc).find((item) => item.id === edgeId);
    if (cable) {
      description = `${cable.peer.name}:${portLabel(cable.peerIndex)} ↔ ${cable.switchNode.name}:${portLabel(cable.switchIndex)}`;
    }
  } else {
    const [a, b] = members(doc, edgeId.slice(2));
    if (a && b) description = `${a.node.name}:${portLabel(a.index)} ↔ ${b.node.name}:${portLabel(b.index)}`;
  }
  return (
    <div className="panel">
      <h2 className="panel-title">Cavo</h2>
      <p className="mono cable-description">{description}</p>
      <div className="panel-actions">
        {edgeId.startsWith("k:") && (
          <button type="button" className="plain-button" onClick={() => onSelect({ kind: "network", id: edgeId.slice(2) })}>
            Apri il collegamento
          </button>
        )}
        <button type="button" className="danger-button" onClick={() => { edit((d) => removeEdge(d, edgeId)); onSelect(null); }}>
          Scollega
        </button>
      </div>
    </div>
  );
}

// -- the panel ----------------------------------------------------------------------------------

export function Inspector(props: {
  doc: LabDocument;
  selection: Selection;
  edit: Edit;
  analysis: Analysis | null;
  issues: IssueIndex;
  schema: Schema | null;
  onSelect: (selection: Selection) => void;
}) {
  const { doc, selection } = props;
  if (selection?.kind === "node") {
    const node = findNode(doc, selection.id);
    if (node && isSwitch(node)) return <SwitchPanel key={node.id} node={node} {...props} />;
    if (node) return <NodePanel key={node.id} node={node} {...props} />;
  }
  if (selection?.kind === "network") {
    const network = findNetwork(doc, selection.id);
    if (network) return <NetworkPanel key={network.id} network={network} {...props} />;
  }
  if (selection?.kind === "edge") return <EdgePanel edgeId={selection.id} doc={doc} edit={props.edit} onSelect={props.onSelect} />;
  return <LabPanel doc={doc} edit={props.edit} issues={props.issues} />;
}
