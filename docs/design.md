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

## Payload sweep

A session MAC supplies the ROS topic suffix. Data and ACK topics are separate
for each direction and QoS. The first eight bytes of each UInt8MultiArray
encode a row ID and sequence number, with sequence zero reserved for warm-up.
The receiver ignores other rows, unexpected sizes and duplicate IDs.
The sender paces each publication without catch-up bursts. An authenticated
TCP barrier ends the sending window while the receiver continues spinning.
After a short drain interval the receiver supplies its independent count,
and the sender returns the metrics. A missing ROS acknowledgment does not
erase evidence of reception. Neither endpoint needs synchronized wall time.
