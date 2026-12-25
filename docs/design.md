# Design

The first package, `src/ros2netdoctor`, registers a command through
`ros2cli.command`. It inspects the local environment without creating a ROS node.

## Planned peer checks

Use a short-lived authenticated control channel independent of ROS discovery.
Record observations at both ends. Separate discovery, matching and actual
delivery. Missing evidence is inconclusive. A multicast failure alone cannot
establish that ROS discovery is broken.

Identify each test by session ID and direction. Count distinct sequence
numbers after a warm-up period. Use a monotonic clock for round-trip time.
Do not infer one-way latency from unsynchronized clocks. Report message
delivery separately from transport packet loss.
