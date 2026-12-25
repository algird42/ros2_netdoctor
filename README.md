# ROS 2 Network Doctor

A ROS 2 CLI extension for diagnosing communication between a robot and a workstation.
The first milestone provides a read-only local snapshot. It does **not** test
connectivity or start an agent.

## Quick start

Use Bash on Ubuntu 24.04 with ROS 2 Jazzy, ros2cli, rclpy, colcon,
python3-psutil and python3-pytest installed. From the repository root:

```bash
source scripts/env.bash
colcon build
source scripts/env.bash
ros2 netdoctor local
ros2 netdoctor local --json
```

The script prioritizes Ubuntu's Python in the current shell and loads the
workspace overlay when available. No Docker daemon or root privileges are required.

The command reports the loaded RMW, domain ID, discovery environment settings
and active interface names. An unavailable interface list is encoded as JSON
`null`. Environment settings describe this process only. They do not prove
what a running node uses. Review interface names before sharing a report.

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
