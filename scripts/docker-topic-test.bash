#!/usr/bin/env bash
# Run only disposable test containers. No ports are published to the host.
set -euo pipefail
cd "$(dirname "$0")/.."
prefix="netdoctor-$$-$RANDOM"
image="$prefix:check"
cleanup() {
    docker rm -f "$prefix-agent" "$prefix-client" "$prefix-fixture" >/dev/null 2>&1 || true
    docker network rm "$prefix" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker build -q -t "$image" -f scripts/Dockerfile src
docker network create --internal "$prefix" >/dev/null
docker run -d --name "$prefix-fixture" --network "$prefix" -e ROS_DOMAIN_ID=41 \
    --entrypoint /ros_entrypoint.sh "$image" python3 -c "$(cat scripts/topic-fixture.py)" >/dev/null
export NETDOCTOR_KEY
for scenario in same-domain different-domain bad silent missing graph; do
    echo "Testing $scenario"
    NETDOCTOR_KEY=$(openssl rand -hex 32)
    expected=1
    domain=41
    args=(--duration 2)
    case "$scenario" in
        same-domain|different-domain)
            topic=/ticks
            if [[ $scenario == same-domain ]]; then expected=0; else domain=42; fi
            docker run -d --name "$prefix-agent" --network "$prefix" -e NETDOCTOR_KEY \
                -e ROS_DOMAIN_ID=41 "$image" agent --bind 0.0.0.0 --timeout 20 >/dev/null
            for _ in {1..50}; do
                if docker logs "$prefix-agent" 2>&1 | grep -q '^Ready'; then break; fi
                sleep 0.2
            done
            address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$prefix-agent")
            args+=(--peer "$address");;
        graph) topic=/ticks; expected=0; args=(--graph-only);;
        *) topic="/$scenario";;
    esac
    status=0
    output=$(docker run --rm --name "$prefix-client" --network "$prefix" -e NETDOCTOR_KEY \
        -e ROS_DOMAIN_ID="$domain" "$image" topic "$topic" "${args[@]}" --json) || status=$?
    echo "$output"
    [[ $status == "$expected" ]] || { docker logs "$prefix-fixture"; exit 1; }
    if [[ $scenario == *-domain ]]; then
        [[ $(docker wait "$prefix-agent") == "$expected" ]] || { docker logs "$prefix-agent"; exit 1; }
        docker rm "$prefix-agent" >/dev/null
    fi
    python3 - "$scenario" "$output" <<'PY'
import json
import sys
case, text = sys.argv[1:]
assert 'private-sample' not in text
data = json.loads(text)
local = data['local']
if case == 'same-domain':
    assert not data['differences'] and not local['issues']
    assert len(local['subscribers']) == 1
    for side in (local, data['peer']):
        assert 5 < side['sample']['hz'] < 15
        assert side['sample']['mean_header_age_ms'] is not None
elif case == 'different-domain':
    assert 'NO_PUBLISHER' in local['issues'] and 'publishers' in data['differences']
    assert data['peer']['sample']['messages'] > 0
elif case == 'bad':
    assert 'QOS_MISMATCH' in local['issues'] and local['sample']['messages'] > 0
elif case == 'silent':
    assert 'NO_MESSAGES' in local['issues']
elif case == 'missing':
    assert 'NO_PUBLISHER' in local['issues']
else:
    assert local['sample'] is None and len(local['subscribers']) == 1
PY
done
