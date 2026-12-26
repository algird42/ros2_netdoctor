#!/usr/bin/env bash
# Linux integration tests. Run on the Docker host with a built Jazzy workspace.
set -eo pipefail
cd "$(dirname "$0")/.."
source scripts/env.bash
prefix="netdoctor-$$-$RANDOM"
cleanup() {
    docker rm -f "$prefix" >/dev/null 2>&1 || true
}
trap cleanup EXIT
export ROS_DOMAIN_ID=87
for mode in host bridge; do
    export ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET
    for ipc in private host; do
        echo "Testing network=$mode ipc=$ipc"
        docker run -d --name "$prefix" --network "$mode" --ipc "$ipc" \
            --user "$(id -u):$(id -g)" -e HOME=/tmp -e ROS_DOMAIN_ID \
            -e ROS_AUTOMATIC_DISCOVERY_RANGE --cap-drop ALL --security-opt no-new-privileges \
            ros:jazzy-ros-base sleep 120 >/dev/null
        ros2 netdoctor docker "$prefix" --probe
        status=0
        report=$(ros2 netdoctor docker "$prefix" --ros-test --json) || status=$?
        echo "$report"
        python3 - "$mode" "$ipc" "$status" "$report" <<'PY'
import json
import sys
mode, ipc, status, text = sys.argv[1:]
row, = json.loads(text)['containers']
assert row['network'] == mode and row['ipc'] == ipc
shm = row['shm']
assert shm['net_same_as_host'] == (mode == 'host')
assert shm['ipc_same_as_host'] == (ipc == 'host')
assert shm['marker_visibility'] == ('shared' if ipc == 'host' else 'isolated')
assert shm['free_bytes'] > 0
assert row['default']['delivery'] in ('PASS', 'FAIL')
assert int(status) == int(row['default']['delivery'] == 'FAIL')
assert row['udp']['delivery'] == 'PASS'
for side in ('host', 'container'):
    assert row['udp'][side]['fastdds_shm_mapped'] is False
if mode == 'host' and ipc == 'private':
    assert 'HOST_PRIVATE_SHM' in row['findings']
    if row['default']['delivery'] == 'FAIL':
        assert 'UDP_RECOVERED' in row['findings']
else:
    assert row['default']['delivery'] == 'PASS'
PY
        docker rm -f "$prefix" >/dev/null
    done
done
