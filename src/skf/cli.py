"""The ``skf`` command: one entry point for the SK-F workflow.

    skf validate configs/mitigation.yml      check a lab file
    skf generate configs/mitigation.yml      write labs/<name>/
    skf run configs/Test1.yml                start any lab (generated first if needed)
    skf run mitigation --mode baseline       run an experiment (simulate.sh)
    skf stop mitigation                      stop a lab
    skf results mitigation                   reports of the latest simulation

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
from skf.containers import is_running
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


def lab_from_argument(argument: str, generate_missing: bool) -> Path | None:
    """A generated lab from a lab name or path, or from a lab file (config name or YAML path).

    For a lab file, the lab is labs/<lab.name>; with ``generate_missing`` it is
    generated when it does not exist yet. Prints why and returns None on failure.
    """
    try:
        return find_lab(argument)
    except LabError:
        pass
    try:
        config_path = resolve_config_path(argument, CONFIGS_DIR)
    except FileNotFoundError:
        config_path = None
    if config_path is None or not config_path.is_file():
        print(f"[ERROR] '{argument}' is neither a generated lab (in {LABS_DIR}) nor a lab file (in {CONFIGS_DIR})", file=sys.stderr)
        return None

    dictionary = default_dictionary()
    lab, report = read_config(config_path, dictionary)
    if lab is None:
        report.print()
        return None
    lab_dir = LABS_DIR / lab.name
    if (lab_dir / "lab.conf").is_file():
        if config_path.stat().st_mtime > (lab_dir / "lab.conf").stat().st_mtime:
            print(f"[WARN] {config_path.name} changed after labs/{lab.name} was generated: "
                  f"regenerate it with: skf generate {config_path} --force")
        return lab_dir.resolve()
    if not generate_missing:
        print(f"[ERROR] {config_path.name} has not been generated yet (no {lab_dir})", file=sys.stderr)
        return None
    print(f"[INFO] Generating labs/{lab.name} from {config_path}")
    try:
        return gen_lab.write_lab(lab, LABS_DIR, False, list(lab.capture), dictionary).resolve()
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
        print(f"[OK] {lab_dir.name} is already running. Stop it with: skf stop {lab_dir.name}")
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
    networks = capture_networks(lab_dir)
    if networks:
        interfaces = ", ".join(f"eth{index} = {network}" for index, network in enumerate(networks))
        print(f"Wireshark: open http://localhost:3000 in 20-30 s and capture on {interfaces}")
    print(f"Open a node:    cd {lab_dir} && kathara connect <node>")
    print(f"Stop it with:   skf stop {lab_dir.name}")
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skf",
        description="SK-F: design Katharà labs in YAML, generate them, run experiments and read the results.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    validate = sub.add_parser("validate", help="check a lab file and print every problem")
    validate.add_argument("lab", help="YAML file, or lab name looked up in --config-dir")
    validate.add_argument("--config-dir", default=CONFIGS_DIR, type=Path, help=f"default: {CONFIGS_DIR}")
    validate.set_defaults(func=cmd_validate)

    generate = sub.add_parser("generate", help="validate a lab file and write the Katharà lab")
    gen_lab.add_arguments(generate, CONFIGS_DIR, LABS_DIR, validate_option=False)
    generate.set_defaults(func=cmd_generate, skf=True)

    run = sub.add_parser(
        "run",
        help="start any lab, or run an experiment on it with --mode",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Start a lab with Katharà, or run an experiment on it.\n\n"
        "  skf run <lab>                  start it (kathara lstart); --no-terminals opens no terminal\n"
        "  skf run <lab> --mode MODE ...  run simulate.sh: MODE is baseline, attack or full, and every\n"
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
