# ROS 2 Network Doctor

A ROS 2 CLI extension for diagnosing communication between a robot and a workstation.
Use `local` to inspect network interfaces, Linux routing and DDS settings without sending
probe traffic, starting an agent or changing system configuration.

## Version 1.0.0

[Changelog](src/ros2netdoctor/CHANGELOG.rst) · [Release checks](scenarios/README.md) · [Design and audit](docs/design.md)

The tested platform is Ubuntu 24.04, ROS 2 Jazzy and Python 3.12.
Use the same Network Doctor version on both ends of a peer session.

| RMW | Client interface selection | Docker UDP comparison |
| --- | --- | --- |
| `rmw_fastrtps_cpp` | Fast DDS 2 UDPv4 whitelist | When both workers use Fast DDS |
| `rmw_cyclonedds_cpp` | Cyclone DDS NetworkInterface address | Skipped |

Both run the same graph, topic, monitor, agent and payload checks. CI tests
each vendor separately. Mixed-vendor pairs, other ROS distributions and
physical network performance are outside this matrix.

## Quick start

Use Bash on Ubuntu 24.04 with ROS 2 Jazzy, ros2cli, rclpy, colcon,
iproute2, python3-psutil and python3-pytest installed. From the repository root:

```bash
source scripts/env.bash
colcon build
source scripts/env.bash
ros2 netdoctor local
ros2 netdoctor local --json
ros2 netdoctor local --peer 192.0.2.10 --show-addresses
```

The script prioritizes Ubuntu's Python in the current shell and loads the
workspace overlay when available. No Docker daemon or root privileges are required.

### Select Cyclone DDS

Install the optional RMW once, then select it in each shell before starting
the agent, clients and application nodes.

```bash
sudo apt install ros-jazzy-rmw-cyclonedds-cpp
source scripts/env.bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
ros2 netdoctor local --json
ros2 netdoctor daemon
```

Check the `rmw` field. A running CLI daemon may still use the previous RMW.
If you intend to switch that daemon, run `ros2 daemon stop` followed by
`ros2 daemon start` in the selected environment. Existing application nodes
keep their original middleware. To return to Fast DDS, set
`RMW_IMPLEMENTATION=rmw_fastrtps_cpp` before starting new processes.

## Live network monitor

```bash
ros2 netdoctor monitor
ros2 netdoctor monitor --watch /scan --watch /odom --interface wlp1s0
ros2 netdoctor monitor --watch /scan --event-log session.jsonl
ros2 netdoctor monitor --watch /scan --duration 15 --json > snapshot.json
```

Use a terminal of at least 64 columns by 14 rows. The monitor refreshes the
ROS graph and network counters about once a second. It keeps 120 samples and
the latest 200 events in memory. Graphs scale independently to the largest
visible sample. The newest point is on the right.

| Keys | Action |
| --- | --- |
| Tab or t / n / e | Switch between topics, nodes and the event log |
| ↑ / ↓ or k / j | Move selection |
| PgUp / PgDn, Home / End | Jump through the list |
| Enter | Start or stop measuring the selected topic |
| / then Enter, Esc | Filter this view, apply or clear the filter |
| s or F6 | Cycle sorting by name, frequency, traffic, publishers or subscribers |
| Space | Freeze the display while collection and logging continue |
| ? or F1, q or F10 | Toggle help, quit |

By default the monitor observes graph metadata without subscribing to
application topics. Use Enter or repeat `--watch` to enable up to 16 raw
BEST_EFFORT, VOLATILE subscriptions. This can increase traffic and activate
lazy publishers. Source custom message packages before watching. The
observer excludes its own endpoints and hides names with hidden ROS tokens.

- RX/TX show system traffic in decimal Mbit/s, including non-ROS traffic.
  The default sums non-loopback links and can count forwarded or tunneled
  traffic twice. Use `--interface` for one device. DROPS are changes in
  interface counters, not lost ROS messages.
- ROS shows aggregate observed messages per second. Topic Mb/s counts
  serialized bytes delivered to the monitor. AGE is seconds since the last
  arrival. IDLE means no arrivals in the last interval, which can be normal.
