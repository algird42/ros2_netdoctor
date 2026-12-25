# Design

The first package, `src/ros2netdoctor`, registers a command through
`ros2cli.command`. It inspects the local environment without creating a ROS node.

## Peer checks

Use a short-lived authenticated control channel independent of ROS discovery.
Record observations at both ends. Separate discovery, matching and actual
delivery. Missing evidence is inconclusive. A multicast failure alone cannot
establish that ROS discovery is broken.

Each side contributes a fresh 32-byte nonce. A shared secret authenticates
role-specific, phase-specific JSON frames of up to 4096 bytes. No settings
are exchanged before authentication. The protocol is plaintext. Session
tokens distinguish directions and transports, and ROS topics are unique
to the session. No remote commands or arbitrary destinations are accepted.

## Future performance checks

Identify each test by session ID and direction. Count distinct sequence
numbers after a warm-up period. Use a monotonic clock for round-trip time.
Do not infer one-way latency from unsynchronized clocks. Report message
delivery separately from transport packet loss.
