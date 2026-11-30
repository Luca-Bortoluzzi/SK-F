import type { Analysis, Issue } from "./types";

/** Diagnostics grouped by the document element they point at. */
export interface IssueIndex {
  node: Map<string, Issue[]>; // node id -> issues on the node itself or one of its ports
  port: Map<string, Issue[]>;
  network: Map<string, Issue[]>;
  lab: Issue[]; // lab, addressing and whole-document issues
  errors: number;
  warnings: number;
}

function push(map: Map<string, Issue[]>, key: string, issue: Issue) {
  const list = map.get(key);
  if (list) list.push(issue);
  else map.set(key, [issue]);
}

export function indexIssues(analysis: Analysis | null): IssueIndex {
  const index: IssueIndex = { node: new Map(), port: new Map(), network: new Map(), lab: [], errors: 0, warnings: 0 };
  for (const issue of analysis?.issues ?? []) {
    if (issue.severity === "error") index.errors += 1;
    else index.warnings += 1;
    const target = issue.target;
    if (target.kind === "port" && target.id && target.node) {
      push(index.port, target.id, issue);
      push(index.node, target.node, issue);
    } else if (target.kind === "node" && target.id) {
      push(index.node, target.id, issue);
    } else if (target.kind === "network" && target.id) {
      push(index.network, target.id, issue);
    } else {
      index.lab.push(issue);
    }
  }
  return index;
}

export function onField(issues: Issue[] | undefined, field: string): Issue[] {
  return (issues ?? []).filter((issue) => issue.target.field === field);
}

export function worst(issues: Issue[] | undefined): "error" | "warning" | null {
  if (!issues?.length) return null;
  return issues.some((issue) => issue.severity === "error") ? "error" : "warning";
}
