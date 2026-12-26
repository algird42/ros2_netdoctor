#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
prefix="netdoctor-$$-$RANDOM"
image="$prefix:check"
cleanup() {
    docker rm -f "$prefix-fixture" "$prefix-tty" "$prefix-monitor" >/dev/null 2>&1 || true
    docker network rm "$prefix" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker build -q -t "$image" -f scripts/Dockerfile src
docker network create --internal "$prefix" >/dev/null
opts=(--network "$prefix" -e ROS_DOMAIN_ID=41)
docker run -d --name "$prefix-fixture" "${opts[@]}" --entrypoint /ros_entrypoint.sh \
    "$image" python3 -c "$(cat scripts/topic-fixture.py)" >/dev/null
docker run --rm -i --name "$prefix-tty" "${opts[@]}" --entrypoint /ros_entrypoint.sh \
    "$image" python3 - < scripts/monitor-tty-test.py
docker run --rm --name "$prefix-monitor" "${opts[@]}" "$image" monitor \
    --watch /ticks --watch /silent --duration 6 --interface eth0 --json | python3 -c '
import json, sys
data = json.load(sys.stdin)
rows = {r["name"]: r for r in data["topics"]}
print(data["nodes"], rows["/ticks"], rows["/silent"], data["history"][-1])
assert data["nodes"].get("/fixture") == 1
assert rows["/ticks"]["subs"] == 1 and 6 <= rows["/ticks"]["hz"] <= 14
assert rows["/ticks"]["mbps"] > 0 and rows["/silent"]["state"] == "IDLE"
assert rows["/bad"]["hz"] is None and rows["/bad"]["qos_mismatch"]
assert any(e["kind"] == "QOS" for e in data["events"])
assert any(p["rx"] for p in data["history"])
assert any(e["kind"] == "LIVE" for e in data["events"])'
docker run -d --name "$prefix-monitor" "${opts[@]}" "$image" monitor \
    --watch /ticks --duration 12 --event-log /tmp/events.jsonl --json >/dev/null
sleep 6
docker kill --signal INT "$prefix-fixture" >/dev/null
[[ $(docker wait "$prefix-monitor") == 0 ]]
docker cp "$prefix-monitor:/tmp/events.jsonl" - | tar -xO | grep -q '"kind": "NODE-"'
docker logs "$prefix-monitor" | python3 -c '
import json, sys
data = json.load(sys.stdin)
events = {(r["kind"],r["text"]) for r in data["events"]}
print(sorted(events))
assert {("NODE+", "/fixture"), ("NODE-", "/fixture"), ("TOPIC-", "/ticks")} <= events'
