#!/usr/bin/env bash
# The daemon, fixture and observer share a disposable container's loopback.
set -euo pipefail
cd "$(dirname "$0")/.."
image="netdoctor-daemon-$$-$RANDOM:check"
trap 'docker image rm "$image" >/dev/null 2>&1 || true' EXIT
docker build -q -t "$image" -f scripts/Dockerfile src
docker run --rm --network none -i --entrypoint /ros_entrypoint.sh "$image" bash -e <<'BASH'
source /ws/install/local_setup.bash
export ROS_DOMAIN_ID=41 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
ros2 netdoctor daemon --duration 1 --json > /tmp/stopped
ros2 daemon status | grep -q 'not running'
ros2 daemon start
ros2 topic pub -r 5 /demo std_msgs/msg/String '{data: hello}' --node-name example >/tmp/pub.log 2>&1 &
fixture=$!
sleep 2
kill -0 "$fixture" || { cat /tmp/pub.log; exit 1; }
ros2 netdoctor daemon --duration 6 --json > /tmp/healthy
ros2 daemon status | grep -q 'is running'
ROS_DOMAIN_ID=42 ros2 netdoctor daemon --duration 1 --json > /tmp/other
ros2 daemon stop
ROS_AUTOMATIC_DISCOVERY_RANGE=OFF ros2 daemon start
sleep 1
status=0
ros2 netdoctor daemon --duration 6 --json > /tmp/mismatch || status=$?
cat /tmp/{stopped,healthy,other,mismatch}
test "$status" = 1
python3 - <<'PY'
import json
from pathlib import Path

def report(case):
    return json.loads(Path('/tmp', case).read_text())

assert report('stopped')['status'] == 'not_running'
healthy = report('healthy')
assert healthy['status'] == 'running' and healthy['direct']['nodes'] >= 1
assert healthy['daemon_rmw'] == healthy['rmw']
assert healthy["direct"] == healthy["daemon"] and "GRAPH_MISMATCH" not in healthy["findings"]
assert report('other')['other_daemon_domains'] == [41]
assert report('other')['status'] == 'not_running'
mismatch = report('mismatch')
assert 'GRAPH_MISMATCH' in mismatch['findings']
only = mismatch['differences']['persistent']['direct_only']
assert '/demo [std_msgs/msg/String]' in only['topics']
assert '/example' in only['nodes']
PY
BASH
