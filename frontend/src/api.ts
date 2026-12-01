// Calls to the `skaf ui` server. Every call carries the session token the server
// wrote into the page (or, with `npm run dev`, the ?token= of the address).

import type { Analysis, LabDocument, ProjectEntry, Schema } from "./types";

function sessionToken(): string {
  const fromPage = document.querySelector<HTMLMetaElement>('meta[name="skf-token"]')?.content ?? "";
  if (fromPage && fromPage !== "__SKF_TOKEN__") return fromPage;
  return new URLSearchParams(window.location.search).get("token") ?? "";
}

const TOKEN = sessionToken();

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown) {
    super(ApiError.describe(status, detail));
    this.status = status;
    this.detail = detail;
  }

  /** The "reason" field of a 409 answer: "exists" or "changed". */
  get reason(): string | undefined {
    return typeof this.detail === "object" && this.detail !== null
      ? (this.detail as { reason?: string }).reason
      : undefined;
  }

  /** The analysis attached to a 422 answer (a document with errors). */
  get analysis(): Analysis | undefined {
    const detail = this.detail as Partial<Analysis> | null;
    return detail && typeof detail === "object" && Array.isArray(detail.issues) ? (detail as Analysis) : undefined;
  }

  static describe(status: number, detail: unknown): string {
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
    if (status === 401) return "Session expired: reopen the address printed by skaf ui.";
    return `The server returned status ${status}.`;
  }
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: { "x-skf-token": TOKEN, ...(body === undefined ? {} : { "content-type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The skaf ui server is not responding. Is it still running?");
  }
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!response.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : data;
    throw new ApiError(response.status, detail);
  }
  return data as T;
}

export const api = {
  schema: () => call<Schema>("GET", "/api/schema"),
  projects: () => call<{ workspace: string; projects: ProjectEntry[] }>("GET", "/api/projects"),
  open: (name: string) =>
    call<{ name: string; document: LabDocument; base: string }>(
      "GET",
      `/api/projects/${encodeURIComponent(name)}`,
    ),
  validate: (document: LabDocument, project: string | null) =>
    call<Analysis>("POST", "/api/validate", { document, project }),
  exportYaml: (document: LabDocument, project: string | null) =>
    call<{ yaml: string }>("POST", "/api/export", { document, project }),
  save: (name: string, document: LabDocument, base: string | null, overwrite = false) =>
    call<{ saved: string; base: string; revision: number }>("PUT", `/api/projects/${encodeURIComponent(name)}`, {
      document,
      base,
      overwrite,
    }),
  generate: (document: LabDocument, project: string | null, overwrite = false) =>
    call<{ lab_dir: string; lab: string; revision: number; next: string[] }>("POST", "/api/generate", {
      document,
      project,
      overwrite,
    }),
};
