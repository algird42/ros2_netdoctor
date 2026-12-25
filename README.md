# ROS 2 Network Doctor

A ROS 2 CLI extension for diagnosing communication between a robot and a workstation.
Use `local` to inspect network interfaces, Linux routing and DDS settings without sending
probe traffic, starting an agent or changing system configuration.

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
and wrong keys on an isolated bridge. No host ports are published.

## Roadmap

1. Compare two local reports offline, starting with domain and discovery settings.
2. Measure delivery by message size and rate, with explicit traffic limits.

See the [design](docs/design.md), [test scenarios](scenarios/README.md)
and [workload profiles](profiles/README.md). Contributions with reproducible
failures are welcome. Remove identifying network information before posting.
