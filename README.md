# SKaF — Simple Katharà Framework

SKaF turns YAML network descriptions into Katharà labs and provides tools to
measure how a TCP service behaves before and during controlled denial-of-service
(DoS) experiments. Use it to explore routing, compare service availability, and
study a TCP proxy that limits concurrent connections.

The project is a collection of Python and Bash command-line tools. Katharà runs
the virtual network; SKaF generates its configuration, coordinates experiments,
and produces CSV files, text reports, and optional plots.

The interface, command-line messages and project documentation are in English.

## Repository layout

Start with `./skaf --help`. Edit lab definitions in `configs/`; framework code
lives in `src/skf/` and direct command-line tools in `scripts/`.

```text
SKaF/
  skaf                     main command (also available after pip install -e .)
  pyproject.toml          package metadata and dependencies
  src/skf/               Python package: CLI, labs, containers, measurements
    generator/           YAML dictionary, validation and lab generation
    reports/             connection and server reports
    agents/              host helpers for the manual load workflow
    web/                 skaf ui: editor server and the built page (static/)
  frontend/              sources of the editor page (React, React Flow)
  scripts/               direct commands, shell automation and local checks
  configs/               example YAML labs and files copied into their nodes
  attacks/               alternative in-container load implementations
  docs/                  guides and local reference documents
  labs/                  generated labs (ignored by Git)
  results/               experiment CSVs and plots (ignored by Git)
  logs/                  experiment logs (ignored by Git)
```

The root `generate_lab.py` and `simulate.sh` are compatibility launchers.
See the [direct tools](scripts/README.md)
and [documentation index](docs/README.md).

## Features

- Describe hosts, routers, interfaces, collision domains, static routes, node
  files, and startup commands in YAML with a closed vocabulary: every allowed key
  is listed in a dictionary, and anything else is an error with a suggestion.
- Assign interface addresses explicitly or with `ip: auto`, using declared
  subnets and an optional pool of `/30` point-to-point networks.
- Describe routing explicitly: OSPF router IDs, areas and area types (stub,
  totally stub, NSSA), RIP networks, and BGP AS numbers, router IDs, neighbors and
  announced networks. Gateways, session addresses, and redistribution are derived
  from the topology.
- Generate FRRouting (FRR) configuration for OSPF, multi-area OSPF, RIP, BGP, and
  combinations of these protocols.
- Check addresses, subnets, gateways, and routing consistency before creating
  files, collecting diagnostics with their line and column.
- Attach a Wireshark node to selected networks.
- Run baseline and load experiments with simultaneous requests from multiple
  clients, including automatic startup, routing checks, and cleanup.
- Measure ICMP round-trip time, TCP connection time, application response time,
  availability, server connections, and server container resources.
- Compare a directly exposed service with a service behind a connection-limiting
  proxy.

Load experiments are intended for the generated, authorized lab network. The
measurement client uses the included service's `1\n` / `pong` protocol; it is not
a general HTTP benchmark.

## Setup

Run the commands below from the repository root. The automation expects a Linux
environment with Bash 4 or newer, GNU command-line tools (including `timeout`),
Python **3.10 or newer**, and Katharà using its **Docker backend**. The measurement
tools call Docker directly, so using a different Katharà backend is insufficient.

