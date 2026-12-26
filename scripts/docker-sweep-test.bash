#!/usr/bin/env bash
# Compare both policies on an internal bridge, with no published ports.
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
mkdir -p reports
out=$(mktemp -d reports/sweep-XXXXXXXX)
echo "Reports: $out"
export NETDOCTOR_KEY
for scenario in comparison large reverse mismatch; do
    NETDOCTOR_KEY=$(openssl rand -hex 32)
    domain=41
    expected=0
    case "$scenario" in
        comparison) args=(--count 30 --rate 10 --sizes 64,1K,16K,64K,256K,1M);;
        large) args=(--count 30 --rate 10 --sizes 1M,256K);;
        reverse) args=(--count 5 --rate 10 --sizes 1K --direction both);;
        mismatch) args=(--count 2 --sizes 64); domain=42; expected=1;;
    esac
    docker run -d --name "$prefix-agent" --network "$prefix" -e NETDOCTOR_KEY \
        -e ROS_DOMAIN_ID=41 "$image" agent --bind 0.0.0.0 --timeout 25 --json >/dev/null
    for _ in {1..50}; do
        if docker logs "$prefix-agent" 2>&1 | grep -q '^Ready'; then break; fi
        sleep 0.2
    done
    address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$prefix-agent")
    status=0
    docker run --rm --name "$prefix-client" --network "$prefix" -e NETDOCTOR_KEY \
        -e ROS_DOMAIN_ID="$domain" "$image" sweep "$address" "${args[@]}" --json > "$out/$scenario.json" || status=$?
    if ((status > 1)); then cat "$out/$scenario.json"; docker logs "$prefix-agent"; exit 1; fi
    [[ $(docker wait "$prefix-agent") == "$status" ]]
    docker logs "$prefix-agent" > "$out/$scenario-agent.json" 2>/dev/null
    docker rm "$prefix-agent" >/dev/null
    python3 - "$out" "$scenario" "$status" "$expected" <<'PY'
import json
from pathlib import Path
import sys
path, case, status, expected = sys.argv[1:]
data = json.loads((Path(path) / (case + '.json')).read_text())
assert data == json.loads((Path(path) / (case + '-agent.json')).read_text())
rows = data['rows']
assert len(rows) == dict(comparison=12, large=4, reverse=4, mismatch=2)[case]
assert {r['qos'] for r in rows} == {'reliable', 'best_effort'}
for r in rows:
    print(case, r['direction'], r['bytes'], r['qos'], r['status'], r.get('received'), r.get('rtt_p95_ms'))
    if case == 'mismatch':
        assert r['status'] == 'NO_MATCH' and r['sent'] == 0
    else:
        assert r['sent'] == data['sweep']['count']
        assert 0 <= r['acks'] <= r['received'] <= r['sent']
        assert r['received'] + r['lost'] == r['sent']
        if r['acks']:
            assert 0 < r['rtt_p50_ms'] <= r['rtt_p95_ms'] <= r['rtt_p99_ms']
if case == 'reverse':
    assert {r['direction'] for r in rows} == {'forward', 'reverse'}
if case not in ('comparison', 'large'):
    assert status == expected
else:
    assert int(status) == int(any(r['status'] != 'PASS' for r in rows))
PY
done
