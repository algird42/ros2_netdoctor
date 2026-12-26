# Reproducible sweep workloads

Start a fresh authenticated agent for each run. Use the same key and ROS
domain on both ends. Replace the example address with the agent IPv4 address.

```bash
ros2 netdoctor sweep 192.0.2.10 --sizes 64,1K --count 3 --direction both
ros2 netdoctor sweep 192.0.2.10 --sizes 16K,64K,256K --count 20 --rate 10 --json
```

The first run exercises eight combinations of size, direction and reliability.
The second compares two reliability policies in the forward direction.
Change one variable at a time. Record the RMW, interface, MTU and topology.
The payload rate excludes acknowledgments, retransmissions and protocol
overhead. Use an isolated network for load tests.