- `*` identifies watched topics. `!` flags incompatible publisher/reader QoS.
  A single-type topic with at most 64 pairs is checked. Uncertain policies
  do not raise a mismatch. Use `ros2 netdoctor topic /scan` for details.
- Graph events describe differences between snapshots. Brief changes can be
  missed. `--event-log` creates a new JSON Lines file and refuses to overwrite
  an existing file. Events include names and timing, never message contents.
- `--duration` limits collection to 1–86400 seconds. Interactive mode runs
  until quit by default. `--json` defaults to five seconds and outputs the
  final graph, current rates, recent graph history and events without a TTY.

Run `bash scripts/docker-monitor-test.bash` to exercise a pseudo-terminal,
an active publisher, a silent publisher, incompatible QoS, and a node exit
on a disposable internal Docker network.

## Compare payload sizes and QoS

Use a trusted test network. Build version 0.8 or later on both machines,
set the same random `NETDOCTOR_KEY` as in [Test two peers](#test-two-peers)
and start a fresh one-shot agent for each command. No Docker is required.

```bash
# On the robot (replace with its own IPv4 address)
ros2 netdoctor agent --bind 192.0.2.10

# On the workstation
ros2 netdoctor sweep 192.0.2.10
```

The default sweep compares RELIABLE and BEST_EFFORT on six payload sizes
(64 bytes, 1, 16, 64 and 256 KiB, 1 MiB), 20 measured messages per row at
10 Hz. The default peak offered payload rate is about 84 Mbit/s. Start
smaller on a busy link. For example:

```bash
ros2 netdoctor sweep 192.0.2.10 --sizes 64,1K,16K --count 10 --rate 5 --json
ros2 netdoctor sweep 192.0.2.10 --sizes 64K,1M --qos reliable --direction reverse
ros2 netdoctor sweep 192.0.2.10 --sizes 256K,1M --direction both --qos both
```

- Forward sends data from client to agent. Reverse swaps the roles.
  Both directions run sequentially. Each row uses the same reliability
  policy for data and short acknowledgments, with KEEP_LAST depth 10.
  Policy order alternates at each size. One warm-up message per row is excluded.
- Rx/Tx counts unique sequences at the receiver versus published samples.
  Loss measures missing application messages after a 500 ms grace period.
  It cannot establish how many IP packets were lost. ACK loss is separate.
- Goodput is received payload bits per second of actual publishing time,
  in decimal Mbit/s. It excludes the warm-up and grace period, acknowledgment
  traffic, serialization overhead and retries. It is not link capacity.
- RTT measures time from publishing a payload to receiving a short UInt64
  acknowledgment on the sender's monotonic clock. It includes middleware,
  Python and scheduling overhead. P50/P95/P99 use nearest rank on acknowledged
  samples only. Jitter is their population standard deviation. Missing
  values are null. Small samples make tail percentiles sensitive to outliers.
- No endpoint match within five seconds produces NO_MATCH with zero sent.
  Exit 0 means full delivery and acknowledgments, 1 indicates LOSS, ACK_LOSS
  or NO_MATCH, and 2 indicates a request, control or execution error.
  Results with exit 1 still contain measurements.

Sizes are bytes, K = 1024 and M = 1048576. Both endpoints enforce 1–12
sizes of 8 bytes to 4 MiB, 2–500 samples, 1–100 Hz, 100 Mbit/s offered
payload per row, 256 MiB total including warm-ups, and 120 seconds of
planned trials. Physical traffic can exceed the payload rate. A peer with
the shared key can request a bounded sweep in either direction.

Run `bash scripts/docker-sweep-test.bash` for the isolated two-container
comparison, reversed large-size ordering, both directions and domain mismatch.
Each run saves local JSON reports under `reports/sweep-*/`. These are excluded
from Git. For best comparisons keep CPU load, network and middleware constant.

## Diagnose a Docker container on Linux

Run from the host with Docker CLI access to a local Linux engine. Replace
`robot` with the name or ID of a trusted container.

```bash
ros2 netdoctor docker
ros2 netdoctor docker robot --json
ros2 netdoctor docker robot --probe
ros2 netdoctor docker robot --ros-test --json
```

The first two commands inspect metadata only. The default list includes
running containers. It reports network mode, number of networks, IPC mode
and configured shared memory size. It does not dump environment variables
or mounts. Docker access is privileged. No Docker socket is mounted into
the target by this command.

**Shared memory check.** `--probe` runs a short Python 3 process with
`docker exec` as the configured container user. It compares Linux network and
IPC namespace IDs with the host. It also checks the actual capacity and
available space of /dev/shm and tries to read a fresh 32-byte random marker
through a read-only memory mapping. The host removes its temporary file
afterwards. A shared IPC namespace and a shared /dev/shm mount are separate
observations. Permissions can make the result unknown.

**ROS delivery check.** `--ros-test` includes the probe and starts temporary
Python nodes on the host and in the container. It requires Bash, rclpy and
std_msgs on both sides. The worker sources /opt/ros/$ROS_DISTRO/setup.bash
when available. It uses the container's exec environment, which may differ
from an application's launch environment. No agent or installed copy of
Network Doctor is needed inside the container.

Each trial sends small strings on unique topics in both directions for
five seconds. Each side reports its own subscription match and receipt.
With Fast DDS on both sides a second pair of processes requests UDPv4 through
temporary Fast DDS 2 XML profiles. No settings are applied to existing nodes.
The `fastdds_shm_mapped` field reports whether the worker observed an
identifiable Fast DDS mapping in /proc/self/maps. This does not establish
which transport carried any particular message. The LOCALHOST discovery
policy in [Jazzy rmw_fastrtps](https://github.com/ros2/rmw_fastrtps/blob/jazzy/rmw_fastrtps_shared_cpp/src/participant.cpp)
can add SHM even with a UDP profile.

If matching succeeds but delivery fails with private IPC and returns with
UDP, inspect transport settings and memory visibility. Host IPC reduces
isolation. The tool never changes existing container settings.
Exit 1 indicates failed default delivery, a full SHM mount or an unexpected
mount mismatch. Exit 2 indicates an unavailable probe, CLI or control error.
Other findings are advisory. Review the UDP comparison separately.

To reproduce the Host/Bridge × private/host IPC matrix, build the workspace
and run `bash scripts/docker-doctor-test.bash` on a Linux Docker host with
the `ros:jazzy-ros-base` image. The test creates disposable non-root
containers, uses ROS domain 87 with SUBNET discovery and exercises host
network and IPC sharing. Run it only on a trusted test host.

## Check network interfaces on Linux

```bash
ros2 netdoctor interfaces
ros2 netdoctor interfaces --interface wlp1s0 --show-addresses
ros2 netdoctor interfaces --interface tun0 --json
```

The default test uses the first IPv4 address of each active link. UDP sends
a random token to the same local address. Multicast joins 239.255.77.77 on
the chosen address and checks local delivery with TTL 0. Joining a group
can generate membership traffic. A local PASS proves only self-delivery.
Down links, links without IPv4 and multicast-disabled links skip the
inapplicable probes. UNKNOWN indicates an unavailable check. Wi-Fi and bridge
labels use sysfs. Tunnel detection is heuristic. IPs are hidden by default.

Compare the main IPv4 default routes with the policy-selected route for
239.255.0.1. The oif column shows the result when the output device is
specified. Different routes can be intentional. The route lookup requires
iproute2 and does not reveal the actual route selected by DDS.

### Test one link against an agent

Set the shared key and start an agent on the peer as described under
[Test two peers](#test-two-peers). Use the actual interface and peer address:

```bash
ros2 netdoctor interfaces --interface eth0 --peer 192.0.2.10 --json
# Restart the single-use agent before this second test.
ros2 netdoctor interfaces --interface eth0 --peer 192.0.2.10 --pin-dds
```

The client binds its TCP and UDP probe sockets to the requested device
with SO_BINDTODEVICE. No automatic fallback is attempted. The agent keeps
its own routing configuration. By default ROS uses its normal middleware
settings and may use a different interface. The optional `--pin-dds` requests a temporary client-only profile.
Fast DDS uses UDPv4 with the selected address and disables built-in transports.
Cyclone DDS receives an inline `CYCLONEDDS_URI` selecting the address.
The command refuses existing vendor profile overrides and restores the
environment on exit. The report records the request. Packet capture is
needed to prove the path of individual DDS packets.

Local exit 1 means a loop test failed. In peer mode exit 1 means at least
one directional check did not pass. Exit 2 indicates a selection, setup,
connection or authentication error. Inspect individual UNKNOWN and SKIP
states even on exit 0.

Run `bash scripts/docker-interfaces-test.bash` to test a dual-homed client
on two isolated Docker networks, including an unreachable link. The minimal
Jazzy container can run socket tests without the optional ip route output.

## Compare daemon and direct discovery

```bash
ros2 netdoctor daemon
ros2 netdoctor daemon --duration 10 --include-hidden --json
```

The command queries the existing local ros2cli daemon for the current
`ROS_DOMAIN_ID` and creates a temporary, independent rclpy participant.
It never starts, restarts or stops the daemon. Like other daemon queries,
it refreshes the idle timer. The participant can generate discovery traffic
and standard ROS topics such as `/parameter_events`.

The observation window is 1–10 seconds (default 5). At the midpoint and end,
the command compares fully qualified node names (including duplicate counts),
topic name/type pairs and service name/type pairs. Hidden names are excluded
unless requested. The observer node itself is excluded in both views.
Counts describe the last snapshot. `first_visible_node_ms` measures time
from observer creation until the first non-hidden node is seen, including
local startup. A null value means none was observed.

| Finding | Interpretation |
| --- | --- |
| NO_DAEMON | No listener for this domain. Direct discovery still runs. |
| GRAPH_CHANGED | A difference appeared in just one snapshot. |
| GRAPH_MISMATCH | The same difference was present in both snapshots. |
| RMW_MISMATCH | The daemon launch tag differs from the loaded RMW. |
| DAEMON_UNREACHABLE / DAEMON_READ_FAILED / DAEMON_API_UNAVAILABLE | The comparison could not complete. |

A persistent difference can reflect discovery policy, startup time or a
changing graph. Repeat with a longer window before deciding to restart anything.
Daemon RMW and other domains are best-effort hints from same-user Jazzy
process launch tags on Linux. Missing or ambiguous RMW evidence stays unknown.
Other domains are independent, so their presence alone is not an error.

Exit 0 covers agreement, transient changes and a stopped daemon. Exit 1
indicates a persistent graph or RMW difference. Exit 2 indicates an error.
Use the JSON `status` field if your workflow requires a running daemon.

Run `bash scripts/docker-daemon-test.bash` to test a stopped daemon, agreement,
a different domain and deliberately disabled daemon discovery inside one
disposable container. No host daemon is changed.

## Diagnose a topic

```bash
ros2 netdoctor topic /scan
ros2 netdoctor topic /scan --graph-only
ros2 netdoctor topic /scan --duration 5 --json
ros2 netdoctor topic /scan --peer 192.0.2.10 --json
```

Use an absolute topic name. After 1.5 seconds of discovery, Topic Doctor
lists visible publishers and subscriptions, message types, available type
hashes and QoS. It checks each same-type publisher/subscription pair with
the middleware and prints up to ten incompatible or uncertain pairs.
An unavailable type hash is unknown. Graph snapshots may miss late discovery.

By default a temporary BEST_EFFORT, VOLATILE diagnostic subscription observes
new messages for 3 seconds (range 1–5). Source the message package first.
This creates traffic and may activate lazy publishers. Use `--graph-only`
to skip sampling. A successful sample does not prove an application's own
subscription works. A silent window can be normal for slow, latched or
event-driven topics.

- Hz is the aggregate arrival rate across publishers, using monotonic time
  between the first and last samples. It requires at least two arrivals.
- Mean header age compares nonzero `header.stamp` values with the observer's
  wall clock. Interpret only with synchronized system clocks and compatible
  timestamps. This includes processing time and is not network latency.
- Publisher joins and departures are polled about every 200 ms while sampling.
  A brief change can go undetected.

For `--peer`, run a 0.4 or later agent with the shared key described below. Both
sides inspect the requested topic before either subscribes. They exchange
the topic name, domain, endpoint counts, publisher ID fingerprint, findings
and sample statistics over authenticated plaintext. No message bodies are
forwarded. Each side retains its own full endpoint list. The agent permits
an authenticated client to request one topic, including a temporary
subscription, so only share the key with trusted operators.

Exit 1 indicates missing publishers, type/hash conflicts, incompatible QoS,
unavailable sampling or no observed messages on either side. Other findings
are advisory. Exit 2 indicates invocation or control errors.

## Test two peers

Build and source the workspace on both machines. Generate a fresh random key
once with `openssl rand -hex 32`. Transfer it privately. In each Bash shell,
paste that same key at the hidden prompt:

```bash
read -rsp 'Shared key: ' NETDOCTOR_KEY && export NETDOCTOR_KEY
echo
```

On the robot, replace the example address with its own LAN IPv4 address:

```bash
ros2 netdoctor agent --bind 192.0.2.10
```

On the workstation, use the same destination:

```bash
ros2 netdoctor test 192.0.2.10 --json
```

For a single machine, omit `--bind` and test `127.0.0.1`. The agent waits
60 seconds by default (`--timeout`), accepts one connection, then exits even
on authentication failure. Clear the key with `unset NETDOCTOR_KEY` afterwards.
Both commands support `--port` and `--json`. Readiness goes to stderr.

Use a trusted test network. The TCP channel authenticates messages with HMAC
but does **not** encrypt settings or results. The key must be at least 32 bytes.
The test creates temporary ROS nodes and topics using the current middleware
configuration, which may use interfaces other than the TCP bind address.

| Observation | Meaning |
| --- | --- |
| control | Authenticated TCP exchange on port 45800 by default |
| udp | Direct UDP using the TCP endpoints' numeric ports |
| multicast | Group 239.255.77.77, TTL 1, port 45801 (control port + 1) |
| ros_match | The receiving subscription reported a matched publisher |
| ros_message | At least one session-specific ROS string arrived |

The four-second window includes discovery. FAIL means no observation in that
window. UNKNOWN means the probe could not run or send. A NAT can rewrite the
UDP port independently of TCP. These are reachability checks, not loss or
throughput measurements. Exit 0 confirms two-way ROS delivery even if a raw
network probe fails. Exit 1 means delivery was not confirmed. Exit 2 signals
a CLI, control or authentication error. Review individual probe results too.

## Reading a local report

- Interfaces include MTU, state, multicast capability, possible tunnels and
  IPv4/IPv6 address counts. Use `--show-addresses` to include address lists,
  gateways and route source addresses. Review interface names before sharing.
- Compare main-table IPv4 defaults with the kernel lookup for 239.255.0.1
  and an optional numeric IPv4 `--peer`. Policy routing can select a tunnel.
  DDS can bind a different interface. Neither a route nor a multicast flag
  demonstrates successful delivery.
- Linux socket buffer defaults and ceilings are in bytes. They do not measure
  the actual buffers of running nodes.
- ROS checks cover the loaded RMW, domain, discovery range, legacy localhost
  flag and presence of peers and discovery server settings in this process.
  A different shell, service or container may use different settings.
- Fast DDS and Cyclone DDS XML checks cover readability, well-formedness and
  selected network elements. Hints describe XML structure, not active profiles
  or schema validity. Files over 1 MiB, DTDs and complex Cyclone URI lists
  are skipped. Profile paths, XML content and configured peer lists are omitted.

Findings have stable codes and levels. `FAIL` returns exit code 1.
`WARN` flags risks, `INFO` provides context and `UNKNOWN` indicates missing
evidence. These three levels alone return 0. Missing measurements use JSON
`null`. CLI argument errors return 2.

## Tests

```bash
colcon test --return-code-on-test-failure
colcon test-result --verbose
```

Run `bash scripts/docker-test.bash` with Docker, OpenSSL and Python 3 to
build a temporary Jazzy image and check matching domains, different domains
and wrong keys on an isolated bridge. Run `bash scripts/docker-topic-test.bash`
for six topic scenarios including incompatible QoS and unequal visibility. No host ports are published.

## Contributing

See the [design](docs/design.md), [test scenarios](scenarios/README.md)
and [workload profiles](profiles/README.md). Contributions with reproducible
failures are welcome. Remove identifying network information before posting.
