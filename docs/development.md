# Development notes

[Back to README](../README.md) · [Configuration contract](configuration.md)

## Code layout

See the [repository layout](../README.md#repository-layout) for folder responsibilities and the
[direct tools](../scripts/README.md) for command paths.

| File or directory | Responsibility |
| --- | --- |
| `skf`, `src/skf/cli.py` | Main launcher and command implementation |
| `pyproject.toml` | Dependencies, `src/` package discovery and the installed `skf` command |
| `src/skf/labs.py` | Generated labs, nodes, addresses, roles and Katharà lab hash |
| `src/skf/containers.py` | Containers of one lab, selected by Katharà labels |
| `src/skf/results.py` | Lookup of saved simulations |
| `src/skf/generator/dictionary.yml`, `loader.py` | Syntax dictionary and dictionary validation |
| `src/skf/generator/lexer.py` | YAML token tree, vocabulary and literal checks |
| `src/skf/generator/parser.py` | Structure, lab model, semantic rules and derived values |
| `src/skf/generator/gen_lab.py`, `issues.py` | Lab generation and positioned diagnostics |
| `src/skf/measurements.py` | Concurrent client measurements and CSV/log writing |
| `src/skf/reports/connections.py`, `server.py` | Connection and service/container reports |
| `src/skf/agents/` | Host-side helpers for the manual load workflow |
| `scripts/` | Direct launchers, shell automation and `check.py` |
| `generate_lab.py`, `simulate.sh` | Root compatibility launchers |
| `configs/` | YAML examples and node files; the default service, proxy and load agents |
| `attacks/` | Alternative in-container load implementations |
| `.github/workflows/tests.yml` | Repository checks on Python 3.10 and 3.12 |

Install the checkout in editable mode with `python3 -m pip install -e .`.
PyYAML is required; `python3 -m pip install -e '.[plots]'` also installs
Matplotlib. There is no dependency lockfile. Other host-side imports use the
Python standard library. The editable installation retains access to the
repository's `configs/`, `scripts/` and generated data folders.

Without installation, the `./skf` launcher and wrappers in `scripts/` add `src/`
to Python's import path. For module commands, install the package or run from
the root with `PYTHONPATH=src`, for example:

```bash
PYTHONPATH=src python3 -m skf --help
```

## Generation pipeline

1. `loader.py` reads `dictionary.yml` and checks that it is consistent.
2. `lexer.py` reads the lab file into a token tree with positions. It reports
   YAML errors, repeated keys, words not in the dictionary (with a suggestion),
   keys of the previous syntax, invalid user names and malformed addresses, and
   classifies every value into the dictionary types it belongs to.
3. `parser.py` checks where each key may appear, required keys, shapes and value
   types against the dictionary. Without errors, it builds the model (`Lab`,
   `Node`, `Interface`), applies the semantic rules and computes every derived
   value once: automatic interface addresses, gateways, the interfaces where
   each protocol runs, BGP session addresses, loopbacks and redistribution.
4. `gen_lab.py` renders the model into `.<lab.name>.new` and replaces the
   destination through an intermediate `.<lab.name>.old` folder. The final
   rename sequence has no automatic rollback; see the
   [generation behavior](configuration.md#generate-or-validate-a-lab).

All findings go to one `IssueReport` and are printed together, in file order.
`skf validate` (or `--validate-only` on the direct generator) stops after step 3.
Semantic checks require a valid token structure. The vocabulary lives only in
`dictionary.yml`: adding a key means adding it there and using it in the Parser
or the translator (principle: no key without effect).

Files of a node's `files` folder are copied before the generated `etc/frr/`
files, which replace imported FRR files with the same name.

The generated layout looks like:

```text
labs/<lab.name>/
  lab.conf
  <node>.startup
  <node>/                         # the node's files and/or generated FRR files
    etc/frr/daemons
    etc/frr/frr.conf
    etc/frr/vtysh.conf
  roles.conf                      # node roles, read by simulate.sh, run_connection_tests.py, zombies_*.py
  shared/                         # created/used by runtime tools
```

Node directory contents follow Katharà's filesystem conventions; see the
[lab directory manual](https://www.kathara.org/man-pages/kathara-lab-dirs.7.html).

## Measurement contracts

`scripts/run_connection_tests.py` launches `skf.measurements`, which runs an
embedded Python program inside each client via
`docker exec`. That program returns JSON for ICMP, TCP, and application results.
Timing inside the client is separate from host command execution time. Preserve
that boundary when adding metrics: Docker process startup is not network RTT.

One thread per available client runs each round. Results are written to CSV and
per-client logs after collection. Keep the embedded measurement fields, fallback
error rows, CSV field list, report functions, and [schema documentation](results.md)
consistent when changing output.

The service writes both event snapshots and periodic samples. Counters are
cumulative for the service process; scenario summaries count events separately.
The proxy currently logs decisions as text and does not use its copy of
`server_metrics.py`.

The simulator writes temporary `/shared/.simulate_<node>.sh` scripts and checks
an `__SIM_RC__:<code>` marker from their output. The marker distinguishes command
completion inside the node from a successful host-side Katharà invocation.
Cleanup collects metrics and removes temporary scripts, then cleans the lab only
if the runner started it and `--keep-running` is off.

## Checks for changes

The current checkout has no `tests/` suite. Its repository checks need PyYAML
and run without Docker or Katharà:

```bash
python3 scripts/check.py
```

This checks Python and Bash syntax, command imports and help, validation and
generation of every YAML example, and simulator dry runs for `dos_lab` and
`mitigation`. Generated files go to a temporary directory; existing labs,
results and logs are left in place. GitHub Actions runs this same command on
Python 3.10 and 3.12.

These are smoke checks, not a replacement for semantic regression tests or
container integration tests. When a test suite is added, keep it under a
top-level `tests/` directory and import from the installed `skf` package.

Generate into a temporary directory to inspect changes without overwriting labs:

```bash
docs_lab_dir=$(mktemp -d /tmp/skf-check.XXXXXX)
./skf generate dos_lab --output-dir "$docs_lab_dir"
bash simulate.sh "$docs_lab_dir/dos_lab" full --dry-run
```

Dry runs verify local assumptions and remote shell syntax, not container startup,
application behavior, or routing convergence. For runtime changes, also run an
appropriate baseline or controlled experiment and examine its logs and metrics.
Container discovery for a selected lab uses Katharà's labels. Different labs
can reuse node names, but runs sharing a lab or a results basename are not
protected by locks. Standalone measurements without a selected lab still use
name-based container lookup.

When adding a YAML key, add it to `dictionary.yml`, use it in the Parser or the
translator, and document it in the configuration reference. When modifying a load script, keep its
controller/agent argument protocol consistent and update the variant guide.
