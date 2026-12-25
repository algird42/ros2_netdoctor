#!/usr/bin/env bash
# Run only disposable test containers. No ports are published to the host.
set -euo pipefail
cd "$(dirname "$0")/.."
prefix="netdoctor-$$-$RANDOM"
image="$prefix:check"
cleanup() {
    docker rm -f "$prefix-agent" "$prefix-client" >/dev/null 2>&1 || true
    docker network rm "$prefix" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker build -q -t "$image" -f scripts/Dockerfile src
docker network create --internal "$prefix" >/dev/null
for scenario in same-domain different-domain wrong-key; do
    echo "Testing $scenario"
    export NETDOCTOR_KEY
    NETDOCTOR_KEY=$(openssl rand -hex 32)
    domain=41
    expected=0
    if [[ $scenario == different-domain ]]; then domain=42; expected=1; fi
    docker run -d --name "$prefix-agent" --network "$prefix" -e NETDOCTOR_KEY \
        -e ROS_DOMAIN_ID=41 "$image" agent --bind 0.0.0.0 --timeout 20 >/dev/null
    for _ in {1..50}; do
        if docker logs "$prefix-agent" 2>&1 | grep -q '^Ready'; then break; fi
        sleep 0.2
    done
    docker logs "$prefix-agent" 2>&1 | grep -q '^Ready' || { docker logs "$prefix-agent"; exit 1; }
    address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$prefix-agent")
    if [[ $scenario == wrong-key ]]; then NETDOCTOR_KEY=$(openssl rand -hex 32); expected=2; fi
    status=0
    output=$(docker run --rm --name "$prefix-client" --network "$prefix" -e NETDOCTOR_KEY \
        -e ROS_DOMAIN_ID="$domain" "$image" test "$address" --json) || status=$?
    echo "$output"
    [[ $status == "$expected" ]]
    [[ $(docker wait "$prefix-agent") == "$expected" ]]
    python3 - "$scenario" "$output" <<'PY'
import json
import sys
scenario, data = sys.argv[1], json.loads(sys.argv[2])
if scenario == 'wrong-key':
    assert 'Authentication failed' in data['error']
else:
    assert data['control'] == 'PASS'
    assert ('domain' in data['differences']) == (scenario == 'different-domain')
    for key in ('client_to_agent', 'agent_to_client'):
        row = data[key]
        assert row['udp'] == row['multicast'] == 'PASS'
        assert row['ros_message'] == row['ros_match'] == (
            'PASS' if scenario == 'same-domain' else 'FAIL')
PY
    docker rm "$prefix-agent" >/dev/null
done
