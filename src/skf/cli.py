"""The ``skaf`` command: one entry point for the SKaF workflow.

    skaf validate configs/mitigation.yml      check a lab file
    skaf generate configs/mitigation.yml      write labs/<name>/
    skaf run configs/Test1.yml                start any lab (generated first if needed)
    skaf run mitigation --mode baseline       run an experiment (simulate.sh)
    skaf stop mitigation                      stop a lab
    skaf results mitigation                   reports of the latest simulation

Direct tools live in scripts/ and share the same code. The root-level
generate_lab.py and simulate.sh launchers remain available for compatibility.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from skf import ROOT

from skf.generator import gen_lab
from skf.generator.lexer import resolve_config_path
from skf.generator.loader import default_dictionary
from skf.generator.parser import read_lab as read_config
from skf import results
from skf.containers import is_running, wait_for_spanning_tree
from skf.labs import LabError, find_lab

EXPERIMENT_MODES = ("full", "baseline", "attack", "dos")
NO_TERMINALS = ("--no-terminals", "--noterminals")

CONFIGS_DIR = ROOT / "configs"
LABS_DIR = ROOT / "labs"


def cmd_validate(args: argparse.Namespace) -> int:
    lab, _, _ = gen_lab.validate(args.lab, args.config_dir)
    return 0 if lab is not None else 1


def cmd_generate(args: argparse.Namespace) -> int:
    return gen_lab.run(args)


def _sources_mtime(config_path: Path, lab) -> float:
    """When the lab's sources last changed: its YAML file and the nodes' files folders."""
    newest = config_path.stat().st_mtime
    for node in lab.nodes.values():
        if node.files is not None and node.files.is_dir():
            for path in node.files.rglob("*"):
                try:
                    newest = max(newest, path.stat().st_mtime)
                except OSError:
                    continue
    return newest


def lab_from_argument(argument: str, generate_missing: bool) -> Path | None:
    """A generated lab from a lab file (config name or YAML path), or from a generated lab's name or path.

    A lab file wins over a generated lab of the same name: the lab is
    labs/<lab.name>. With ``generate_missing`` (skaf run) the lab is generated
    when it does not exist yet, and generated again when the lab file, or a
    node's files folder, changed after it, unless it is running. Prints why and
    returns None on failure.
    """
    given = Path(argument)
    if not (given.is_dir() and (given / "lab.conf").is_file()):  # a generated lab's folder is used as it is
        try:
            config_path = resolve_config_path(argument, CONFIGS_DIR)
        except FileNotFoundError:
            config_path = None
        if config_path is not None and config_path.is_file():
            return _lab_from_config(config_path, generate_missing)
    try:
        return find_lab(argument)
    except LabError:
        print(f"[ERROR] '{argument}' is neither a generated lab (in {LABS_DIR}) nor a lab file (in {CONFIGS_DIR})", file=sys.stderr)
        return None


def _lab_from_config(config_path: Path, generate_missing: bool) -> Path | None:
    dictionary = default_dictionary()
    lab, report = read_config(config_path, dictionary)
    if lab is None:
        report.print()
        return None
    lab_dir = LABS_DIR / lab.name
    overwrite = False
    if (lab_dir / "lab.conf").is_file():
        if _sources_mtime(config_path, lab) <= (lab_dir / "lab.conf").stat().st_mtime:
            return lab_dir.resolve()
        if not generate_missing:
            return lab_dir.resolve()  # skaf stop: the running lab is what matters
        if is_running(lab_dir):
            print(f"[WARN] {config_path.name} changed after labs/{lab.name} was generated, but the lab is running: "
                  f"stop it (skaf stop {lab.name}) and run it again to use the changes")
            return lab_dir.resolve()
        print(f"[INFO] {config_path.name} changed after labs/{lab.name} was generated: generating it again")
        overwrite = True
    elif not generate_missing:
        print(f"[ERROR] {config_path.name} has not been generated yet (no {lab_dir})", file=sys.stderr)
        return None
    else:
        print(f"[INFO] Generating labs/{lab.name} from {config_path}")
    try:
        return gen_lab.write_lab(lab, LABS_DIR, overwrite, list(lab.capture), dictionary).resolve()
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return None


def capture_networks(lab_dir: Path) -> list[str]:
    """Networks of the Wireshark node, in interface order, read from lab.conf."""
    networks = []
    for line in (lab_dir / "lab.conf").read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("wireshark[") and line[len("wireshark["):].split("]")[0].isdigit():
            networks.append(line.split("=", 1)[1].strip().strip('"'))
    return networks


def cmd_run(args: argparse.Namespace) -> int:
    options = list(args.options)
    experiment = any(
        option in EXPERIMENT_MODES or option == "--mode" or option.startswith("--mode=") for option in options
    )
    lab_dir = lab_from_argument(args.lab, generate_missing=True)
    if lab_dir is None:
        return 1

    if experiment:
        command = ["bash", str(ROOT / "scripts" / "simulate.sh"), str(lab_dir), *options]
        try:
            return subprocess.call(command)
        except KeyboardInterrupt:
            return 130

    unknown = [option for option in options if option not in NO_TERMINALS]
    if unknown:
        print(
            f"[ERROR] unknown option(s) {' '.join(unknown)}: to start a lab use only --no-terminals; "
            "experiment options need --mode baseline|attack|full",
            file=sys.stderr,
        )
        return 2
    if is_running(lab_dir):
        print(f"[OK] {lab_dir.name} is already running. Stop it with: skaf stop {lab_dir.name}")
        return 0

    command = ["kathara", "lstart"]
    if any(option in NO_TERMINALS for option in options):
        command.append("--noterminals")
    try:
        status = subprocess.call(command, cwd=lab_dir)
    except FileNotFoundError:
        print("[ERROR] kathara command not found", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if status != 0:
        return status

    print(f"[OK] {lab_dir.name} is running ({lab_dir})")
    # Switches forward nothing until spanning tree has converged (about 30 s).
    wait_for_spanning_tree(lab_dir)
    networks = capture_networks(lab_dir)
    if networks:
        interfaces = ", ".join(f"eth{index} = {network}" for index, network in enumerate(networks))
        print(f"Wireshark: open http://localhost:3000 in 20-30 s and capture on {interfaces}")
    print(f"Open a node:    cd {lab_dir} && kathara connect <node>")
    print(f"Stop it with:   skaf stop {lab_dir.name}")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    lab_dir = lab_from_argument(args.lab, generate_missing=False)
    if lab_dir is None:
        return 1
    if not is_running(lab_dir):
        print(f"[OK] {lab_dir.name} is not running.")
        return 0
    try:
        return subprocess.call(["kathara", "lclean"], cwd=lab_dir)
    except FileNotFoundError:
        print("[ERROR] kathara command not found", file=sys.stderr)
        return 1


def cmd_results(args: argparse.Namespace) -> int:
    from skf.reports import connections, server

    if args.lab is None:
        labs = results.labs_with_results()
        if not labs:
            print(f"No results in {results.RESULTS_DIR}.")
            return 0
        for lab in labs:
            found = results.simulations(lab)
            latest = f", latest simulation_{found[-1].number:04d}" if found else ""
            print(f"{lab}: {len(found)} simulation(s){latest}")
        return 0

    if args.list:
        found = results.simulations(args.lab)
        if not found:
            print(f"No simulations for {args.lab} in {results.RESULTS_DIR}.")
            return 1
        for item in found:
            print(f"simulation_{item.number:04d}  {', '.join(item.connection_csvs) or 'no connection results'}  {item.path}")
        return 0

    item = results.simulation(args.lab, args.simulation)
    if item is None:
        which = f"simulation {args.simulation}" if args.simulation else "simulations"
        print(f"[ERROR] no {which} for {args.lab} in {results.RESULTS_DIR}", file=sys.stderr)
        return 1

    status = 0
    print(f"=== {args.lab}, simulation_{item.number:04d} ({item.path})")
    for scenario, csv_path in item.connection_csvs.items():
        print(f"\n=== Scenario: {scenario}")
        status |= connections.report(csv_path, args.plot)
    if item.server_metrics is not None:
        print("\n=== Server metrics")
        status |= server.report(item.server_metrics, item.container_metrics)
    if not item.connection_csvs and item.server_metrics is None:
        print("This simulation has no result files.")
    return status


def _free_port(port: int, explicit: bool) -> int | None:
    """``port`` if it can be bound on 127.0.0.1; otherwise, unless it was chosen explicitly, the next free one."""
    import socket

    for candidate in ([port] if explicit else range(port, port + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as uvicorn does
            try:
                probe.bind(("127.0.0.1", candidate))
            except OSError:
                continue
            return candidate
    return None


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from skf.web.server import STATIC_DIR, create_app
    except ImportError as exc:
        print(f"[ERROR] the editor needs extra packages ({exc.name} is missing). Install them with:\n"
              f"  python3 -m pip install 'fastapi>=0.100' 'uvicorn>=0.23' 'ruamel.yaml>=0.17'\n"
              f"or, from the repository: python3 -m pip install -e '.[ui]'", file=sys.stderr)
        return 1
    port = _free_port(args.port, args.port_given)
    if port is None:
        print(f"[ERROR] port {args.port} is busy on 127.0.0.1: choose another one with --port", file=sys.stderr)
        return 1
    if port != args.port:
        print(f"[INFO] port {args.port} is busy, using {port}")
    if not (STATIC_DIR / "index.html").is_file():
        print("[WARN] the editor has not been built: run 'npm install && npm run build' in frontend/")
    hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
    app = create_app(args.workspace, args.labs_dir, allowed_hosts=hosts)
    url = f"http://127.0.0.1:{port}/"
    print(f"SKaF editor: {url}   (workspace {args.workspace}, labs {args.labs_dir}; Ctrl+C to stop)")
    if args.open:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skaf",
        description="SKaF: design Katharà labs in YAML, generate them, run experiments and read the results.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    validate = sub.add_parser("validate", help="check a lab file and print every problem")
    validate.add_argument("lab", help="YAML file, or lab name looked up in --config-dir")
    validate.add_argument("--config-dir", default=CONFIGS_DIR, type=Path, help=f"default: {CONFIGS_DIR}")
    validate.set_defaults(func=cmd_validate)

    generate = sub.add_parser("generate", help="validate a lab file and write the Katharà lab")
    gen_lab.add_arguments(generate, CONFIGS_DIR, LABS_DIR, validate_option=False)
    generate.set_defaults(func=cmd_generate, from_cli=True)

    run = sub.add_parser(
        "run",
        help="start any lab, or run an experiment on it with --mode",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Start a lab with Katharà, or run an experiment on it.\n\n"
        "  skaf run <lab>                  start it (kathara lstart); --no-terminals opens no terminal\n"
        "  skaf run <lab> --mode MODE ...  run simulate.sh: MODE is baseline, attack or full, and every\n"
        "                                 other option goes to it (see ./scripts/simulate.sh --help)\n\n"
        "<lab> is a generated lab (name in labs/ or path) or a lab file (name in configs/ or YAML path);\n"
        "a lab file that was never generated is generated first.",
    )
    run.add_argument("lab", help="generated lab or lab file")
    run.add_argument("options", nargs=argparse.REMAINDER, help="--no-terminals, or --mode and simulate.sh options")
    run.set_defaults(func=cmd_run)

    stop = sub.add_parser("stop", help="stop a running lab (kathara lclean)")
    stop.add_argument("lab", help="generated lab (name in labs/ or path) or its lab file")
    stop.set_defaults(func=cmd_stop)

    show = sub.add_parser("results", help="reports of a lab's saved simulations")
    show.add_argument("lab", nargs="?", help="lab name; without it, list the labs that have results")
    show.add_argument("--simulation", type=int, help="simulation number (default: the latest)")
    show.add_argument("--list", action="store_true", help="list the lab's simulations")
    show.add_argument("--plot", action="store_true", help="also write the connection plots (needs Matplotlib)")
    show.set_defaults(func=cmd_results)

    ui = sub.add_parser("ui", help="open the graphical editor in the browser (local server on 127.0.0.1)")
    ui.add_argument("--port", type=int, default=8000, help="port on 127.0.0.1 (default 8000, or the next free one)")
    ui.add_argument("--open", action="store_true", help="open the browser")
    ui.add_argument("--workspace", type=Path, default=CONFIGS_DIR, help=f"where projects are saved (default: {CONFIGS_DIR})")
    ui.add_argument("--labs-dir", type=Path, default=LABS_DIR, help=f"where labs are generated (default: {LABS_DIR})")
    ui.set_defaults(func=cmd_ui)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(argv)
    args.port_given = "--port" in argv or any(arg.startswith("--port=") for arg in argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
