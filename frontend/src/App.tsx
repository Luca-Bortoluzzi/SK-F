import { ReactFlowProvider, useReactFlow } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState, type ReactNode } from "react";

import { api, ApiError } from "./api";
import { Canvas, HostGlyph, LanGlyph, RouterGlyph, SwitchGlyph } from "./Canvas";
import { ConfirmDialog, OpenDialog, SaveAsDialog, YamlDialog, type ConfirmRequest } from "./Dialogs";
import {
  addLan,
  addNode,
  connect,
  emptyDocument,
  fingerprint,
  historyReducer,
  newId,
  removeEdge,
  removeNetwork,
  removeNode,
  startHistory,
  type Endpoint,
} from "./document";
import { Inspector } from "./Inspector";
import { indexIssues } from "./issues";
import { ProblemsDrawer } from "./Problems";
import type { Analysis, LabDocument, Point, ProjectEntry, Schema, Selection } from "./types";

const DRAFT_KEY = "skf-editor-draft-v1";
const VALIDATE_DELAY = 350;

interface Draft {
  doc: LabDocument;
  project: string | null;
  base: string | null;
  saved: string;
  at: number;
}

interface Toast {
  id: number;
  kind: "info" | "success" | "error";
  text: ReactNode;
  sticky?: boolean;
}

function readDraft(): Draft | null {
  try {
    const raw = window.localStorage.getItem(DRAFT_KEY);
    return raw ? (JSON.parse(raw) as Draft) : null;
  } catch {
    return null;
  }
}

function writeDraft(draft: Draft | null) {
  try {
    if (draft) window.localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    else window.localStorage.removeItem(DRAFT_KEY);
  } catch {
    /* private window or storage full: the draft is a convenience */
  }
}

function isTyping(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  return !!element && (element.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName));
}

