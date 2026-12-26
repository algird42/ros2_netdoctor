^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
Changelog for package ros2netdoctor
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

1.0.0 (2026-12-26)
------------------
* Support ROS 2 Jazzy on Ubuntu 24.04 with Fast DDS and Cyclone DDS.
* Add Cyclone DDS interface selection to `interfaces --pin-dds`. Preserve
  existing client profiles and report which temporary profile was requested.
* Reject malformed peer observations, topic summaries, sweep counters and
  inconsistent measurements. Preserve the distinction between lost samples
  and missing acknowledgments.
* Handle unavailable interface data and malformed route output. Return 130
  on interrupted diagnostics.
* Exercise both middleware implementations in CI with real ROS messages,
  two isolated bridge networks and a negative interface selection test.
  Add Docker regressions for authentication, daemon and terminal behavior.

Pre-1.0 development milestones
-----------------------------
* 0.9 added the interactive monitor, JSON snapshots and JSONL event log.
* 0.8 added bounded payload sweeps with both reliability policies.
* 0.7 introduced Docker network, IPC and shared memory diagnostics.
* 0.6 added IPv4 interface checks and device-bound peer tests.
* 0.5 compared ROS CLI daemon observations with direct discovery.
* 0.4 added topic graph, QoS and delivery checks.
* 0.3 introduced the one-shot agent and bidirectional peer probes.
* 0.1–0.2 established the Jazzy CLI extension and local diagnostics.
