# Troubleshooting

[Back to README](../README.md) · [Configuration](configuration.md) · [Experiments](running-experiments.md)

From the repository root, start with validation and an execution preview.
Use `./skaf` instead of `skaf` if you have not installed the checkout:

```bash
skaf validate dos_lab
skaf run dos_lab --mode baseline --dry-run
```

The CLI generates the lab if it is missing; this writes files even with
`--dry-run`. The subsequent simulator dry run checks the local layout and
generated remote shell syntax without starting containers. It does not check
Docker, container images, live routes, or service availability. Directly
running `bash scripts/simulate.sh dos_lab baseline --dry-run` requires an
already generated lab.

## Setup and generation

| Symptom | What to check |
| --- | --- |
| `Permission denied` when running a script | The copy lost the executable bits: run `chmod +x skaf simulate.sh generate_lab.py scripts/*.sh scripts/*.py` from the repository root, or call the script through `bash` or `python3`. |
| `PyYAML is not installed` | Activate `.venv` and run `python3 -m pip install PyYAML`. |
| `skaf: command not found` | Activate the environment where you ran `python3 -m pip install -e .`, or use `./skaf` from the repository root. |
| Import errors after moving the checkout or changing its layout | Run `python3 -m pip install -e .` again. Source modules are under `src/skf/`; direct tools are under `scripts/`. |
| `No module named skf` with `python3 -m skf` | Install the checkout in editable mode, or run `PYTHONPATH=src python3 -m skf --help` from the repository root. The `./skaf` launcher handles this path automatically. |
| Python syntax/type-annotation errors | Use Python 3.10+ on the host and for the supplied container scripts. |
| `kathara`, `docker`, or `timeout` not found | Complete setup and check `PATH`. The simulator expects Linux/GNU utilities and Katharà's Docker backend. |
| Docker daemon or socket permission error | Verify `docker ps` works as the same user. Check Docker installation/service and user access using the official installation instructions. |
| `start.sh` cannot open terminal windows | Configure an available terminal in Katharà, or run `kathara lstart --noterminals` from the generated lab directory. The simulator already uses this headless mode. |
| Configuration not found | Use a filename stem with its exact case, such as `multi_AS`, or pass `configs/multi_AS.yml`. |
| Lab directory already exists | Stop it, then use `--force` to replace it. |
| Generation failed during the final rename | Inspect `labs/.<lab.name>.old` and `labs/.<lab.name>.new` (or the selected output directory). Preserve any backup before retrying; the generator removes leftovers at the next invocation. |
| Lab not found after generation | Look at YAML `lab.name`, not just its filename: `Test1` creates `labs/test`, and `multi-area` creates `labs/Test1_multi_area`. |
| `'lab_name' belongs to the previous syntax` | The file uses the old syntax; the message says what replaces each key. See the [configuration reference](configuration.md). |
| `skaf generate` rejects `--validate-only` | Use `skaf validate <config>`. `--validate-only` belongs to `scripts/generate_lab.py` and the root compatibility launcher. |
| `skaf run <lab> --dry-run` rejects the option | Add `--mode baseline`, `--mode attack` or `--mode full`; a plain lab start has no dry-run mode. |
| Baseline says attacker or zombies are missing | Every simulator mode requires an experiment topology. For a simple client/server lab, use `skaf run <lab>` and then `scripts/run_connection_tests.py`. |

## Missing service or load files

The experiment labs copy these files through the nodes' `files` keys. To
regenerate an existing stopped lab:

```bash
skaf generate dos_lab --force
```

Check that `labs/dos_lab/server/service.py`, its sibling `server_metrics.py`,
`attacker/attacker.py`, and each `zombie_*/zombie.py` exist. Startup commands run
inside containers, so host-relative paths such as `configs/server/service.py`
will not work there. Check the files actually mounted in `/hostlab` and `/shared`.

A node's `files` folder is visible in its container both as `/hostlab/<node>/`
and copied into the root: `zombie_1/zombie.py` is `/hostlab/zombie_1/zombie.py`
and `/zombie.py`. The example labs start their agents from `/hostlab/<node>/`;
the simulator searches both places and starts the agents when needed.

## Routes and mitigation

`Routing did not become ready` means at least one client could not ping the
selected target within `--routing-timeout`. Use `--keep-running` on a diagnostic
run to retain containers after failure. Inspect a client and router from the lab
directory:

