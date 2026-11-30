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
    async (action: string) => !dirty || ask("Modifiche non salvate", `Le modifiche a ${doc.lab.name || "questo lab"} andranno perse se ${action}.`, "Continua senza salvare", true),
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
    if (project) document.title = `${project}${dirty ? " (modificato)" : ""} · SK-F editor`;
    else document.title = "SK-F editor";
  }, [project, dirty]);

  // -- actions ----------------------------------------------------------------------------

  const newLab = useCallback(async () => {
    if (!(await discardChanges("crei un lab nuovo"))) return;
    load(emptyDocument(), null, null);
  }, [discardChanges, load]);

  const openProject = useCallback(
    async (name: string) => {
      setDialog(null);
      setBusy("Apertura…");
      try {
        const opened = await api.open(name);
        load(opened.document, opened.name, opened.base);
        toast("info", `Aperto configs/${name}.yml`);
      } catch (error) {
        if (error instanceof ApiError && error.reason === "not-representable") {
          // The editor would change this file: it has to be fixed as text first.
          const issues = (error.detail as { issues?: { message: string; line: number | null }[] }).issues ?? [];
          toast(
            "error",
            <>
              <strong>configs/{name}.yml non si apre nell'editor</strong>: aprendolo e salvandolo cambierebbe il file.
              Correggilo nel testo, poi riaprilo.
              <span className="toast-detail mono">{error.message}</span>
              {issues.slice(0, 4).map((issue, index) => (
                <span key={index} className="toast-detail">
                  {issue.line !== null ? `riga ${issue.line}: ` : ""}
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
    if (!(await discardChanges("apri un altro lab"))) return;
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
      setBusy("Salvataggio…");
      try {
        const answer = await api.save(name, doc, name === project ? base : null, overwrite);
        setProject(name);
        setBase(answer.base);
        setSaved(fingerprint(doc));
        writeDraft(null);
        toast("success", `Salvato in configs/${name}.yml`);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const changed = error.reason === "changed";
          const ok = await ask(
            changed ? "Il file è cambiato" : "Il file esiste già",
            changed
              ? `configs/${name}.yml è stato modificato fuori dall'editor dopo l'apertura. Salvando, quelle modifiche si perdono.`
              : `configs/${name}.yml esiste già. Salvando, il suo contenuto viene sostituito.`,
            "Sovrascrivi",
            true,
          );
          if (ok) await saveTo(name, true);
        } else if (error instanceof ApiError && error.analysis) {
          setAnalysis(error.analysis);
          setDrawer("problems");
          toast("error", "Non salvato: il lab ha errori. Correggili e riprova.");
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
      setBusy("Generazione…");
      try {
        const answer = await api.generate(doc, project, overwrite);
        toast(
          "success",
          <>
            <strong>Lab generato</strong> in <span className="mono">{answer.lab_dir}</span>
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
            "Il lab esiste già",
            <>
              La cartella <span className="mono">labs/{doc.lab.name}</span> esiste già. Rigenerandola viene sostituita; se il lab è
              in esecuzione, fermalo prima con <code>skf stop {doc.lab.name}</code>.
            </>,
            "Rigenera",
            true,
          );
          if (ok) await generate(true);
        } else if (error instanceof ApiError && error.analysis) {
          setAnalysis(error.analysis);
          setDrawer("problems");
          toast("error", "Lab non generato: ci sono errori da correggere.");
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
    ? { kind: "error", text: "Server non raggiungibile" }
    : !analysis || checking
      ? { kind: "pending", text: "Verifica…" }
      : analysis.valid && issues.warnings === 0
        ? { kind: "ok", text: "Valido" }
        : analysis.valid
          ? { kind: "warning", text: `Valido, ${issues.warnings} ${issues.warnings === 1 ? "avviso" : "avvisi"}` }
          : {
              kind: "error",
              text: `${issues.errors} ${issues.errors === 1 ? "errore" : "errori"}${issues.warnings ? `, ${issues.warnings} ${issues.warnings === 1 ? "avviso" : "avvisi"}` : ""}`,
            };

  const palette: { kind: "router" | "host" | "switch" | "lan"; label: string; glyph: ReactNode; hint: string }[] = [
    { kind: "router", label: "Router", glyph: <RouterGlyph size={30} />, hint: "Inoltra tra le reti; FRR per il routing" },
    { kind: "host", label: "Host", glyph: <HostGlyph size={30} />, hint: "Client, server, attaccante…" },
    { kind: "switch", label: "Switch", glyph: <SwitchGlyph size={30} />, hint: "Switch con spanning tree: collega host, router e altri switch" },
    { kind: "lan", label: "LAN", glyph: <LanGlyph size={30} />, hint: "Una rete condivisa da host e router" },
  ];

  return (
    <div className="app">
      <header className="toolbar">
        <div className="brand">
          <span className="brand-mark">SK-F</span>
          <span className="brand-file mono" title={project ? `configs/${project}.yml` : "Non ancora salvato"}>
            {project ? `${project}.yml` : "nuovo lab"}
            {dirty && <span className="dirty" aria-label="modifiche non salvate">●</span>}
          </span>
        </div>
        <nav className="actions" aria-label="File">
          <button type="button" onClick={() => void newLab()}>Nuovo</button>
          <button type="button" onClick={() => void showOpen()}>Apri</button>
          <button type="button" onClick={save} title="Ctrl+S">Salva</button>
          <button type="button" onClick={() => setDialog({ kind: "save-as" })}>Salva come</button>
        </nav>
        <nav className="actions" aria-label="Modifica">
          <button type="button" disabled={!history.past.length} onClick={() => dispatch({ type: "undo" })} title="Ctrl+Z">Annulla</button>
          <button type="button" disabled={!history.future.length} onClick={() => dispatch({ type: "redo" })} title="Ctrl+Y">Ripeti</button>
        </nav>
        <nav className="actions" aria-label="Lab">
          <button type="button" onClick={() => void validateNow()}>Valida</button>
          <button type="button" onClick={() => void exportYaml()}>Esporta YAML</button>
          <button type="button" className="primary-button" disabled={!!busy} onClick={() => void generate()}>Genera lab</button>
        </nav>
        <button type="button" className={`status status-${status.kind}`} onClick={() => setDrawer("problems")}>
          {busy ?? status.text}
        </button>
      </header>

      {draft && (
        <div className="draft-banner" role="status">
          <span>
            C'è una bozza non salvata di <strong>{draft.doc.lab.name || "un lab"}</strong> del {new Date(draft.at).toLocaleString("it-IT")}.
          </span>
          <button
            type="button"
            className="primary-button"
            onClick={() => {
              load(draft.doc, draft.project, draft.base, draft.saved);
              setDraft(null);
            }}
          >
            Ripristina
          </button>
          <button
            type="button"
            className="plain-button"
            onClick={() => {
              writeDraft(null);
              setDraft(null);
            }}
          >
            Scarta
          </button>
        </div>
      )}

      <div className="workspace">
        <aside className="palette" aria-label="Elementi">
          {palette.map((item) => (
            <button
              key={item.kind}
              type="button"
              className={`palette-item palette-${item.kind}`}
              draggable
              title={`${item.hint}. Trascinalo sul disegno o fai clic per aggiungerlo.`}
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

        <aside className="inspector" aria-label="Proprietà">
          <Inspector doc={doc} selection={selection} edit={edit} analysis={analysis} issues={issues} schema={schema} onSelect={setSelection} />
        </aside>
      </div>

      <div className="toasts" aria-live="polite">
        {toasts.map((item) => (
          <div key={item.id} className={`toast toast-${item.kind}`}>
            <div className="toast-text">{item.text}</div>
            <button type="button" aria-label="Chiudi" onClick={() => setToasts((list) => list.filter((t) => t.id !== item.id))}>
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
        <SaveAsDialog initial={project ?? doc.lab.name ?? "nuovo_lab"} onSave={(name) => void saveTo(name)} onClose={() => setDialog(null)} />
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
