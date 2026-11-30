// The drawer under the canvas: the generator's diagnostics, each one leading to
// the element it is about, and the YAML that the drawing becomes.

import { findNetwork, findNode, portLabel } from "./document";
import type { Analysis, Issue, LabDocument, Selection } from "./types";

function where(issue: Issue, doc: LabDocument): string {
  const target = issue.target;
  if (target.kind === "port" && target.node) {
    const node = findNode(doc, target.node);
    const index = node?.ports.findIndex((port) => port.id === target.id) ?? -1;
    return node ? `${node.name}:${portLabel(index)}` : "interfaccia";
  }
  if (target.kind === "node" && target.id) return findNode(doc, target.id)?.name ?? "nodo";
  if (target.kind === "network" && target.id) return findNetwork(doc, target.id)?.name ?? "rete";
  if (target.kind === "lab") return "lab";
  if (target.kind === "addressing") return "indirizzi";
  return "lab";
}

export function selectionFor(issue: Issue): Selection {
  const target = issue.target;
  if (target.kind === "port" && target.node) return { kind: "node", id: target.node };
  if (target.kind === "node" && target.id) return { kind: "node", id: target.id };
  if (target.kind === "network" && target.id) return { kind: "network", id: target.id };
  return null;
}

export function ProblemsDrawer({ doc, analysis, tab, onTab, onSelect, unreachable }: {
  doc: LabDocument;
  analysis: Analysis | null;
  tab: "problems" | "yaml" | null;
  onTab: (tab: "problems" | "yaml" | null) => void;
  onSelect: (selection: Selection) => void;
  unreachable: string | null;
}) {
  const issues = analysis?.issues ?? [];
  const errors = issues.filter((issue) => issue.severity === "error").length;
  const warnings = issues.length - errors;
  const toggle = (next: "problems" | "yaml") => onTab(tab === next ? null : next);
  return (
    <div className={`drawer${tab ? " is-open" : ""}`}>
      <div className="drawer-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "problems"} onClick={() => toggle("problems")}>
          Problemi
          {errors > 0 && <span className="badge badge-error">{errors}</span>}
          {warnings > 0 && <span className="badge badge-warning">{warnings}</span>}
        </button>
        <button type="button" role="tab" aria-selected={tab === "yaml"} onClick={() => toggle("yaml")}>
          YAML
        </button>
        {tab && (
          <button type="button" className="drawer-close" aria-label="Chiudi il pannello" onClick={() => onTab(null)}>
            ✕
          </button>
        )}
      </div>
      {tab === "problems" && (
        <div className="drawer-body">
          {unreachable && <p className="problem-error drawer-empty">{unreachable}</p>}
          {!unreachable && issues.length === 0 && (
            <p className="drawer-empty">{analysis ? "Nessun problema: il lab si può generare." : "Verifica in corso…"}</p>
          )}
          <ul className="problem-list">
            {issues.map((issue, index) => {
              const selection = selectionFor(issue);
              return (
                <li key={index} className={`problem-${issue.severity}`}>
                  <button type="button" disabled={!selection} onClick={() => selection && onSelect(selection)}>
                    <span className="problem-mark">{issue.severity === "error" ? "Errore" : "Avviso"}</span>
                    <span className="problem-where mono">{where(issue, doc)}</span>
                    <span className="problem-message">{issue.message}</span>
                    {issue.line !== null && <span className="problem-line mono">riga {issue.line}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {tab === "yaml" && (
        <div className="drawer-body">
          {analysis && !analysis.yaml ? (
            <p className="drawer-empty">Il YAML non si può scrivere finché due nodi o due reti hanno lo stesso nome.</p>
          ) : (
            <pre className="yaml mono">{analysis?.yaml ?? ""}</pre>
          )}
        </div>
      )}
    </div>
  );
}
