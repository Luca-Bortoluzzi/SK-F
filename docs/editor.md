# Graphical editor (`skaf ui`)

[Back to README](../README.md) · [Configuration reference](configuration.md)

`skaf ui` starts a local web editor. You draw the lab: hosts, routers, switches,
LANs and the cables between them. The editor writes the same YAML you would write
by hand, in `configs/`. Every check comes from the SKaF generator itself, so a
drawing the editor accepts is a lab that `skaf validate` accepts. The labs it
generates are identical to those from `skaf generate`.

## Starting it

The editor needs three Python packages besides PyYAML:

```bash
python3 -m pip install 'fastapi>=0.100' 'uvicorn>=0.23' 'ruamel.yaml>=0.17'
# or, from the checkout: python3 -m pip install -e '.[ui]'
```

```bash
skaf ui            # http://127.0.0.1:8000/
skaf ui --open     # also opens the browser
skaf ui --port 8100 --workspace configs --labs-dir labs
```

The server listens on `127.0.0.1` only. If port 8000 is taken, it tries the
next ones unless `--port` was given. Stop it with Ctrl+C.

## Drawing a lab

| To | Do |
| --- | --- |
| Add a router, host, switch or LAN | Drag it from the left column onto the drawing, or click it |
| Connect a node to a switch | Drag a cable from the node to the switch, or from the switch's `+` to the node: each cable takes a switch port (`eth0`, `eth1`, ...) |
| Connect a node to a LAN | Drag from one of its interfaces (`eth0`) or from `+` onto the LAN bar; from a LAN, drag from the `+` at its right end |
| Connect two nodes directly | Drag from an interface of one onto the other: the cable becomes a network of its own (`r1_r2`) |
| Edit an element | Select it: its form opens on the right |
| Disconnect | Select the cable and press Delete, or use **Disconnect** |
| Undo, redo, save | Ctrl+Z, Ctrl+Y (or Ctrl+Shift+Z), Ctrl+S |

A cable dropped on a socket uses that interface. A cable dropped on the body
of a node uses its first free interface, or adds one. New interfaces start as
`ip: auto`. New LANs get a free `10.0.N.0/24`, which you can change. A direct
link that loses one end disappears. A direct link with a third node becomes a
LAN.

