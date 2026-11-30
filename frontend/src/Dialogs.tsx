import { useEffect, useRef, useState, type ReactNode } from "react";

import type { ProjectEntry } from "./types";

export function Modal({ title, onClose, children, actions, wide }: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  actions?: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("[data-autofocus], input, button")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus?.();
    };
  }, [onClose]);
  return (
    <div className="backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={`dialog${wide ? " is-wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby="dialog-title">
        <h2 id="dialog-title">{title}</h2>
        <div className="dialog-body">{children}</div>
        {actions && <div className="dialog-actions">{actions}</div>}
      </div>
    </div>
  );
}

export interface ConfirmRequest {
  title: string;
  message: ReactNode;
  confirm: string;
  danger?: boolean;
  resolve: (ok: boolean) => void;
}

export function ConfirmDialog({ request }: { request: ConfirmRequest }) {
  return (
    <Modal
      title={request.title}
      onClose={() => request.resolve(false)}
      actions={
        <>
          <button type="button" className="plain-button" onClick={() => request.resolve(false)}>
            Annulla
          </button>
          <button
            type="button"
            data-autofocus
            className={request.danger ? "danger-button" : "primary-button"}
            onClick={() => request.resolve(true)}
          >
            {request.confirm}
          </button>
        </>
      }
    >
      <div className="dialog-message">{request.message}</div>
    </Modal>
  );
}

export function OpenDialog({ projects, workspace, current, onOpen, onClose }: {
  projects: ProjectEntry[] | null;
  workspace: string;
  current: string | null;
  onOpen: (name: string) => void;
  onClose: () => void;
}) {
  return (
    <Modal title="Apri un lab" onClose={onClose}>
      <p className="dialog-note mono">{workspace}</p>
      {projects === null && <p>Lettura della cartella…</p>}
      {projects?.length === 0 && <p>Nessun file .yml nella cartella: crea un lab nuovo e salvalo.</p>}
      <ul className="project-list">
        {projects?.map((project) => (
          <li key={project.name}>
            <button type="button" className={project.name === current ? "is-current" : ""} onClick={() => onOpen(project.name)}>
              <span className="project-name mono">{project.name}.yml</span>
              <span className="project-meta">
                {project.lab && project.lab !== project.name ? `lab ${project.lab}` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Modal>
  );
}

export function SaveAsDialog({ initial, onSave, onClose }: { initial: string; onSave: (name: string) => void; onClose: () => void }) {
  const [name, setName] = useState(initial);
  const valid = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(name) && !name.includes("..");
  return (
    <Modal
      title="Salva il lab"
      onClose={onClose}
      actions={
        <>
          <button type="button" className="plain-button" onClick={onClose}>
            Annulla
          </button>
          <button type="button" className="primary-button" disabled={!valid} onClick={() => onSave(name)}>
            Salva
          </button>
        </>
      }
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (valid) onSave(name);
        }}
      >
        <label className="field">
          <span className="label">Nome del file in configs/</span>
          <span className="save-name">
            <input className="input mono" value={name} onChange={(e) => setName(e.target.value)} spellCheck={false} />
            <span className="mono">.yml</span>
          </span>
        </label>
        {!valid && <p className="field-problems problem-error">Usa lettere, cifre, punto, trattino e trattino basso.</p>}
        <p className="field-hint">Si salva solo il lab: la disposizione del disegno non viene salvata.</p>
      </form>
    </Modal>
  );
}

export function YamlDialog({ name, yaml, onClose }: { name: string; yaml: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const download = () => {
    const url = URL.createObjectURL(new Blob([yaml], { type: "application/yaml" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${name}.yml`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <Modal
      title={`${name}.yml`}
      wide
      onClose={onClose}
      actions={
        <>
          <button
            type="button"
            className="plain-button"
            onClick={() => {
              void navigator.clipboard?.writeText(yaml).then(() => setCopied(true));
            }}
          >
            {copied ? "Copiato" : "Copia"}
          </button>
          <button type="button" className="primary-button" data-autofocus onClick={download}>
            Scarica il file
          </button>
        </>
      }
    >
      <pre className="yaml mono">{yaml}</pre>
    </Modal>
  );
}
