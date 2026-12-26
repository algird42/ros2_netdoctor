import json
from types import SimpleNamespace

import pytest

from ros2netdoctor import docker as doctor


def arguments(**kwargs):
    return SimpleNamespace(**dict({'container': None, 'probe': False, 'ros_test': False}, **kwargs))


def test_inventory(monkeypatch):
    calls = []

    def mock(*args):
        calls.append(args)
        if args[0] == 'context':
            return 'unix:///var/run/docker.sock'
        if args[0] == 'ps':
            return 'abc'
        assert args[:2] == ('container', 'inspect')
        return json.dumps(['abc', '/robot', 'running', 'host', 'private', 8192, 1])

    monkeypatch.setattr(doctor, 'docker', mock)
    row, = doctor.diagnose(arguments())['containers']
    assert row['name'] == 'robot' and 'id' not in row
    assert row['findings'] == ['HOST_PRIVATE_SHM']
    assert len(calls) == 3


@pytest.mark.parametrize('name', ['--all', 'a;b', '../robot', 'a b'])
def test_invalid_target(name):
    with pytest.raises(ValueError):
        doctor.metadata(name)


def test_no_implicit_probe():
    with pytest.raises(ValueError):
        doctor.diagnose(arguments(ros_test=True))


def test_remote_context(monkeypatch):
    monkeypatch.setattr(doctor, 'docker', lambda *args: 'ssh://remote')
    with pytest.raises(ValueError, match='local Linux'):
        doctor.diagnose(arguments())


def test_matched_without_delivery():
    side = dict(domain=17, matched=True, rmw='rmw_fastrtps_cpp')
    row = dict(network='host', ipc='private', shm=dict(marker_visibility='isolated'),
               default=dict(host=side, container=side, delivery='FAIL'),
               udp=dict(delivery='PASS'))
    notes = doctor.findings(row)
    assert {'HOST_PRIVATE_SHM', 'MATCHED_WITHOUT_DELIVERY', 'UDP_RECOVERED'} <= set(notes)
    row['udp']['host'] = dict(fastdds_shm_mapped=True)
    assert 'UDP_PROFILE_SHM_ACTIVE' in doctor.findings(row)
    assert 'UDP_RECOVERED' not in doctor.findings(row)


def test_ipc_and_memory_are_independent():
    row = dict(network='bridge', ipc='host', shm=dict(marker_visibility='isolated', free_bytes=0))
    assert set(doctor.findings(row)) == {'SHM_MOUNT_DIFFERS', 'SHM_FULL'}
    row['shm'] = dict(marker_visibility='unknown')
    assert doctor.findings(row) == ['SHM_UNKNOWN']


def test_worker_unavailable(monkeypatch):
    monkeypatch.setattr(doctor, 'worker', lambda command: {'error': 'timeout'})
    assert doctor.trial('robot', 'default')['delivery'] == 'UNKNOWN'
