# Planned regression scenarios

| Setup | Expected evidence |
| --- | --- |
| Two default DDS nodes with different domain IDs and no bridge | Domain mismatch in paired reports |
| Best-effort writer and reliable reader | Incompatible reliability policies |
| Multicast disabled with working static peers | Successful ROS delivery despite multicast failure |

Each future fixture should specify its topology, middleware version, setup,
expected observations and cleanup. Run disruptive cases in isolated networks.
