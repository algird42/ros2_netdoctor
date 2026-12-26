# Design

The package `src/ros2netdoctor` registers a command through
`ros2cli.command`. Only `local` is intended for passive configuration inspection.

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

## 1.0 release audit

The review covers the CLI entry point, package metadata, runtime modules,
tests and Docker workflows. These boundaries matter when interpreting a report.

| Area | Checks and remaining limits |
| --- | --- |
| Local network and DDS XML | Treat unreadable interfaces and malformed route data as unavailable. Inspect bounded XML without DTDs. Vendor schema acceptance requires starting the matching middleware. |
| Peer and sweep | Validate probe types, readiness, counters, acknowledgments and measurement fields before rendering. The receiver checks the sender's report against its own count. A trusted peer can still misreport its local timing. |
| Topic and monitor | Exchange summary fields without message bodies. Validate counts and sample fields before printing. The graph is time-dependent and a temporary subscription can change the graph seen by other processes. |
| Daemon | Compare repeated direct and daemon snapshots. Different discovery settings can produce a persistent difference on a healthy system. |
| Interfaces | Scope vendor settings to the client process and refuse conflicting profiles. Verify bidirectional delivery on each test bridge. |
| Docker | Distinguish namespace identity, shared marker visibility and actual delivery. Shared memory visibility alone cannot establish which transport delivered samples. |
| Packaging and CI | Check installed distribution and manifest versions together. Run the same command tests with both RMWs and check failure paths in isolated Docker networks. |

[Reproduce the checks](../scenarios/README.md). The matrix covers Linux
IPv4 and same-vendor sessions. It does not certify a particular robot,
VPN, firewall, Wi-Fi access point or cross-vendor DDS configuration.
