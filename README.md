# ROS 2 Network Doctor

A ROS 2 CLI extension for diagnosing communication between a robot and a workstation.
Inspect network interfaces, Linux routing and DDS settings without sending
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

## Reading a report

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

## Roadmap

1. Compare two local reports offline, starting with domain and discovery settings.
2. Add an authenticated peer session and bidirectional delivery checks.
3. Measure delivery by message size and rate, with explicit traffic limits.

See the [design](docs/design.md), [test scenarios](scenarios/README.md)
and [workload profiles](profiles/README.md). Contributions with reproducible
failures are welcome. Remove identifying network information before posting.
