# Configuration reference

[Back to README](../README.md) · [Example catalog](../configs/README.md)

An SKaF file describes a Katharà lab in YAML with a closed vocabulary: every
allowed key is listed in [`src/skf/generator/dictionary.yml`](../src/skf/generator/dictionary.yml)
and summarized here. Any other key is an error.

## Generate or validate a lab

Commands below assume an editable installation; otherwise use `./skaf` from
the repository root. See [setup](../README.md#setup).

```bash
skaf validate Test1
skaf generate configs/Test1.yml
```

The argument is a YAML path or a configuration name, searched as `<name>.yml`
then `<name>.yaml` under `configs/`. Output goes to `labs/<lab.name>/`.
`skaf generate` takes the options below. To check a file without generating it,
use `skaf validate`, which accepts the lab argument and `--config-dir`.
`python3 scripts/generate_lab.py` and the root `python3 generate_lab.py`
compatibility launcher additionally accept `--validate-only`; their `configs`
and `labs` defaults are relative to the current directory. The `skaf` defaults
are anchored to this checkout. Explicit relative paths are relative to the
current working directory for both interfaces.

| Option | Behavior |
| --- | --- |
| `--config-dir PATH` | Where configuration names are looked up; default `configs` |
| `--output-dir PATH`, `-o PATH` | Parent directory of the generated lab; default `labs` |
| `--force` (alias `--clean`) | Replace an existing lab folder |
| `--capture SELECTION` (alias `--wireshark-networks`) | Capture networks, overriding the `capture` section: names separated by commas, `node:<name>`, `all`, or `none` |
| `--zombies manual\|disabled` | Write `zombies.txt` from `--zombies-ips`, or leave imported files unchanged (default: `disabled`) |
| `--zombies-node NODE` | Node receiving `zombies.txt`; otherwise first node with role `attacker`, then first name containing `attacker` |
| `--zombies-ips LIST` | Zombie addresses, separated by commas or spaces |

The generator writes the new lab into a hidden folder beside the destination
(`.<lab.name>.<random>.new`) and swaps it in only when it is complete. The
existing lab is first moved aside to `.<lab.name>.<random>.old`; if moving the
new one into place fails, the old one is put back. It is deleted only after the
swap succeeds. A failure at any step leaves either the old lab or the new one,
never a mix. Generations of the same lab, from `skaf generate` or from
`skaf ui`, wait for each other through a lock file, `labs/.<lab.name>.lock`. A
process killed during a generation can leave a hidden `.new` or `.old` folder
in `labs/`; it is never used and can be deleted.

Replacing a lab removes its `shared/` files. The default experiment results
live outside the lab folder. Stop a running lab before regenerating it.

## Principles

1. **Closed vocabulary.** An unknown key is an error, with a suggestion:
   `unknown key 'gatway': did you mean 'gateway'?`.
2. **One form per concept.** Each thing is written in one way.
3. **No key without effect.** Every key in the dictionary is used by the generator.
4. **Routing is explicit, the rest is derived.** Router IDs, OSPF areas and their
   types, BGP neighbors and announced networks are written by the user. Default
   gateways, session addresses and redistribution come from the topology.
5. **An escape hatch.** `frr_config` replaces the generated `frr.conf` for cases
   the dictionary does not cover.

## Minimal complete topology

```yaml
lab:
  name: my_lab
  description: Two hosts connected through a router

nodes:
  pc_a:
    interfaces: [{network: lan_a, ip: 10.50.1.10/24}]
  r1:
    type: router
    interfaces:
      - {network: lan_a, ip: 10.50.1.1/24}
      - {network: lan_b, ip: 10.50.2.1/24}
  pc_b:
    interfaces: [{network: lan_b, ip: 10.50.2.10/24}]
```

The hosts need no `gateway`: each LAN has a single router, so it is derived.
`network` names collision domains: interfaces with the same name are connected
together. Interface order gives `eth0`, `eth1`, and so on.

## Value types

| Type | Format | Example |
| --- | --- | --- |
| `name` | letter or digit first, then letters, digits, `_`, `.`, `-` | `r1`, `lan_a` |
| `cidr` | IPv4 address/prefix | `10.0.1.10/24` |
| `interface_ip` | IPv4 address/prefix or `auto` | `10.0.1.10/24`, `auto` |
| `ip` | IPv4 address without prefix | `10.0.1.1` |
| `subnet` | network/prefix, no host bits | `10.0.1.0/24` |
| `asn` | integer 1–4294967295 | `65001` |
| `area` | integer or dotted notation | `0`, `10`, `0.0.0.10` |
| `area_type` | `normal`, `stub`, `totally_stub`, `nssa` | `stub` |
| `node_type` | `host`, `router` or `switch` | `router` |
| `path` | path relative to the YAML file | `server/` |
| `text` | string; quote numbers | `"2.0"` |
| `bool` | `true` or `false` | `true` |
| `number` | positive number | `0.5` |
| `count` | non-negative integer | `2` |

A value of the wrong type is an error. Text keys need quotes around values YAML
would read as numbers: `version: "2.0"`, not `version: 2.0`.

## Lists

Fourteen keys are always lists, even with a single element: `[ ... ]` in the
compact form, or one `-` per element in the extended form. A single element
written without the list is an error (`expected a list`); for example
`startup: python3 /service.py &` must be `startup: [python3 /service.py &]` or:

```yaml
startup:
  - python3 /service.py &
```

Lists of sections: each element has its own keys, so the compact form is
`[{ ... }]`.

| Key | One element, compact form |
| --- | --- |
| `interfaces` | `interfaces: [{network: lan_a, ip: 10.10.1.10/24}]` |
| `routes` | `routes: [{to: 10.5.0.0/16, via: 10.0.1.1}]` |
| `ospf.areas` | `areas: [{id: 0, networks: [a_core]}]` |
| `bgp.peers` | `peers: [{ip: 10.0.255.6, asn: 65099}]` |

Lists of values: each element is a name or a text.

| Key | One element, compact form |
| --- | --- |
| `startup` | `startup: [python3 /service.py &]` |
| `roles` | `roles: [server]` |
| `capture.networks` | `networks: [wan]` |
| `networks` of an OSPF area | `networks: [lan_b]` |
| `rip.networks` | `networks: [rip_net]` |
| `bgp.neighbors` | `neighbors: [b1]` |
| `bgp.networks` | `networks: [lan_a]` |
| `kathara.sysctl`, `kathara.env`, `kathara.ports` | `ports: ["8080:80/tcp"]` |

Other keys take scalar values, sections or named mappings (`nodes` and
`addressing.subnets`), never a list.

## Sections

The file has two required sections, `lab` and `nodes`, and two optional ones,
`capture` and `addressing`.

**`lab`**: `name` (required, `name`; also the output folder), `description`,
`version`, `author`, `email`, `web` (all `text`, written to the `LAB_*` lines of
`lab.conf`; missing ones are not written).

**`capture`**: `networks` (required, list of `name`): the generator adds a
Wireshark node attached to those networks and publishes its GUI on
`http://localhost:3000`. In Wireshark the first network is
`eth0`, the second `eth1`, and so on; the generator prints this mapping. The
web desktop becomes available after the image has finished starting; startup
time and login behavior depend on the image. Without the section there is
no capture. `--capture` overrides it. Do not name a node `wireshark` when
capturing.

**`addressing`**: subnets for the interfaces written with `ip: auto`.

| Key | Type | Meaning |
| --- | --- | --- |
| `subnets` | map of network name → `subnet` | the subnet of a network; its interfaces may use `ip: auto` |
| `point_to_point` | `subnet` | pool split into `/30` subnets, for networks of exactly two interfaces with `ip: auto` and no subnet |

An interface with `ip: auto` gets its address from its network's subnet, which
is, in order: the one under `addressing.subnets`, the one of an interface of the
same network with an explicit `ip`, or the next free `/30` of
`addressing.point_to_point` (only for a network of two interfaces). Inside the
subnet, routers take the first free addresses in file order (`.1`, `.2`, ...);
hosts start from the tenth address (`.10` in a `/24`) when there is room,
otherwise right after the routers. Explicit addresses are never reused.

```yaml
lab:
  name: auto_example

addressing:
  point_to_point: 10.0.255.0/24
  subnets:
    lan_a: 10.10.1.0/24

nodes:
  pc_a1:
    interfaces: [{network: lan_a, ip: auto}]     # 10.10.1.10/24
  r1:
    type: router
    interfaces:
      - {network: lan_a, ip: auto}               # 10.10.1.1/24
      - {network: r1_r2, ip: auto}               # 10.0.255.1/30, from the pool
    routes: [{to: 10.10.2.0/24, via: 10.0.255.2}]
  r2:
    type: router
    interfaces:
      - {network: r1_r2, ip: auto}               # 10.0.255.2/30
      - {network: lan_b, ip: auto}               # 10.10.2.1/24, subnet from pc_b
    routes: [{to: 10.10.1.0/24, via: 10.0.255.1}]
  pc_b:
    interfaces: [{network: lan_b, ip: 10.10.2.10/24}]
```

The generated addresses appear in the `.startup` files; the generator does not
rewrite the YAML.

### Node

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `type` | `host` \| `router` \| `switch` | `host` | `router` enables IP forwarding and FRR; `switch` makes a switch with spanning tree |
| `interfaces` | list of interfaces | required | hosts and routers: at least one |
| `ports` | list of ports | required | switches only, see [Switches](#switches) |
| `stp` | `bool` | `true` | switches only: spanning tree (802.1D) |
| `image` | `text` | `kathara/base` for hosts and switches, `kathara/frr` for routers | Docker image |
| `gateway` | `ip` | derived when the LAN has a single router | hosts and routers: default route |
| `routes` | list of `{to: subnet, via: ip}` | none | hosts and routers: static routes |
| `files` | `path` | none | folder copied into the root of the container |
| `startup` | list of `text` | none | commands run at startup, after the network |
| `roles` | list of `name` | none | hosts and routers: roles for the measurement tools, written to `roles.conf`: `server`, `proxy`, `attacker`, `zombie`, `client` |
| `kathara` | section | none | native machine options, below |
| `ospf` | section | none | routers only, see [OSPF](#ospf) |
| `rip` | section | none | routers only, see [RIP](#rip) |
| `bgp` | section | none | routers only, see [BGP](#bgp) |
| `frr_config` | `text` | none | routers only: hand-written `frr.conf` |

A server is a host: what makes it a server is `files`, `startup` and `roles`.

```yaml
srv_web:
  interfaces: [{network: lan_srv, ip: 10.30.2.10/24}]
  files: srv_web/
  startup:
    - python3 /service.py > /tmp/service.log 2>&1 &
  roles: [server]
```

`files: srv_web/` copies `srv_web/` (next to the YAML) into the node folder of
the lab. Katharà copies that folder into the container root at startup, so
`srv_web/service.py` becomes `/service.py`; the lab folder is also mounted as
`/hostlab`. Python caches, `.git` and `.DS_Store` are skipped. Background
long-running commands with `&` so startup can finish.

**`kathara`** options are written to `lab.conf` with Katharà's names:
`mem` (text, `256m`), `cpus` (number, `0.5`), `ipv6` (bool), `sysctl` (list,
`net.ipv4.tcp_syncookies=1`), `env` (list, `MODE=test`), `ports` (list,
`"8080:80/tcp"`), `bridged` (bool), `num_terms` (integer).

### Interface

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `network` | `name` | `network` or `switch` | collision domain: a LAN or a direct link |
| `switch` | `name` | `network` or `switch` | switch the interface is cabled to |
| `ip` | `cidr` or `auto` | none | address and prefix, or `auto` to take one from the network's subnet (see `addressing`); without `ip` the interface is connected but not configured |

`interfaces` is always a list, even with a single interface: the position in the
list gives the name (`eth0`, `eth1`, ...), and a second interface is added
without changing the structure. These two forms are the same list:

```yaml
pc_a:
  interfaces: [{network: lan_a, ip: 10.10.1.10/24}]
```

```yaml
pc_a:
  interfaces:
    - network: lan_a
      ip: 10.10.1.10/24
```

In the compact form `[ ... ]` is the list and `{ ... }` one interface; in the
extended form each `-` starts an interface. A single interface written without
the list (`interfaces: {network: lan_a, ...}`) is an error: one form per concept.

## Switches

A switch is a node with `type: switch`: in the lab it becomes a machine whose
ports form a Linux bridge, like a real switch. Spanning tree (802.1D) is on
unless `stp: false`. Each port is a cable to one node, written on the switch
side; a node cabled to the switch says `switch:` on its interface, plus its
address. A switch has no address of its own.

| Port key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `connect` | `name` | required | node at the other end of the cable: host, router or switch |

```yaml
lab:
  name: switch_example

addressing:
  subnets:
    sw1: 10.0.1.0/24                               # the network of sw1

nodes:
  sw1:
    type: switch                                   # stp: true
    ports:
      - {connect: pc1}                             # eth0
      - {connect: pc2}                             # eth1
      - {connect: r1}                              # eth2
  pc1:
    interfaces:
      - {switch: sw1, ip: auto}                    # 10.0.1.10/24, gateway 10.0.1.1
  pc2:
    interfaces:
      - {switch: sw1, ip: auto}                    # 10.0.1.11/24
  r1:
    type: router
    interfaces:
      - {switch: sw1, ip: auto}                    # 10.0.1.1/24
      - {network: lan_b, ip: 10.0.2.1/24}
```

**The network of a switch** is named after the switch: its subnet goes under
`addressing.subnets.<switch>`, and OSPF, RIP and BGP list it by that name
(`networks: [sw1]`). `ip: auto` and the derived gateway work as on a LAN.
Switches cabled to each other make a single network, which any of their names
refers to; declare its subnet once, under one of them.

**Cables.** When a node has several cables to the same switch, the first port
that connects it pairs with its first interface on that switch, and so on; two
switches pair their ports the same way. Each cable becomes a Katharà collision
domain named `<switch>_eth<port>` (for a cable between two switches, after the
first switch in the file). A network of the file may not take one of these
names, nor a switch's name.

**Spanning tree.** At startup the ports of a switch stay blocked while spanning
tree listens and learns, about 30 seconds, as on a real switch; with cables in
a loop, it then blocks one of them. `skaf run` (and `skaf run --mode ...`)
waits until no port is still converging before returning or measuring. Routing
protocols start talking only once the switch forwards: OSPF adjacencies on a
switch's network form some seconds later. A loop of switches where some run
without spanning tree is reported as a warning: frames circle forever (a
broadcast storm), which an experiment may want.

Capturing the network of a switch with Wireshark is not supported yet. VLANs
are not available yet: every port of a switch is on its one network.

## Routing

A router runs a protocol when it has the protocol's section: `ospf`, `rip`,
`bgp`. OSPF and RIP networks name collision domains on which the router must
have an addressed interface. BGP uses neighbors or peers for its sessions;
its announced networks can also be reached through another router.

### OSPF

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `router_id` | `ip` | yes | OSPF router ID, unique among the OSPF routers |
| `areas` | list of areas | yes | the areas the router belongs to |

Each area has:

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `id` | `area` | required | `0` is the backbone |
| `type` | `area_type` | `normal` | `stub`, `totally_stub` (stub without inter-area routes) or `nssa`; the backbone is always `normal` |
| `networks` | list of `name` | required | the router's networks in this area; OSPF runs on those interfaces |

```yaml
r2:
  type: router
  interfaces:
    - {network: lan_b, ip: 10.10.2.1/24}
    - {network: r1_r2, ip: 10.0.12.2/30}
    - {network: r2_r4, ip: 10.0.24.1/30}
  ospf:
    router_id: 2.2.2.2
    areas:
      - id: 0
        networks: [r1_r2]
      - id: 10
        type: totally_stub
        networks: [lan_b]
      - id: 20
        type: stub
        networks: [r2_r4]
```

`r2` is an area border router between areas 0, 10 and 20. Every router of an
area must declare the same type: FRR needs it on all of them. In an OSPF domain
with several areas, every area must touch area 0 through a router; a domain with
a single area (for example only area 10) needs no backbone. Interfaces whose
network is not listed do not run OSPF.

### RIP

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `networks` | list of `name` | yes | the router's networks where RIP version 2 runs |

```yaml
rip:
  networks: [rip_net, lan_r]
```

### BGP

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `asn` | `asn` | yes | AS number of the router |
| `router_id` | `ip` | yes | BGP router ID, unique among the BGP routers |
| `neighbors` | list of node names | one of the two | BGP neighbors generated by SKaF; every session is declared on both routers |
| `peers` | list of peers | one of the two | BGP peers SKaF does not generate: a router with `frr_config`, or a device outside the lab |
| `networks` | list of `name` | no | networks announced in BGP; the router does not need to be attached to them |

Each peer has `ip` (required, an address in a subnet of the router: the session
is single-hop), `asn` (required) and `description` (text written in
`frr.conf`). A peer's address cannot belong to a router whose `bgp` section
SKaF generates: list that router in `neighbors` instead. `neighbors` and
`peers` can coexist; at least one must be present and nonempty.

```yaml
bgp:
  asn: 65001
  router_id: 2.2.2.2
  peers:
    - ip: 10.0.255.6
      asn: 65099
      description: hand-written ext
```

```yaml
a1:
  type: router
  interfaces:
    - {network: a_core, ip: 10.1.0.1/30}
    - {network: wan,    ip: 10.255.0.1/30}
  ospf:
    router_id: 1.1.1.1
    areas:
      - id: 0
        networks: [a_core]
  bgp:
    asn: 65010
    router_id: 1.1.1.1
    neighbors: [b1]
    networks: [lan_a]
```

iBGP and eBGP are not declared: two neighbors with the same `asn` form an iBGP
session, with different `asn` an eBGP session. The session addresses come from
the topology:

- **eBGP:** the neighbor's address on a network both routers are attached to.
- **iBGP, both routers with an `ospf` section:** the neighbor's BGP `router_id`,
  with the router's own `router_id` as source. If the router ID is not the
  address of one of the router's interfaces, it is added to `lo` as a `/32` and
  announced in OSPF; if it is, that interface must be in an OSPF area.
- **iBGP, otherwise:** the neighbor's address on a shared network.

iBGP needs every pair of routers of an AS to be neighbors (full mesh). Routers
with eBGP neighbors use `next-hop-self` towards their iBGP neighbors. A network
listed in `networks` is announced only once the router has a route to it, for
example through OSPF.

## Automatic behavior

**Nodes:** `type` is `host` when missing; the image comes from the type; a host
without `gateway` uses the only router of its LANs.

**Routers:** the generator adds `net.ipv4.ip_forward=1` to `lab.conf` unless
`kathara.sysctl` already sets that parameter. Routers with routing sections or
a nonempty `frr_config` start FRR with `systemctl start frr`. The generated
daemon file enables Zebra and the declared protocols; with `frr_config`, it
enables Zebra, OSPF, RIP and BGP. Routers using only connected or static routes
do not start FRR.

**BGP:** `no bgp ebgp-requires-policy` lets eBGP routes pass without policies.

**Addresses:** interfaces with `ip: auto` get an address as described under
`addressing`.

**Redistribution:** on a router with OSPF or RIP and another protocol, the routes
of the others are redistributed into OSPF and RIP: routes learned through BGP
reach the routers without BGP, and OSPF and RIP exchange their routes. Nothing
is redistributed into BGP, which announces only its `networks`. Redistributed
routes are tagged and tagged routes are never redistributed again, so a route
crosses protocols at most once and cannot loop back into the domain it came from.
Host routes (`/32`, such as router IDs on loopbacks) are not redistributed into
RIP.

## Validation

The lexer and parser collect diagnostics with line and column. Semantic checks
run after lexical and structural validation succeeds, so correcting an early
error can reveal further issues. Errors block generation; warnings do not.

| # | Rule | Result |
| --- | --- | --- |
| 1 | Key not in the dictionary, or of the previous syntax | error, with suggestion or replacement |
| 2 | Key repeated in the same section | error |
| 3 | Value of the wrong type, including a single value where a list is required, a malformed address and an IPv6 address | error |
| 4 | Invalid node or network name | error |
| 5 | Same IP on two interfaces | error |
| 6 | IP equal to the network or broadcast address for a prefix shorter than `/31` | error |
| 7 | Interfaces of the same network with different subnets | error |
| 8 | Subnets of different networks overlapping | error |
| 9 | Network in `addressing.subnets` that does not exist | error, with suggestion |
| 10 | `ip: auto` in a network with no subnet, or more `auto` interfaces than free addresses (also when the point-to-point pool is full) | error |
| 11 | Network with a single node | warning |
| 12 | `gateway` outside every local subnet, equal to an address of the node itself or to the network or broadcast address, or not the address of another node on that network | error |
| 13 | Host without `gateway` on LANs with more than one router | error |
| 14 | Host with no router on its LANs and no `gateway` or `routes`: it reaches only its own networks | warning |
| 15 | Static route with `via` outside every local subnet | error |
| 16 | Router with a single interface | warning |
| 17 | Router with no routing section, `frr_config`, `routes` or `gateway`, connected to other routers | warning |
| 18 | A node key on a node type it does not belong to: `ospf`, `rip`, `bgp` or `frr_config` on a host or switch, `ports` or `stp` on a host or router, `interfaces`, `gateway`, `routes` or `roles` on a switch | error |
| 19 | Network in `ospf` or `rip` where the router has no interface, or whose interface has no `ip` | error, with suggestion |
| 20 | Network listed twice, or in two areas of the same router; area listed twice | error |
| 21 | Area 0 declared `stub`, `totally_stub` or `nssa` | error |
| 22 | `frr_config` together with `ospf`, `rip` or `bgp` | error: write the routing in `frr_config` |
| 23 | Two routers putting the same network in different areas | error |
| 24 | Routers of the same OSPF domain declaring different types for one area | error |
| 25 | In an OSPF domain with several areas, an area other than 0 with no router connecting it to area 0 | error |
| 26 | Same OSPF router ID on two routers | error |
| 27 | Same BGP router ID on two routers | error |
| 28 | BGP neighbor that does not exist, is the router itself, has no `bgp` section or uses `frr_config` (declare it under `peers`) | error |
| 29 | BGP session declared on one router only | error |
| 30 | eBGP neighbors sharing no network (multihop) | error |
| 31 | iBGP neighbors sharing no network, without `ospf` on both | error |
| 32 | Network in `bgp.networks` that does not exist, has no subnet, or that the router neither is attached to nor learns through `ospf`, `rip`, a static route or a router with `frr_config` (FRR's import check would never announce it) | error |
| 33 | `bgp` section with neither `neighbors` nor `peers` | error |
| 34 | BGP peer outside every local subnet (multihop), equal to an address of the router, already in session, belonging to a router with a generated `bgp` section, or to a router with neither `bgp` nor `frr_config` | error |
| 35 | iBGP over OSPF with a router ID that is an interface address not in OSPF | error |
| 36 | iBGP over OSPF with a router ID that belongs to another node or lies inside a lab network | error |
| 37 | Two routers of the same AS that are not BGP neighbors | warning |
| 38 | Routers redistributing between OSPF and RIP in the same domains | warning |
| 39 | `files` folder missing | error |
| 40 | Network in `capture.networks` that does not exist, or a node named `wireshark` when capturing | error |
| 41 | Interface with both `network` and `switch`, or with neither | error |
| 42 | Switch port that connects a node that does not exist, or the switch itself; `switch:` naming a node that does not exist or is not a switch | error, with suggestion |
| 43 | Cables that do not pair: a switch with more (or fewer) ports to a node than the node has interfaces on it, or than the other switch has ports back; an interface on a switch with no port for its node | error |
| 44 | A LAN named like a switch, or like the collision domain of a switch cable (`<switch>_eth<n>`) | error |
| 45 | Subnet declared under two connected switches (one network) | error |
| 46 | `capture.networks` naming a switch's network | error: not supported yet |
| 47 | Switches cabled in a loop with spanning tree off on some of them | warning: broadcast storm |
| 48 | Host with no IP address on any interface | warning: it cannot communicate over IP |
| 49 | LAN with hosts whose routers run `ospf` or `rip` with neighbors but list it in no `ospf`, `rip` or `bgp` networks, with no static route to it | warning: the rest of the lab cannot reach its hosts |

An **OSPF domain** is a set of routers linked by networks where OSPF runs on
both ends. A domain made of a single area needs no backbone, whatever the area
ID; separate domains may reuse an area ID with different types.

The repository checks validate and generate the example labs. See
[Development notes](development.md#checks-for-changes) for their scope and
limitations; they do not cover every validation rule.

Keys of the previous syntax (`lab_name`, `metadata`, `frr`, `routing`, `area`,
`default_gateway`, `commands`, `ospf_area`, `wireshark`, `services`, ...) are
reported with what replaces them.

A successful report does not check container images, command syntax or FRR
convergence: inspect the generated files and test connectivity when adding a
topology.

## Outside the dictionary

Use `frr_config` for: OSPF link costs, passive interfaces, virtual links;
hand-picked redistribution, filters and route-maps; multihop BGP sessions; a
router in several AS (`local-as`). BGP peers outside the lab, or written with
`frr_config`, go under `bgp.peers`. With `frr_config`
the router has no `ospf`, `rip` or `bgp` section. The generated daemon file
enables OSPF, RIP and BGP alongside Zebra; it does not enable every FRR daemon.

## Controller address lists

`simulate.sh` discovers the zombie nodes (role `zombie`, else `zombie*`) and rewrites the attacker's
`zombies.txt` before every run. To write the list at generation time instead:

```bash
skaf generate dos_lab --zombies manual --zombies-ips '10.20.1.11,10.20.1.12,10.20.1.13'
```

This writes `labs/dos_lab/attacker/zombies.txt` (the node with role `attacker`,
or `--zombies-node`).
