# Running experiments

[Back to README](../README.md) · [Results](results.md) · [Troubleshooting](troubleshooting.md)

Complete the [setup](../README.md#setup) and activate the Python environment.
Run the examples from the repository root. With an editable installation, use
`skaf`; otherwise use `./skaf`.

`skaf run <lab> --mode baseline|attack|full [options]` invokes
`scripts/simulate.sh`, passing the experiment options along. `<lab>` may be a
generated lab or a YAML configuration; the CLI generates a missing lab first.
`skaf results <generated-lab-name>` displays its saved reports afterwards.

Without an experiment mode, `skaf run <lab>` only starts the lab and works with
all supplied topologies. An experiment additionally needs a server, an attacker
and zombies, including in baseline mode.

## Start a lab without an experiment

```bash
skaf run client-router-server --no-terminals
skaf stop client-router-server
```

`--no-terminals` (alias `--noterminals`) suppresses node terminals. Omit it to
use Katharà's terminal settings. A plain lab start does not run measurements or
automatically clean up. `skaf stop` retains generated files and saved results.

The CLI searches for an existing generated lab first. To check whether a YAML
file is newer than the generated `lab.conf`, pass its path explicitly. A warning
does not regenerate the lab; use `skaf generate <config> --force` after stopping
it. Changes inside imported `files` directories are not detected by this check.

## Automated workflow

```bash
skaf run dos_lab --mode full
skaf run dos_lab --mode baseline
skaf run dos_lab --mode attack
```

For direct invocation, the syntax is
`bash scripts/simulate.sh [LAB] [full|baseline|attack] [options]`.
The root `./simulate.sh` forwards to this script. The direct simulator accepts
a generated directory containing `lab.conf`, or a name under this repository's
`labs/`; it does not accept YAML filenames or generate missing labs. `--mode`
is equivalent to the positional mode; `dos` is an alias for `attack`.

| Mode | Measurements |
| --- | --- |
| `full` (direct simulator default) | Baseline, then measurements while starting the timed load |
| `baseline` | Baseline only; the runner does not start load agents or dispatch an attack |
| `attack` / `dos` | Load measurements only, stored with scenario name `dos` |

The direct simulator defaults to lab `mitigation` and mode `full` (unless
`SIM_MODE` is set). The CLI requires a lab argument and an experiment mode;
`skaf run mitigation` alone starts the lab without measurements.

The simulator finds its nodes through the `roles` key of the YAML, which the
generator writes to `roles.conf` in the lab folder:

| Role | Used as | Without roles |
| --- | --- | --- |
| `server` | node running `service.py`, sampled with Docker stats (`--server`) | node named `server` |
| `proxy` | public endpoint tested by clients and load agents (`--target`) | the server |
| `attacker` | controller running `attacker.py` | node named `attacker` |
| `zombie` | load agents running `zombie.py` | nodes named `zombie*` |
| `client` | measuring clients (`--clients`) | nodes named `pc_*` or `pc-*` |

In `dos_lab` the target is therefore `server`; in `mitigation` it is `proxy`,
while the measured application server is still `server`. Command-line options
override the roles.

For `server`, `proxy` and `attacker`, the first matching node in `lab.conf`
order is selected. For clients and zombies, all nodes with the corresponding
role are selected. Name-based fallback applies when that role has no matches.

For every mode, the simulator requires a server node with `service.py`, an
attacker node with `attacker.py`, at least one zombie node with `zombie.py`, and
client nodes. This also applies to baseline and dry-run modes.
Nodes and addresses are read from `lab.conf` and the first `ip address add`
command for an `ethN` interface in each `.startup` file. Target IPs must match
one of those first addresses; secondary interfaces are not selectable by IP
through the simulator.

The runner:

1. Resolves nodes, selects a simulation number, and rewrites the generated
   attacker's `zombies.txt` from the discovered zombie addresses.
2. Starts Katharà without terminals unless `--no-start` is set.
3. Ensures the TCP service is listening and waits for every selected client to
   ping the target.
4. Runs the requested measurements and samples server container resources.
5. Copies server metrics, prints reports, and optionally creates PNG plots.
6. Cleans up containers it started unless `--keep-running` is set.

Routing readiness requires ICMP reachability. It does not test a proxy's backend
connection or establish that the application will return `pong`.

## Options and environment variables

Command-line options override their corresponding environment variables. Boolean
environment variables use `0` or `1`.

| Option | Default | Environment variable | Purpose |
| --- | --- | --- | --- |
| `--mode MODE` | `full` | `SIM_MODE` | Select measurement phases |
| `--target NODE_OR_IP` | node with role `proxy`, else the server | `SIM_TARGET` | Client and load target |
| `--server NODE` | node with role `server`, else `server` | `SIM_SERVER` | Service and resource-metrics node |
| `--port N` | `9000` | `SIM_PORT` | Target TCP port and simulator-started service port |
| `--clients "pc_a1 pc_a2"` | Nodes with role `client`, else nodes starting `pc_` or `pc-` | `SIM_CLIENTS` | Space-separated client list |
| `--attempts N` | `10` | `SIM_ATTEMPTS` | Simultaneous rounds per client |
| `--timeout N` | `3` | `SIM_TIMEOUT` | Timeout for individual client measurements, in seconds |
| `--delay N` | `1` | `SIM_DELAY` | Seconds between rounds; may be fractional |
| `--startup-wait N` | `25` | `SIM_STARTUP_WAIT` | Wait after starting the lab |
| `--attack-connections N` | `40` | `SIM_ATTACK_CONNECTIONS` | Requested connections per zombie |
| `--attack-duration N` | `60` | `SIM_ATTACK_DURATION` | Requested load duration, capped at 90 seconds |
| `--attack-start-delay N` | `1` | `SIM_ATTACK_START_DELAY` | Delay before dispatching load during the `dos` phase |
| `--connect-timeout N` | `60` | `SIM_CONNECT_TIMEOUT` | Timeout for a Katharà remote command |
| `--connect-retries N` | `3` | `SIM_CONNECT_RETRIES` | Remote-command attempts |
| `--routing-timeout N` | `120` | `SIM_ROUTING_TIMEOUT` | Maximum wait for client reachability |
| `--simulation N` | Next available number | `SIM_SIMULATION` | Explicit positive result-directory number |
| `--no-start` | Off | `SIM_NO_START` | Reuse an already running lab |
| `--keep-running` | Off | `SIM_KEEP_RUNNING` | Keep a lab started by this run alive afterward |
| `--plot` | Off | `SIM_PLOT` | Generate connection-metric plots |
| `--dry-run` | Off | `SIM_DRY_RUN` | Validate local prerequisites and print actions without running the lab |

The port must be 1–65535. Attempts, measurement timeout, connection counts, load
duration, remote-command timeout/retries, and routing timeout must be positive
integers. Startup wait and attack-start delay may be zero. Use a nonnegative
number for the delay between rounds.

For example, reduce the clients and round count during exploration:

```bash
./simulate.sh dos_lab full --clients "pc_a1 pc_b1" --attempts 5
```

The supplied timed agents cap the effective count at **100 connections per
zombie**, even though the controller accepts up to 1,000. Workers start gradually
and reconnect in roughly eight-second cycles. Requested connections are not a
guarantee of that many successful or simultaneously active server connections.

The measurement phase and the load duration are independent. The runner waits
for the controller to send commands, not for every agent's load duration to
expire. A short run may stop the lab while load is still active; a long run may
include post-load recovery. The `dos` phase starts before the delayed attack, so
its first rows may be pre-load measurements. Interpret timestamps and logs
alongside the scenario label.

## Lab lifecycle and repeat runs

To inspect a lab after a baseline, then reuse it for a load run:

```bash
./simulate.sh dos_lab baseline --keep-running
./simulate.sh dos_lab attack --no-start
bash scripts/stop.sh labs/dos_lab
```

`--no-start` leaves the existing lab running on completion or failure, regardless
of `--keep-running`. Otherwise, cleanup runs on normal exit and caught failures
or interrupts. `--keep-running` preserves a lab even after an error for inspection.
Stopping the lab ends remaining load agents. Baseline mode on an existing lab
does not stop load left by a previous experiment.

Each invocation normally chooses one greater than the highest existing
`simulation_<number>` directory for that lab. Both phases of a `full` run share
the same number. Reusing `--simulation N` overwrites matching scenario CSVs and
logs, and the simulator resets its server/container metrics files. Other old
files in that directory may remain. Use automatic numbering for fresh runs.

At startup, the simulator truncates `shared/server_metrics.csv` even when reusing
a lab. An existing service keeps its in-memory counters, so clean lab starts are
preferable when comparing independent runs. Containers are looked up by the
labels Katharà puts on them (`lab_hash`, `name`), which scopes discovery to the
selected generated lab. Still run one experiment at a
time on the same lab: run-number selection has no locking. Different generated
directories with the same basename also share a results namespace.

## Standalone measurements

`scripts/run_connection_tests.py` measures an already running service. It does not start
the lab, server, proxy, load agents, or server resource sampler.

Interactive mode prompts for the lab and measurement settings:

```bash
python3 scripts/run_connection_tests.py --lab dos_lab
```

For automation, supply `--non-interactive` and explicit settings (`--target` may
be omitted when the lab declares a `server` or `proxy` role):

```bash
python3 scripts/run_connection_tests.py --lab dos_lab --target server --port 9000 \
  --clients "pc_a1 pc_b1" --scenario baseline \
  --attempts 10 --timeout 3 --delay 1 --non-interactive
```

This command requires a running `dos_lab`; one way to prepare it is
`./simulate.sh dos_lab baseline --keep-running`. Stop it afterward with
`bash scripts/stop.sh labs/dos_lab`.

| Option | Standalone behavior |
| --- | --- |
| `--lab NAME_OR_PATH` | Select a generated lab; otherwise infer it from the current directory or `labs/`, prompting if necessary |
| `--target NODE_OR_IP` | Node names are resolved from `.startup` files. If omitted, the node with role `proxy`, else the node with role `server`, from the lab's `roles.conf`; without either, required in noninteractive mode |
| `--port N` | Required in noninteractive mode; interactive default 9000 |
| `--clients LIST` | Space- or comma-separated names; otherwise the selected lab's nodes with role `client`, then its nodes named `pc_*` or `pc-*`. If no candidates are found, fall back to running `pc_*` names, then `pc_a pc_b pc_c` |
| `--scenario NAME` | Output label, default `baseline`; use a simple filename-safe name |
| `--attempts N`, `--timeout N`, `--delay N` | Defaults 10 rounds, 3 seconds, and 1 second |
| `--simulation N` | Explicit positive number; default next available for this lab |
| `--output-dir PATH` | Parent for `results/` and `logs/`; defaults to the current directory (advanced option, omitted from help) |
| `--non-interactive` | Suppress prompts; otherwise prompts still appear even when options are supplied |

Unlike the installed CLI, standalone lab-name discovery follows the current
working directory. Run it from the repository root or pass an absolute lab
path. With a selected lab, only containers belonging to that lab are measured,
including when client names came from the fallback. Without a selected lab,
container lookup matches node names across running containers.

All selected clients run concurrently within each round. The next round starts
after the previous one completes and the delay has elapsed. Missing containers
are logged and skipped; the run fails if none are found. A completed command can
return exit status 0 even when application requests fail: inspect the report's
availability and error counts.

The included service sends a menu on connection. Sending `1\n` returns `pong`,
`2\n` returns server information, and `3\n` closes the connection. The measurement
client always uses option 1 and counts success only when it receives `pong`.

## Service and proxy settings

Set these variables in a node's YAML startup command and regenerate the stopped
lab. Exporting them on the host does not automatically pass them into an existing
container process. If the simulator finds no running service, it launches one
with its selected port, `SERVICE_MAX_ACTIVE=20`, and `SERVICE_BACKLOG=20`.
It does not start or repair the proxy; the mitigation YAML starts that process.

| Service variable | Default in `service.py` | Meaning |
| --- | --- | --- |
| `SERVICE_PORT` | `9000` | Listening TCP port on `0.0.0.0` |
| `SERVICE_BACKLOG` | `40` | Listen backlog; example YAML and simulator use 20 |
| `SERVICE_MAX_ACTIVE` | `20` | Application connection slots |
| `SERVICE_CLIENT_TIMEOUT` | `10` | Seconds to wait for the client's selection |
| `SERVICE_METRICS_PATH` | `/shared/server_metrics.csv` | Structured event/sample CSV |
| `SERVICE_METRICS_SCENARIO_PATH` | `/shared/server_metrics_scenario` | File containing the current scenario label |
| `SERVICE_METRICS_INTERVAL` | `1` | Periodic sample interval in seconds, with a 0.1-second minimum |

The service sends `BUSY` when no slot is available. Accepted connections use a
worker thread and release their slot when closed. Localhost readiness probes are
excluded from its connection counters.

| Proxy variable | Default | Meaning |
| --- | --- | --- |
| `PROXY_LISTEN_HOST`, `PROXY_LISTEN_PORT` | `0.0.0.0`, `9000` | Public listening endpoint |
| `PROXY_BACKEND_HOST`, `PROXY_BACKEND_PORT` | `10.30.2.10`, `9000` | Backend destination |
| `PROXY_BACKLOG` | `64` | Listen backlog |
| `PROXY_MAX_ACTIVE` | `32` | Global concurrent connection limit |
| `PROXY_MAX_PER_SOURCE` | `2` | Concurrent connections per source IP |
| `PROXY_CONNECT_TIMEOUT` | `2` | Backend connection timeout in seconds |
| `PROXY_IDLE_TIMEOUT` | `12` | Relay inactivity timeout in seconds |

The proxy sends `RATE_LIMITED` when capacity is exhausted and
`BACKEND_UNAVAILABLE` when it cannot connect to the backend. It relays TCP bytes
without parsing the application's protocol. Source limits count IP addresses,
so clients sharing an address also share that limit. The proxy writes a text log
to `/tmp/reverse_proxy.log` in the supplied topology; it does not emit the service
metrics CSV.

Changing `--port` alone does not reconfigure an already running service or the
proxy. Keep the YAML service/proxy ports and the measurement port consistent.

## Stop and remove generated data

`bash scripts/stop.sh labs/dos_lab` runs `kathara lclean` in that directory. It removes
the lab containers while retaining the generated directory and saved results.
`scripts/start.sh` and `scripts/stop.sh` take directory paths; they do not resolve configuration
names automatically.

`./scripts/del_lab.sh` deletes generated labs, and `./scripts/clear_results.sh` deletes saved
measurements. Both work only inside this repository, list what they will delete
and ask for confirmation; `--yes` skips the question (required without a
terminal). Neither uses `sudo`.

| Command | Deletes |
| --- | --- |
| `./scripts/del_lab.sh dos_lab` | `labs/dos_lab` (a name or a path; several at once) |
| `./scripts/del_lab.sh --all` | every lab under `labs/` |
| `./scripts/clear_results.sh dos_lab` | `results/dos_lab` and `logs/dos_lab` |
| `./scripts/clear_results.sh --all` | the whole `results/` and `logs/` folders |

`scripts/del_lab.sh` refuses a folder outside `labs/` or without `lab.conf`.
When `kathara` is available, it also refuses a lab whose stopped state cannot
be confirmed with `kathara linfo`; without that executable, this runtime check
is skipped. Stop the lab first with `skaf stop <lab>` or
`bash scripts/stop.sh <lab-directory>`. If some files cannot be removed, for example files created by a
container as another user, it says so and leaves the removal to you.
`scripts/clear_results.sh` accepts only lab names, never paths. Copy the measurements
you want to keep before using these helpers.

The root `labs/`, `results/` and `logs/` folders are listed in `.gitignore` and
excluded from normal Git additions. Custom output directories are outside the
scope of these cleanup helpers and may need their own ignore rules.