```bash
cd labs/dos_lab
kathara exec pc_a1 "ip route"
kathara exec pc_a1 "ping -c 1 10.30.1.10"
kathara exec r1 "vtysh -c 'show ip route'"
kathara exec r1 "vtysh -c 'show ip ospf neighbor'"
kathara exec r1 "vtysh -c 'show bgp summary'"
```

Quote the whole command: without quotes, options such as `-c` or `-n` are read
by `kathara exec` itself and the command fails.

Check matching collision domains, interface addresses, default gateways, the
networks listed in each router's `ospf`, `rip` and `bgp` sections, and the
generated `<router>/etc/frr/frr.conf`. A network in `bgp.networks` is announced
only when the router has a route to it. Increase `--startup-wait` or `--routing-timeout`
when the configuration is correct but convergence is slow. ICMP filtering also
prevents the simulator from passing its readiness check.

In mitigation the simulator targets the node with role `proxy`. The private backend
`10.30.2.10` is not routed from the clients; the public proxy is `10.30.1.10`.
The simulator does not start the proxy on demand. Inspect its startup and backend
reachability if clients can ping the proxy but cannot obtain `pong`.

## Inspect running services

From the generated lab directory:

```bash
kathara exec server "tail -n 40 /tmp/service.log"
kathara exec zombie_1 "tail -n 40 /tmp/zombie.log"
```

In the mitigation lab, also run:

```bash
kathara exec proxy "tail -n 40 /tmp/reverse_proxy.log"
```

The simulator's `kathara exec ... did not return a command result` error means it
did not receive its completion marker. Check that the node is running, `/shared`
is mounted, and the shell command can execute. For slow container startup, tune
`--connect-timeout` and `--connect-retries`.

## Unexpected measurements

| Symptom | Likely explanation or next step |
| --- | --- |
| TCP succeeds but the application fails | `BUSY`, `RATE_LIMITED`, `BACKEND_UNAVAILABLE`, or an incompatible service can yield `pong_not_received`. Inspect application/proxy logs. |
| No availability drop during `dos` | Check controller output and agent logs for actual dispatch. Also check whether the measurement window ended before load started, or extended past its duration. |
| Baseline is already overloaded | An earlier run may have left agents active with `--keep-running` or `--no-start`. Stop and restart the lab for an independent baseline. |
| `STOP` is rejected | The zombie runs an old agent without `STOP`: regenerate the lab (`skaf generate <config> --force`) or restart the agents with `python3 scripts/zombies_start.py --restart`. See [load-script variants](../attacks/README.md). |
| Fewer rows than clients × attempts | Clients whose container is not running in this lab are skipped. Inspect the main connection-test log. |
| Server metrics missing | Check `/tmp/service.log`, availability of `/shared`, metrics environment variables, and write permissions. An already listening process may not be the instrumented service. |
| Server counters seem to include earlier runs | Reusing a running service resets the CSV, not its in-memory counters. Restart the lab for fresh counters. |
| No container resource statistics | Check Docker access, server container discovery, and whether `server_container_metrics.csv` has data beyond its header. |
| CLI says a lab is stopped although containers may exist | First check `docker ps`. Container lookup returns no matches when Docker is unavailable, so that message alone does not distinguish a stopped lab from a Docker-access failure. |
| Direct report shows the wrong lab | With no CSV path, `scripts/show_connection_results.py` searches the current `results/` by modification time. Supply the exact path or use `skaf results <generated-lab-name>`. |
| `skaf results` cannot find a run | Use the generated lab name, not the YAML stem, and check the repository's `results/`. Standalone measurements default to the working directory; read external output with the direct report scripts. |
| Plot generation fails | Install Matplotlib in the active environment. On a headless host, run with `MPLBACKEND=Agg`. |
| Wireshark is present | The YAML has a `capture` section. Use `--capture none` to generate without it. |
| Wireshark GUI unavailable | Check that its container started and host port 3000 is free. Wait for the image's web desktop to finish starting and inspect its logs; the CLI's 20–30 s message is an estimate. |
| Wireshark shows no packets | Capture on the right interface: the n-th network in `capture.networks` is `eth<n-1>` in the Wireshark node (the generator prints the mapping); the last interface is the host bridge. |

To stop a retained lab, return to the repository root and run
`bash scripts/stop.sh labs/dos_lab` (or the corresponding lab directory). This leaves
saved result files intact.
