#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")/.."
source scripts/env.bash
for script in scripts/*.bash; do bash -n "$script"; done
colcon build
source scripts/env.bash
colcon test --return-code-on-test-failure || { colcon test-result --verbose; exit 1; }
colcon test-result --verbose
python3 - <<'PY'
from importlib.metadata import version
from xml.etree import ElementTree

manifest = ElementTree.parse("src/ros2netdoctor/package.xml")
assert version("ros2netdoctor") == manifest.findtext("version")
PY
python3 scripts/rmw-smoke.py
