#!/usr/bin/env bash
# Two isolated links on one client, with the agent on one link at a time.
set -euo pipefail
cd "$(dirname "$0")/.."
prefix="netdoctor-$$-$RANDOM"
image="$prefix:check"
cleanup() {
    docker rm -f "$prefix-agent" "$prefix-client" >/dev/null 2>&1 || true
    docker network rm "$prefix-a" "$prefix-b" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"
docker build --build-arg BASE_IMAGE="${BASE_IMAGE:-ros:jazzy-ros-base}" -q -t "$image" -f scripts/Dockerfile src
for link in a b; do docker network create --internal "$prefix-$link" >/dev/null; done
docker run -d --name "$prefix-client" --network "$prefix-a" -e RMW_IMPLEMENTATION -e ROS_DOMAIN_ID=41 \
    --entrypoint sleep "$image" 240 >/dev/null
docker network connect "$prefix-b" "$prefix-client"
client() {
    docker exec -e NETDOCTOR_KEY "$prefix-client" bash -c \
        'source /ws/install/setup.bash && exec ros2 netdoctor interfaces "$@"' doctor "$@"
}
export NETDOCTOR_KEY
for link in a b; do
    NETDOCTOR_KEY=$(openssl rand -hex 32)
    device_ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$prefix-$link\").IPAddress}}" "$prefix-client")
    device=$(docker exec "$prefix-client" python3 -c '
import psutil, sys
print(next(k for k, values in psutil.net_if_addrs().items()
           if any(a.address == sys.argv[1] for a in values)))' "$device_ip")
    docker run -d --name "$prefix-agent" --network "$prefix-$link" -e NETDOCTOR_KEY \
        -e RMW_IMPLEMENTATION -e ROS_DOMAIN_ID=41 "$image" agent --bind 0.0.0.0 --timeout 20 >/dev/null
    for _ in {1..50}; do
        if docker logs "$prefix-agent" 2>&1 | grep -q '^Ready'; then break; fi
        sleep 0.2
    done
    address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$prefix-agent")
    if [[ $link == b ]]; then
        echo "Checking that $previous cannot silently switch to $device"
        status=0
        output=$(client --interface "$previous" --peer "$address" --json) || status=$?
        echo "$output"
        [[ $status == 2 ]]
        python3 -c 'import json, sys; assert "error" in json.loads(sys.argv[1])' "$output"
    fi
    previous=$device
    echo "Testing $device on network $link"
    output=$(client --interface "$device" --peer "$address" --pin-dds --json) || {
        echo "$output"; docker logs "$prefix-agent"; exit 1;
    }
    python3 - "$device" "$output" <<'PY'
import json
import os
import sys
data = json.loads(sys.argv[2])
assert data['device'] == sys.argv[1]
expected = {'rmw_fastrtps_cpp': 'fastdds_udp_profile_requested',
            'rmw_cyclonedds_cpp': 'cyclonedds_interface_profile_requested'}
assert data['dds_selection'] == expected[os.environ['RMW_IMPLEMENTATION']]
row, = data['interfaces']
assert 'ipv4' not in row
assert row['udp_local'] == row['multicast_local'] == 'PASS'
for side in ('client_to_agent', 'agent_to_client'):
    print(side, data['peer'][side])
    assert set(data['peer'][side].values()) == {'PASS'}
PY
    [[ $(docker wait "$prefix-agent") == 0 ]]
    docker rm "$prefix-agent" >/dev/null
done