A LAN is a network (`network: lan1` in the YAML): every node cabled to it is on
the same segment. A switch is a device (`type: switch`): every cable is one of
its ports, it runs spanning tree, and its network is named after it (see
[Switches](configuration.md#switches)). A switch is cabled to hosts, routers and
other switches, not to a LAN. Several cables between the same two elements are
drawn side by side. A switch shows the subnet of its network, in italics when
it is declared on another switch of the same group.

Each cable shows the interface and its address near the node. A written address
is shown upright. An address SKaF assigns (`auto`) is shown in italics, or as
`auto` until the server has computed it. A LAN without a declared subnet shows
the one implied by its addresses.

### Forms

* **Lab** (nothing selected): lab name and metadata, the
  `addressing.point_to_point` pool, and the networks captured by Wireshark.
* **Host / Router**: name, type, image, and the interfaces in order (network,
  `auto` / written address / none, move up or down, remove). Hosts also have a
  gateway, shown as derived when its LAN has a single router. Static routes,
  roles, the folder copied into the container and startup commands are under
  **Advanced**.
* **Switch**: name, spanning tree, image, the subnet of its network, its ports
  and the node each one connects, and the addresses on its network.
* **LAN / Direct link**: name, subnet, Wireshark capture, and the
  attached interfaces with their addresses. A direct link can be turned into a
  LAN.

OSPF, RIP and BGP sections, `frr_config` and `kathara` options are shown but
not edited yet: write them in the YAML. The editor keeps them when it saves,
and renaming a node or network in the drawing renames it in those sections too.

## Checking

The drawing is validated about a third of a second after each change. The
status at the top right says **Valid**, or how many errors and warnings there
are. The **Problems** panel lists them with the YAML line. Clicking a problem
selects the element, and the field concerned is outlined in its form. The
**YAML** panel shows the file the drawing becomes.

**Validate** checks immediately; **Export YAML** shows the text to copy or
download without writing anything.

## Saving and generating

**Save** writes one file in the workspace (`configs/` by default):
`<name>.yml`, the lab exactly as `skaf validate` and `skaf generate` read it. The
drawing itself (positions and view) is not saved.

A lab with errors is not saved. A file that already exists is overwritten only
after you confirm. If the file changed on disk since you opened it, saving asks
before replacing those changes. That check and the write happen under one lock,
so two tabs (or two `skaf ui`) saving from the same version cannot both succeed.
The file is written to a temporary file and renamed into place, so it is never
half written.

When saving over an existing file, its comments, key order and quoting are
kept, and a renamed node keeps its comments. A file whose lab did not change is
not rewritten at all. When something changes, ruamel.yaml normalizes spacing
inside one-line mappings (`{network: lan, ip: auto}`) and trailing spaces.

**Open** lists the `.yml` files of the workspace. A lab always opens with an
automatic layout: routers in a row, LANs and switches above and below, and
hosts beside their LAN or switch, or under their router. While you edit, the
positions are kept (also in the browser draft); they are lost only when the
lab is closed and opened again.

Opening and saving never changes what a file means, and never hides its errors:

* keys the editor does not know, including misspelled ones, are kept and
  written back;
* routing references to names the lab does not have are kept, and shown as
  `(not found)`;
* explicit defaults such as `type: host` or an area's `type: normal` stay
  written;
* the order of `capture.networks` is kept.

The generator therefore reports the same problems before and after. When the
editor cannot represent a file exactly, it refuses to open it and says where.
Examples are `nodes` written as a list, an interface that is not a mapping, or
an unknown node type. The refusal includes the generator's diagnostics: fix
the file as text, then open it again.

Two nodes, or two networks, may not have the same name. In YAML the name is a
key, so one node would be lost or two LANs would be joined. A repeated name is
shown as an error on every element that has it. While it lasts, the YAML is not
written, and saving and generating are refused.

**Generate lab** validates again and writes `labs/<lab.name>/`, asking before it
replaces an existing lab. The editor does not start labs: use `skaf run
<lab>` and `skaf stop <lab>`, as the message suggests.

An unsaved drawing is kept in the browser as a draft. If the page is closed
before saving, the editor offers to restore it the next time it opens.

## Security

The server writes files, so it accepts API requests only:

* with the session token, which `skaf ui` writes into the page it serves;
* with a `Host` header naming this server, against DNS rebinding;
* from the page's own origin, when the browser sends one;
* up to 2 MB per request.

Project names may contain letters, digits, `.`, `_` and `-`. Files are read
and written only directly inside the workspace, and labs only inside the labs
folder. A `.yml` that is a symbolic link is refused, never
followed, so saving cannot modify a file elsewhere.

## API

The page uses a JSON API, documented in `src/skf/web/server.py`:

| Request | Answer |
| --- | --- |
| `GET /api/schema` | Node types, area types, default images, dictionary sections |
| `GET /api/projects` | The `.yml` files of the workspace |
| `GET /api/projects/{name}` | `{document, base}`: the lab as an editor document, and the digest of the file; `422` with the generator's issues if the editor cannot represent it |
| `POST /api/validate` `{document, project?}` | `{valid, yaml, issues, derived}`: issues point at document ids; `yaml` is empty while names are repeated |
| `POST /api/export` `{document, project?}` | `{yaml}`; `422` while names are repeated |
| `PUT /api/projects/{name}` `{document, base?, overwrite?}` | Saves; `409` if the file exists or changed, `422` with the issues if invalid |
| `POST /api/generate` `{document, project?, overwrite?}` | Writes `labs/<lab.name>`; `409` if it exists, `422` if invalid |

The document format is described in `src/skf/web/project.py`. Elements have
stable ids, and routing sections refer to ids, not names. A reference to a
missing name is `"?<name>"`, and keys the editor does not model live in
`extra` objects. A document of the wrong shape (a string where an object is
expected, an unknown id) is a `400`.

## Developing the editor

The page is a React + TypeScript + React Flow application in `frontend/`. Its
build is committed in `src/skf/web/static/`, so users need no Node.js.

```bash
cd frontend
npm ci
npm run build        # type-checks, then writes src/skf/web/static/
npm run dev          # Vite on :5173, API proxied to skaf ui on :8000
```

With `npm run dev`, start `skaf ui` too and open
`http://localhost:5173/?token=<token>`. Take the token from the
`skf-token` meta tag of the page `skaf ui` serves.

After changing `frontend/src/`, run `npm run build` and commit the static
files. CI rebuilds them and fails if they differ.