function Editor() {
  const flow = useReactFlow();
  const [history, dispatch] = useReducer(historyReducer, undefined, () => startHistory(emptyDocument()));
  const doc = history.present;

  const [project, setProject] = useState<string | null>(null);
  const [base, setBase] = useState<string | null>(null);
  const [saved, setSaved] = useState(() => fingerprint(doc));
  const dirty = fingerprint(doc) !== saved;

  const [schema, setSchema] = useState<Schema | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [checking, setChecking] = useState(false);
  const [unreachable, setUnreachable] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [drawer, setDrawer] = useState<"problems" | "yaml" | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const [dialog, setDialog] = useState<
    | { kind: "open"; projects: ProjectEntry[] | null; workspace: string }
    | { kind: "save-as" }
    | { kind: "yaml"; yaml: string }
    | null
  >(null);
  const [confirmRequest, setConfirmRequest] = useState<ConfirmRequest | null>(null);
  const [draft, setDraft] = useState<Draft | null>(() => readDraft());
  const [toasts, setToasts] = useState<Toast[]>([]);

  const issues = useMemo(() => indexIssues(analysis), [analysis]);

  // -- helpers ---------------------------------------------------------------------

  const toast = useCallback((kind: Toast["kind"], text: ReactNode, sticky = false) => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list.slice(-3), { id, kind, text, sticky }]);
    if (!sticky) window.setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 6000);
  }, []);

  const ask = useCallback(
    (title: string, message: ReactNode, confirmLabel: string, danger = false) =>
      new Promise<boolean>((resolve) =>
        setConfirmRequest({
          title,
          message,
          confirm: confirmLabel,
          danger,
          resolve: (ok) => {
            setConfirmRequest(null);
            resolve(ok);
          },
        }),
      ),
    [],
  );

  const edit = useCallback(
    (change: (d: LabDocument) => void, group?: string) => dispatch({ type: "edit", change, group }),
    [],
  );

  const load = useCallback(
    (next: LabDocument, nextProject: string | null, nextBase: string | null, savedPrint?: string) => {
      dispatch({ type: "reset", doc: next });
      setProject(nextProject);
      setBase(nextBase);
      setSaved(savedPrint ?? fingerprint(next));
      setSelection(null);
      setAnalysis(null);
      window.setTimeout(() => {
        // fitView on an empty drawing would wait for the first node and then move the view.
        if (next.layout.viewport) void flow.setViewport(next.layout.viewport);
        else if (next.nodes.length || next.networks.length) void flow.fitView({ padding: 0.25, maxZoom: 1.1 });
        else void flow.setViewport({ x: 0, y: 0, zoom: 1 });
      }, 50);
    },
    [flow],
  );

  const discardChanges = useCallback(
    async (action: string) => !dirty || ask("Unsaved changes", `Changes to ${doc.lab.name || "this lab"} will be lost if you ${action}.`, "Continue without saving", true),
    [ask, dirty, doc.lab.name],
  );

  // -- validation: the generator decides; stale answers are ignored ---------------

  const sequence = useRef(0);
  useEffect(() => {
    const ticket = ++sequence.current;
    setChecking(true);
    const timer = window.setTimeout(() => {
      api
        .validate(doc, project)
        .then((result) => {
          if (ticket !== sequence.current) return;
          setAnalysis(result);
          setUnreachable(null);
        })
        .catch((error: unknown) => {
          if (ticket !== sequence.current) return;
          setUnreachable(error instanceof Error ? error.message : String(error));
        })
        .finally(() => ticket === sequence.current && setChecking(false));
    }, VALIDATE_DELAY);
    return () => window.clearTimeout(timer);
  }, [doc, project]);

  useEffect(() => {
    api.schema().then(setSchema).catch(() => undefined);
    const wanted = new URLSearchParams(window.location.search).get("project");
    if (wanted && !readDraft()) void openProject(wanted);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // -- draft and leaving the page ------------------------------------------------------

  useEffect(() => {
    if (draft) return; // a draft waits for an answer before it is replaced
    const timer = window.setTimeout(() => {
      writeDraft(dirty ? { doc, project, base, saved, at: Date.now() } : null);
    }, 800);
    return () => window.clearTimeout(timer);
  }, [doc, project, base, saved, dirty, draft]);

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (dirty) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  useEffect(() => {
    if (project) document.title = `${project}${dirty ? " (modified)" : ""} · SKaF editor`;
    else document.title = "SKaF editor";
  }, [project, dirty]);

  // -- actions ----------------------------------------------------------------------------

  const newLab = useCallback(async () => {
    if (!(await discardChanges("create a new lab"))) return;
    load(emptyDocument(), null, null);
  }, [discardChanges, load]);

  const openProject = useCallback(
    async (name: string) => {
      setDialog(null);
      setBusy("Opening…");
      try {
        const opened = await api.open(name);
        load(opened.document, opened.name, opened.base);
        toast("info", `Opened configs/${name}.yml`);
      } catch (error) {
        if (error instanceof ApiError && error.reason === "not-representable") {
          // The editor would change this file: it has to be fixed as text first.
          const issues = (error.detail as { issues?: { message: string; line: number | null }[] }).issues ?? [];
          toast(
            "error",
            <>
              <strong>configs/{name}.yml cannot be opened in the editor</strong>: opening and saving it would change the file.
              Edit the YAML to fix it, then reopen it.
              <span className="toast-detail mono">{error.message}</span>
              {issues.slice(0, 4).map((issue, index) => (
                <span key={index} className="toast-detail">
                  {issue.line !== null ? `line ${issue.line}: ` : ""}
                  {issue.message}
                </span>
              ))}
            </>,
            true,
          );
        } else {
          toast("error", error instanceof Error ? error.message : String(error));
        }
      } finally {
        setBusy(null);
      }
    },
    [load, toast],
  );

  const showOpen = useCallback(async () => {
    if (!(await discardChanges("open another lab"))) return;
    setDialog({ kind: "open", projects: null, workspace: "" });
    try {
      const listed = await api.projects();
      setDialog({ kind: "open", projects: listed.projects, workspace: listed.workspace });
    } catch (error) {
      setDialog(null);
      toast("error", error instanceof Error ? error.message : String(error));
    }
  }, [discardChanges, toast]);

  const saveTo = useCallback(
    async (name: string, overwrite = false) => {
      setDialog(null);
      setBusy("Saving…");
      try {
        const answer = await api.save(name, doc, name === project ? base : null, overwrite);
        setProject(name);
        setBase(answer.base);
        setSaved(fingerprint(doc));
        writeDraft(null);
        toast("success", `Saved to configs/${name}.yml`);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const changed = error.reason === "changed";
          const ok = await ask(
            changed ? "File changed" : "File already exists",
            changed
              ? `configs/${name}.yml has changed outside the editor since it was opened. Saving will replace those changes.`
              : `configs/${name}.yml already exists. Saving will replace its contents.`,
            "Overwrite",
            true,
          );
          if (ok) await saveTo(name, true);
        } else if (error instanceof ApiError && error.analysis) {
          setAnalysis(error.analysis);
          setDrawer("problems");
          toast("error", "Not saved: the lab has errors. Fix them and try again.");
        } else {
          toast("error", error instanceof Error ? error.message : String(error));
        }
      } finally {
        setBusy(null);
      }
    },
    [ask, base, doc, project, toast],
  );

  const save = useCallback(() => {
    if (project) void saveTo(project);
    else setDialog({ kind: "save-as" });
  }, [project, saveTo]);

  const exportYaml = useCallback(async () => {
    try {
      const answer = await api.exportYaml(doc, project);
      setDialog({ kind: "yaml", yaml: answer.yaml });
    } catch (error) {
      toast("error", error instanceof Error ? error.message : String(error));
    }
  }, [doc, project, toast]);

  const generate = useCallback(
    async (overwrite = false) => {
      setBusy("Generating…");
      try {
        const answer = await api.generate(doc, project, overwrite);
        toast(
          "success",
          <>
            <strong>Lab generated</strong> at <span className="mono">{answer.lab_dir}</span>
            <span className="toast-commands">
              {answer.next.map((command) => (
                <code key={command}>{command}</code>
              ))}
            </span>
          </>,
          true,
        );
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const ok = await ask(
            "Lab already exists",
            <>
              The folder <span className="mono">labs/{doc.lab.name}</span> already exists. Regenerating will replace it. If the lab is
              running, stop it first with <code>skaf stop {doc.lab.name}</code>.
            </>,
            "Regenerate",
            true,
          );
          if (ok) await generate(true);
        } else if (error instanceof ApiError && error.analysis) {
          setAnalysis(error.analysis);
          setDrawer("problems");
          toast("error", "Lab not generated: fix the reported errors first.");
        } else {
          toast("error", error instanceof Error ? error.message : String(error));
        }
      } finally {
        setBusy(null);
      }
    },
    [ask, doc, project, toast],
  );

  const validateNow = useCallback(async () => {
    setDrawer("problems");
    try {
      const result = await api.validate(doc, project);
      setAnalysis(result);
      setUnreachable(null);
    } catch (error) {
      setUnreachable(error instanceof Error ? error.message : String(error));
    }
  }, [doc, project]);

  const deleteSelection = useCallback(() => {
    if (!selection) return;
    if (selection.kind === "node") edit((d) => removeNode(d, selection.id));
    else if (selection.kind === "network") edit((d) => removeNetwork(d, selection.id));
    else edit((d) => removeEdge(d, selection.id));
    setSelection(null);
  }, [edit, selection]);

  // -- canvas callbacks ----------------------------------------------------------------

  const onAdd = useCallback(
    (kind: "host" | "router" | "switch" | "lan", at: Point) => {
      const id = newId(kind === "lan" ? "l" : "n");
      edit((d) => (kind === "lan" ? addLan(d, id, at) : addNode(d, id, kind, at)));
      setSelection({ kind: kind === "lan" ? "network" : "node", id });
    },
    [edit],
  );

  const addAtCenter = useCallback(
    (kind: "host" | "router" | "switch" | "lan") => {
      const pane = document.querySelector(".canvas")?.getBoundingClientRect();
      const screen = pane ? { x: pane.left + pane.width / 2, y: pane.top + pane.height / 2 } : { x: 400, y: 300 };
      const at = flow.screenToFlowPosition(screen);
      const jitter = (doc.nodes.length + doc.networks.length) % 5;
      onAdd(kind, { x: at.x - 60 + jitter * 24, y: at.y - 30 + jitter * 24 });
    },
    [doc.networks.length, doc.nodes.length, flow, onAdd],
  );

  const onConnect = useCallback(
    (a: Endpoint, b: Endpoint) => {
      const ids = { port: [newId("p"), newId("p")], link: newId("l") };
      // Try on a copy first, so a refused cable leaves no undo step.
      const problem = connect(structuredClone(doc), a, b, ids);
      if (problem) {
        toast("error", problem);
        return;
      }
      edit((d) => void connect(d, a, b, ids));
    },
    [doc, edit, toast],
  );

  const onMove = useCallback(
    (moved: { id: string; kind: "node" | "network"; position: Point }[]) =>
      edit((d) => {
        for (const item of moved) {
          const point = { x: Math.round(item.position.x), y: Math.round(item.position.y) };
          if (item.kind === "node") d.layout.nodes[item.id] = point;
          else d.layout.networks[item.id] = point;
        }
      }),
    [edit],
  );

  // -- keyboard -----------------------------------------------------------------------------

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (dialog || confirmRequest) return;
      const mod = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();
      if (mod && key === "s") {
        event.preventDefault();
        save();
        return;
      }
      if (isTyping(event.target)) return;
      if (mod && key === "z" && !event.shiftKey) {
        event.preventDefault();
        dispatch({ type: "undo" });
      } else if (mod && (key === "y" || (key === "z" && event.shiftKey))) {
        event.preventDefault();
        dispatch({ type: "redo" });
      } else if ((event.key === "Delete" || event.key === "Backspace") && selection) {
        event.preventDefault();
        deleteSelection();
      } else if (event.key === "Escape") {
        setSelection(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmRequest, deleteSelection, dialog, save, selection]);

  // -- view ---------------------------------------------------------------------------------

  const status = unreachable
    ? { kind: "error", text: "Server unreachable" }
    : !analysis || checking
      ? { kind: "pending", text: "Validating…" }
      : analysis.valid && issues.warnings === 0
        ? { kind: "ok", text: "Valid" }
        : analysis.valid
          ? { kind: "warning", text: `Valid, ${issues.warnings} ${issues.warnings === 1 ? "warning" : "warnings"}` }
          : {
              kind: "error",
              text: `${issues.errors} ${issues.errors === 1 ? "error" : "errors"}${issues.warnings ? `, ${issues.warnings} ${issues.warnings === 1 ? "warning" : "warnings"}` : ""}`,
            };

  const palette: { kind: "router" | "host" | "switch" | "lan"; label: string; glyph: ReactNode; hint: string }[] = [
    { kind: "router", label: "Router", glyph: <RouterGlyph size={30} />, hint: "Forwards traffic between networks; uses FRR for routing" },
    { kind: "host", label: "Host", glyph: <HostGlyph size={30} />, hint: "Client, server, attacker…" },
    { kind: "switch", label: "Switch", glyph: <SwitchGlyph size={30} />, hint: "Switch with spanning tree: connects hosts, routers and other switches" },
    { kind: "lan", label: "LAN", glyph: <LanGlyph size={30} />, hint: "A network shared by hosts and routers" },
  ];

  return (
    <div className="app">
      <header className="toolbar">
        <div className="brand">
          <span className="brand-mark">SKaF</span>
          <span className="brand-file mono" title={project ? `configs/${project}.yml` : "Not saved yet"}>
            {project ? `${project}.yml` : "new lab"}
            {dirty && <span className="dirty" aria-label="unsaved changes">●</span>}
          </span>
        </div>
        <nav className="actions" aria-label="File">
          <button type="button" onClick={() => void newLab()}>New</button>
          <button type="button" onClick={() => void showOpen()}>Open</button>
          <button type="button" onClick={save} title="Ctrl+S">Save</button>
          <button type="button" onClick={() => setDialog({ kind: "save-as" })}>Save as</button>
        </nav>
        <nav className="actions" aria-label="Edit">
          <button type="button" disabled={!history.past.length} onClick={() => dispatch({ type: "undo" })} title="Ctrl+Z">Undo</button>
          <button type="button" disabled={!history.future.length} onClick={() => dispatch({ type: "redo" })} title="Ctrl+Y">Redo</button>
        </nav>
        <nav className="actions" aria-label="Lab">
          <button type="button" onClick={() => void validateNow()}>Validate</button>
          <button type="button" onClick={() => void exportYaml()}>Export YAML</button>
          <button type="button" className="primary-button" disabled={!!busy} onClick={() => void generate()}>Generate lab</button>
        </nav>
        <button type="button" className={`status status-${status.kind}`} onClick={() => setDrawer("problems")}>
          {busy ?? status.text}
        </button>
      </header>

      {draft && (
        <div className="draft-banner" role="status">
          <span>
            There is an unsaved draft of <strong>{draft.doc.lab.name || "a lab"}</strong> from {new Date(draft.at).toLocaleString("en-GB")}.
          </span>
          <button
            type="button"
            className="primary-button"
            onClick={() => {
              load(draft.doc, draft.project, draft.base, draft.saved);
              setDraft(null);
            }}
          >
            Restore
          </button>
          <button
            type="button"
            className="plain-button"
            onClick={() => {
              writeDraft(null);
              setDraft(null);
            }}
          >
            Discard
          </button>
        </div>
      )}

      <div className="workspace">
        <aside className="palette" aria-label="Elements">
          {palette.map((item) => (
            <button
              key={item.kind}
              type="button"
              className={`palette-item palette-${item.kind}`}
              draggable
              title={`${item.hint}. Drag it onto the canvas or click to add it.`}
              onDragStart={(event) => {
                event.dataTransfer.setData("application/x-skf", item.kind);
                event.dataTransfer.effectAllowed = "copy";
              }}
              onClick={() => addAtCenter(item.kind)}
            >
              {item.glyph}
              <span>{item.label}</span>
            </button>
          ))}
        </aside>

        <main className="canvas-column">
          <div className="canvas">
            <Canvas
              doc={doc}
              analysis={analysis}
              issues={issues}
              selection={selection}
              onSelect={setSelection}
              onMove={onMove}
              onConnect={onConnect}
              onAdd={onAdd}
            />
          </div>
          <ProblemsDrawer
            doc={doc}
            analysis={analysis}
            tab={drawer}
            onTab={setDrawer}
            unreachable={unreachable}
            onSelect={(next) => setSelection(next)}
          />
        </main>

        <aside className="inspector" aria-label="Properties">
          <Inspector doc={doc} selection={selection} edit={edit} analysis={analysis} issues={issues} schema={schema} onSelect={setSelection} />
        </aside>
      </div>

      <div className="toasts" aria-live="polite">
        {toasts.map((item) => (
          <div key={item.id} className={`toast toast-${item.kind}`}>
            <div className="toast-text">{item.text}</div>
            <button type="button" aria-label="Close" onClick={() => setToasts((list) => list.filter((t) => t.id !== item.id))}>
              ✕
            </button>
          </div>
        ))}
      </div>

      {dialog?.kind === "open" && (
        <OpenDialog
          projects={dialog.projects}
          workspace={dialog.workspace}
          current={project}
          onOpen={(name) => void openProject(name)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "save-as" && (
        <SaveAsDialog initial={project ?? doc.lab.name ?? "new_lab"} onSave={(name) => void saveTo(name)} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "yaml" && <YamlDialog name={project ?? doc.lab.name ?? "lab"} yaml={dialog.yaml} onClose={() => setDialog(null)} />}
      {confirmRequest && <ConfirmDialog request={confirmRequest} />}
    </div>
  );
}

export function App() {
  return (
    <ReactFlowProvider>
      <Editor />
    </ReactFlowProvider>
  );
}
