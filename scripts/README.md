# Direct command-line tools

[Project overview](../README.md) · [Documentation](../docs/README.md)

Prefer `./skaf` for the normal workflow. Run the following commands from the
repository root when you need an individual tool:

| Command | Purpose |
| --- | --- |
| `python3 scripts/generate_lab.py dos_lab --validate-only` | Validate without writing a lab |
| `bash scripts/simulate.sh dos_lab full --dry-run` | Preview an experiment on a generated lab |
| `bash scripts/start.sh labs/test` | Start a generated lab with Katharà |
| `bash scripts/stop.sh labs/test` | Stop a generated lab |
| `python3 scripts/run_connection_tests.py --help` | Configure standalone measurements |
| `python3 scripts/show_connection_results.py <csv>` | Read a connection report |
| `python3 scripts/show_server_metrics.py <csv>` | Read a server report |
| `python3 scripts/zombies_start.py --help` | Copy and start the zombie agent on the zombie nodes |
| `python3 scripts/zombies_stop.py --help` | Send STOP to every zombie; fails if one does not stop |
| `bash scripts/del_lab.sh --help` | Delete selected generated labs |
| `bash scripts/clear_results.sh --help` | Delete selected saved results and logs |
| `python3 scripts/check.py` | Check syntax, entry points, example generation and simulator dry runs |

The Python command wrappers here are small launchers; edit their implementations
in `src/skf/`. `check.py` contains the repository checks themselves.
`_bootstrap.py` enables these launchers to run without installing the package.
The simulator and cleanup tools resolve the repository root from their own
location, so their data paths remain `labs/`, `results/` and `logs/`.

The generator wrapper defaults to `configs/` and `labs/` relative to the current
directory. Standalone measurements similarly use the current directory for
lab discovery and default output. The manual agent helpers search the current
directory and its parents for `labs/`. Use the repository root for these direct
tools, or supply explicit paths where supported.

`start.sh` and `stop.sh` take a directory argument; they have no `--help` option.
Use `./skaf run --help` and `./skaf stop --help` for the corresponding CLI workflow.

The root `generate_lab.py` and `simulate.sh` are retained as compatibility
launchers. The manual load helpers use the protocols described in
[Load-script variants](../attacks/README.md).