Install Katharà and Docker using the
[official Katharà installation guide](https://github.com/KatharaFramework/Kathara/wiki/Installation-Guides).
The user running SKaF must be able to run both `kathara` and `docker ps`.

Create a Python environment and install this checkout in editable mode. This
installs PyYAML and makes the `skaf` command available in the environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e .
skaf --help
```

The Python module is still named `skf`; `skaf` is the command to use in a shell.
When updating an environment with the old `skf` installation, run
`python3 -m pip uninstall skf` and then `python3 -m pip install -e .` to remove
the old command.

For PNG plots, install the optional plotting dependency:

```bash
python3 -m pip install -e '.[plots]'
```

Keep the checkout in place: the CLI uses its `configs/`, `scripts/` and data
folders. After moving the checkout or changing its package layout, repeat the
editable installation. A standalone wheel does not include the example labs
or shell tools.

To work without installing SKaF, install PyYAML with
`python3 -m pip install PyYAML` and replace `skaf` with `./skaf` in commands run
from the repository root. The direct Python launchers in `scripts/` also work
without installing the package. Matplotlib remains optional for plots.

The entry-point scripts are executable in the repository. If a copy lost the
permissions (for example after extracting an archive), restore them with:

```bash
chmod +x skaf simulate.sh generate_lab.py scripts/*.sh scripts/*.py
```

Check the tools before running a lab:

```bash
python3 --version
python3 -c 'import yaml; print(yaml.__version__)'
kathara --version
docker ps
```

Generation and YAML validation only need Python and PyYAML. Text reports use the
Python standard library. Lab execution needs Docker images: hosts default to
`kathara/base`, routing devices to `kathara/frr`, and optional Wireshark to
`lscr.io/linuxserver/wireshark`. Initial image downloads require network access.
Client and service images must contain Python 3; clients also need `ping`.

## The `skaf` command

| Command | What it does |
| --- | --- |
| `skaf validate configs/dos_lab.yml` | check a lab file and print diagnostics with line and column |
| `skaf generate configs/dos_lab.yml` | validate and write the Katharà lab to `labs/<lab.name>/` |
| `skaf run configs/Test1.yml` | start any lab with Katharà (`--no-terminals` opens no terminal); the lab is generated first if it is missing or older than its file |
| `skaf run dos_lab --mode baseline` | run an experiment on a lab with server, attacker and zombies (options as for `simulate.sh`) |
| `skaf stop dos_lab` | stop a running lab |
| `skaf ui` | draw, validate, save and generate labs in a local web editor ([guide](docs/editor.md)) |
| `skaf results` | list labs with saved results |
| `skaf results dos_lab` | reports of the highest-numbered simulation of a lab (`--list`, `--simulation N`, `--plot`) |

A lab file can be given as a path or as a name in `configs/`; a generated lab as
a name in `labs/` or as a path. `skaf run` and `skaf stop` accept both: for a lab
file they use `labs/<lab.name>`, and a lab file wins over a generated lab of the
same name. `skaf run` generates the lab when it does not exist yet, and generates
it again when the lab file, or a node's `files` folder, changed after it, unless
the lab is running (stop it first). `skaf stop` never regenerates. The root `generate_lab.py` and `simulate.sh` remain available.
Other direct commands now live in `scripts/`, for example
`python3 scripts/show_connection_results.py <csv>`, and share the same package.

## First experiment

Validate and generate the supplied lab. The nodes' `files` keys include the
application and load-agent files stored next to the YAML configuration.

```bash
skaf validate dos_lab
skaf generate dos_lab
```

This creates `labs/dos_lab/`.

Preview the workflow, then run a baseline with no generated attack traffic:

```bash
skaf run dos_lab --mode baseline --dry-run
skaf run dos_lab --mode baseline
```

The simulator starts the lab without terminals, ensures the server is listening,
waits for routes, measures all eight `pc_*` clients, prints reports, and cleans up
the lab containers. It leaves generated files and results on disk. By default,
each client makes one request in each of ten simultaneous rounds.

For a baseline followed by a controlled load experiment in the same run:

```bash
skaf run dos_lab --mode full --plot
skaf results dos_lab
```

Omit `--plot` if Matplotlib is not installed. New runs receive an incrementing
directory under `results/dos_lab/`, such as `simulation_0001/`; `skaf results`
shows the latest one. The load scenario is named `dos` in filenames even though
the command-line mode is `attack`.

To compare the mitigation topology:

```bash
skaf generate mitigation
skaf run mitigation --mode full --plot
```

The simulator reads the node roles written by the generator: in this topology the
node with role `proxy` becomes the target, and the backend with role `server` is
the measured application server.

## Working with a network manually

For a small routing example without the experiment runner:

```bash
skaf run Test1
```

`skaf run` generates the lab if needed and starts it, with one terminal per node
as configured in Katharà (`--no-terminals` for none). The output directory uses
the YAML's `lab.name`, which is `test` in this example.
To inspect a node, open a terminal in the generated directory:

```bash
cd labs/test
kathara connect pc_a
```

Inside `pc_a`, try `ping -c 3 10.0.2.10`, then `exit`. Return to the repository
root and stop the lab:

```bash
cd ../..
skaf stop test
```

## Generated files

The default workflow writes to three folders at the repository root. They are
listed in `.gitignore` and excluded from normal Git additions:

| Folder | Written by | Contents |
| --- | --- | --- |
| `labs/<lab.name>/` | `skaf generate` (or `generate_lab.py`) | the Katharà lab: `lab.conf`, startup files, node folders, `roles.conf` |
| `results/<lab>/simulation_<n>/` | `skaf run` (`simulate.sh`), `scripts/run_connection_tests.py` | connection CSVs, server metrics, plots |
| `logs/<lab>/` | `scripts/run_connection_tests.py` | measurement logs, one folder per client |

Keep the sources in `configs/` and regenerate a lab with `--force` rather than
editing it. `scripts/del_lab.sh` and `scripts/clear_results.sh` remove these folders; see
[Running experiments](docs/running-experiments.md#stop-and-remove-generated-data).

`skaf generate --output-dir` can place labs elsewhere. Standalone measurements
write `results/` and `logs/` under the current working directory unless
`--output-dir` is given; `--plot-output` can also place a plot elsewhere. These
custom paths are not covered by the repository's default cleanup commands.

## Documentation

| Guide | What it covers |
| --- | --- |
| [Example configurations](configs/README.md) | Available topologies, their output names, and sample limitations |
| [Configuration reference](docs/configuration.md) | YAML syntax, OSPF/RIP/BGP sections, derived values, validation rules, and Wireshark |
| [Graphical editor](docs/editor.md) | `skaf ui`: drawing labs, saving them in `configs/`, generating them |
| [Running experiments](docs/running-experiments.md) | Simulator options, manual tests, lifecycle, and service settings |
| [Results and metrics](docs/results.md) | Output files, CSV columns, reports, and interpretation |
| [Troubleshooting](docs/troubleshooting.md) | Setup failures, routing, missing services, and unexpected results |
| [Load-script variants](attacks/README.md) | Timed agents versus agents that require an explicit stop |
| [Development notes](docs/development.md) | Code layout, CI, extension points, and checks for changes |

The CLI subcommands and the main direct tools provide help:

```bash
skaf --help
skaf generate --help
./scripts/simulate.sh --help  # options for skaf run <lab> --mode MODE
python3 scripts/run_connection_tests.py --help
```

## License

SKaF is distributed under the [GNU General Public License v3.0](LICENSE).
