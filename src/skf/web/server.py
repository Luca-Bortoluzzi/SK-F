"""The local server behind ``skaf ui``: the editor's static files and its JSON API.

    GET  /api/schema                 values the forms offer (node types, area types, ...)
    GET  /api/projects               lab files in the workspace (configs/)
    GET  /api/projects/{name}        open configs/<name>.yml as a document (automatic layout)
    POST /api/validate               document -> YAML, diagnostics and derived addresses
    POST /api/export                 document -> YAML text, nothing written
    PUT  /api/projects/{name}        save configs/<name>.yml (the drawing itself is not saved)
    POST /api/generate               validate again and write labs/<lab.name>/

Every API call must carry the session token printed into the page, come from
the page's own origin and name this server in its Host header: listening on
127.0.0.1 alone does not stop other web pages or DNS rebinding. Saving and
generating re-validate the very document they write; the SKaF generator is the
only authority on validity.

Saving compares the digest the file was opened with and writes it under one
lock (a thread lock, plus flock on the workspace directory for other
processes), through a temporary file and an atomic rename. A file the editor
cannot write back unchanged is not opened (422, with the generator's
diagnostics): it has to be fixed as text first.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import os
import secrets
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from skf.generator.gen_lab import write_lab
from skf.generator.loader import default_dictionary
from skf.generator.parser import Lab, read_lab_text
from skf.web import project

STATIC_DIR = Path(__file__).with_name("static")
MAX_BODY_BYTES = 2_000_000
TOKEN_HEADER = "x-skf-token"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _derived(lab: Lab, document: dict[str, Any], ids: project.IdMap) -> dict[str, Any]:
    """Addresses and gateways SKaF computed, keyed by document ids, for the editor to show."""
    ports: dict[str, str] = {}
    gateways: dict[str, dict[str, Any]] = {}
    for node in lab.nodes.values():
        node_id = ids.nodes.get(node.name)
        for interface in node.interfaces:
            port_id = ids.ports.get((node.name, interface.index))
            if port_id and interface.ip is not None:
                ports[port_id] = str(interface.ip)
        if node_id and node.gateway is not None:
            gateways[node_id] = {"ip": str(node.gateway), "derived": node.gateway_derived}
    return {"ports": ports, "gateways": gateways}


def _no_lab(document: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
    return {"revision": document.get("revision"), "valid": False, "yaml": "", "issues": issues,
            "derived": {"ports": {}, "gateways": {}}, "lab": None}


def analyse(document: Any, workspace: Path, existing: Optional[str] = None) -> dict[str, Any]:
    """Convert and validate a document. ``existing`` is the YAML text to keep comments from.

    A malformed document is a 400; repeated names are reported as errors on the
    elements involved, since they cannot be written as YAML keys at all.
    """
    try:
        project.check_document(document)
        repeated = project.naming_issues(document)
        if repeated:
            return _no_lab(document, repeated)
        config, ids = project.document_to_config(document)
    except project.DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    name = config["lab"].get("name") or "untitled"
    source = workspace / f"{name}.yml"
    text = project.render_yaml(config, existing)
    lab, report = read_lab_text(text, source, default_dictionary())
    issues = [
        {
            "severity": issue.severity,
            "message": issue.message,
            "path": project_path(issue.path),
            "line": issue.position.line if issue.position else None,
            "target": project.locate(issue.path, ids),
        }
        for issue in report.issues
    ]
    return {
        "revision": document.get("revision"),
        "valid": report.valid,
        "yaml": text,
        "issues": issues,
        "derived": _derived(lab, document, ids) if lab is not None else {"ports": {}, "gateways": {}},
        "lab": lab,
    }


def project_path(path: tuple) -> str:
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else (f".{part}" if text else str(part))
    return text


def schema() -> dict[str, Any]:
    """What the forms need from the dictionary: closed sets of values, defaults and descriptions."""
    dictionary = default_dictionary()
    types = dictionary.types
    sections = {
        name: {key: {"description": spec.description, "required": spec.required} for key, spec in section.keys.items()}
        for name, section in dictionary.sections.items()
    }
    return {
        "node_types": list(types["node_type"].enum or ()),
        "area_types": list(types["area_type"].enum or ()),
        "images": dictionary.settings.get("images", {}),
        "kathara_options": sections.get("kathara", {}),
        "sections": sections,
        "name_pattern": types["name"].pattern.pattern if types["name"].pattern else None,
    }


def create_app(workspace: Path, labs_dir: Path, token: Optional[str] = None, allowed_hosts: tuple[str, ...] = ()) -> FastAPI:
    """The FastAPI application. ``allowed_hosts`` are the host:port values the Host header may carry."""
    token = token or secrets.token_urlsafe(24)
    app = FastAPI(title="SKaF editor", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token = token
    workspace = workspace.resolve()
    labs_dir = labs_dir.resolve()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if allowed_hosts and host not in allowed_hosts:
            return JSONResponse({"detail": f"unexpected Host header {host!r}"}, status_code=421)
        if request.url.path.startswith("/api/"):
            if not secrets.compare_digest(request.headers.get(TOKEN_HEADER, ""), token):
                return JSONResponse({"detail": "missing or wrong session token"}, status_code=401)
            origin = request.headers.get("origin")
            if origin is not None and allowed_hosts and origin not in {f"http://{h}" for h in allowed_hosts}:
                return JSONResponse({"detail": f"requests from {origin} are not allowed"}, status_code=403)
            length = request.headers.get("content-length")
            if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
                return JSONResponse({"detail": "request too large"}, status_code=413)
        return await call_next(request)

    save_lock = threading.Lock()

    @contextlib.contextmanager
    def workspace_lock():
        """One writer at a time: threads of this server, and other skaf ui processes on the same workspace."""
        with save_lock:
            descriptor = os.open(workspace, os.O_RDONLY)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
                yield
            finally:
                os.close(descriptor)  # also releases the flock

    def read_existing(name: str) -> tuple[Path, Optional[str]]:
        try:
            path = project.project_file(workspace, name)
            return path, (path.read_text(encoding="utf-8") if path.is_file() else None)
        except project.DocumentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=422, detail=f"{name}.yml cannot be read: {exc}") from exc

    def unopenable(path: Path, text: str, reason: str) -> HTTPException:
        """422 for a file the editor cannot open, with what the generator says about it."""
        _, report = read_lab_text(text, path, default_dictionary())
        issues = [
            {"severity": issue.severity, "message": issue.message, "path": project_path(issue.path),
             "line": issue.position.line if issue.position else None, "target": {"kind": "document"}}
            for issue in report.issues
        ]
        return HTTPException(status_code=422, detail={
            "reason": "not-representable",
            "message": f"{path.name} cannot be opened in the editor: {reason}. Fix it as text (skaf validate {path.stem}).",
            "issues": issues,
        })

    # -- API ------------------------------------------------------------------

    @app.get("/api/schema")
    def get_schema() -> dict[str, Any]:
        return schema()

    @app.get("/api/projects")
    def list_projects() -> dict[str, Any]:
        found = []
        for path in sorted(workspace.glob("*.yml")):
            try:
                lab_name = (project.load_yaml(path.read_text(encoding="utf-8")).get("lab") or {}).get("name")
            except Exception:  # noqa: BLE001 - an unreadable file is listed without its lab name
                lab_name = None
            found.append({"name": path.stem, "lab": lab_name})
        return {"workspace": str(workspace), "projects": found}

    @app.get("/api/projects/{name}")
    def open_project(name: str) -> dict[str, Any]:
        path, text = read_existing(name)
        if text is None:
            raise HTTPException(status_code=404, detail=f"{path.name} does not exist")
        try:
            config = project.load_yaml(text)
        except Exception as exc:  # noqa: BLE001 - YAML errors become a structured answer
            raise unopenable(path, text, "it is not valid YAML") from exc
        try:
            document = project.open_config(config)
        except project.NotRepresentable as exc:
            raise unopenable(path, text, str(exc)) from exc
        return {"name": name, "document": document, "base": _digest(text)}

    @app.post("/api/validate")
    def validate(payload: dict = Body(...)) -> dict[str, Any]:
        document = payload.get("document")
        existing = None
        if payload.get("project"):
            _, existing = read_existing(payload["project"])
        result = analyse(document, workspace, existing)
        result.pop("lab")
        return result

    @app.post("/api/export")
    def export(payload: dict = Body(...)) -> dict[str, Any]:
        existing = None
        if payload.get("project"):
            _, existing = read_existing(payload["project"])
        result = analyse(payload.get("document"), workspace, existing)
        if result["lab"] is None and not result["yaml"]:
            result.pop("lab")
            raise HTTPException(status_code=422, detail={"message": "the project has repeated names", **result})
        return {"yaml": result["yaml"]}

    @app.put("/api/projects/{name}")
    def save_project(name: str, payload: dict = Body(...)) -> dict[str, Any]:
        with workspace_lock():
            # Check and write under the same lock: two saves from the same version
            # cannot both succeed.
            path, existing = read_existing(name)
            base = payload.get("base")
            # Writing over a file needs the digest it was opened with, or an explicit overwrite
            # (the user confirmed after a conflict).
            if existing is not None and not payload.get("overwrite"):
                if base is None:
                    raise HTTPException(status_code=409, detail={"reason": "exists", "message": f"{path.name} already exists"})
                if base != _digest(existing):
                    raise HTTPException(status_code=409, detail={"reason": "changed",
                                                                 "message": f"{path.name} changed on disk since it was opened"})
            result = analyse(payload.get("document"), workspace, existing)
            if not result["valid"]:
                result.pop("lab")
                raise HTTPException(status_code=422, detail={"message": "the project has errors", **result})
            try:
                project.write_atomically(path, result["yaml"])
            except OSError as exc:
                raise HTTPException(status_code=500, detail=f"{path.name} could not be written: {exc}") from exc
        return {"saved": str(path), "base": _digest(result["yaml"]), "revision": result["revision"]}

    @app.post("/api/generate")
    def generate(payload: dict = Body(...)) -> dict[str, Any]:
        existing = None
        if payload.get("project"):
            _, existing = read_existing(payload["project"])
        result = analyse(payload.get("document"), workspace, existing)
        lab = result.pop("lab")
        if not result["valid"] or lab is None:
            raise HTTPException(status_code=422, detail={"message": "the project has errors", **result})
        target = labs_dir / lab.name
        if target.exists() and not payload.get("overwrite"):
            raise HTTPException(status_code=409, detail={"reason": "exists", "message": f"{target} already exists"})
        try:
            lab_dir = write_lab(lab, labs_dir, bool(payload.get("overwrite")), list(lab.capture), default_dictionary())
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"generation failed: {exc}") from exc
        return {"lab_dir": str(lab_dir), "lab": lab.name, "revision": result["revision"],
                "next": [f"skaf run {lab.name}", f"skaf stop {lab.name}"]}

    # -- static files -----------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        page = STATIC_DIR / "index.html"
        if not page.is_file():
            return HTMLResponse("<h1>SKaF editor</h1><p>The editor has not been built: run <code>npm run build</code> "
                                "in <code>frontend/</code>.</p>", status_code=503)
        html = page.read_text(encoding="utf-8").replace("__SKF_TOKEN__", token)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/assets/{asset}")
    def asset(asset: str) -> FileResponse:
        path = (STATIC_DIR / "assets" / asset).resolve()
        if path.parent != (STATIC_DIR / "assets").resolve() or not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(path)

    return app
