# Release checks

Run from the repository root on a Linux Docker host with Bash, Python 3
and OpenSSL. The CI image contains both Jazzy RMW packages.

```bash
set -e
export BASE_IMAGE=netdoctor-ci:jazzy
docker build -t "$BASE_IMAGE" -f scripts/Dockerfile.ci scripts
for rmw in rmw_fastrtps_cpp rmw_cyclonedds_cpp; do
    docker run --rm --network none -e RMW_IMPLEMENTATION="$rmw" \
        -v "$PWD/src:/ws/src:ro" -v "$PWD/scripts:/ws/scripts:ro" \
        -w /ws "$BASE_IMAGE" bash scripts/check-release.bash
    RMW_IMPLEMENTATION="$rmw" bash scripts/docker-interfaces-test.bash
done
```

The loopback suite checks package versions, unit tests, local inspection,
a stopped daemon, paired topic sampling, incompatible reliability, monitor
rates, peer delivery and eight sweep rows. The bridge suite exercises two
interfaces, including the wrong route. Containers expose no host ports.

| Additional script under scripts/ | Evidence |
| --- | --- |
| docker-test.bash | Matching and mismatched domains, rejected key |
| docker-topic-test.bash | Publisher visibility, silence, QoS and sample privacy |
| docker-sweep-test.bash | Large messages, both directions and NO_MATCH |
| docker-daemon-test.bash | Stopped, healthy and persistently divergent graphs |
| docker-monitor-test.bash | Terminal controls, rates and node departure |
| docker-doctor-test.bash | Host/bridge crossed with host/private IPC |

The last script requires a built Jazzy workspace on the Docker host. It
temporarily shares host namespaces with test containers. Run it on a trusted
machine. The other scripts create disposable networks or use loopback.
