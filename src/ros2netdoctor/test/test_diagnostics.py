import json
import socket
from types import SimpleNamespace

import pytest

from ros2netdoctor import network
from ros2netdoctor.command import snapshot
from ros2netdoctor.dds import inspect_xml, profiles
from ros2netdoctor.rules import diagnose


@pytest.fixture
def report(monkeypatch):
    monkeypatch.setattr('ros2netdoctor.command.rclpy.get_rmw_implementation_identifier',
                        lambda: 'rmw_fastrtps_cpp')
    monkeypatch.setattr(network, 'route', lambda *args: [])
    return snapshot({})


def codes(report):
    return {item['code'] for item in diagnose(report)}


@pytest.mark.parametrize('domain', ['-1', '0x10', 'abc', '3.5', '1' * 5000])
def test_bad_domain(report, domain):
    report['domain_id'] = domain
    assert 'DOMAIN_INVALID' in codes(report)


def test_domain_boundary(report):
    report['domain_id'] = '232'
    assert 'DOMAIN_PORTS' not in codes(report)
    report['domain_id'] = '233'
    assert 'DOMAIN_PORTS' in codes(report)


def test_discovery(report):
    report['discovery_range'] = 'LOCALHOST'
    assert 'LOCAL_ONLY' in codes(report)
    report['static_peers_configured'] = True
    assert 'LOCAL_ONLY' not in codes(report)
    report['discovery_range'] = 'OFF'
    assert 'DISCOVERY_OFF' in codes(report)
    report['discovery_range'] = 'INVALID'
    assert 'DISCOVERY_RANGE' in codes(report)
    report['rmw'] = 'rmw_zenoh_cpp'
    assert 'DISCOVERY_RANGE' not in codes(report)


def test_profiles(tmp_path):
    key = 'FASTRTPS_DEFAULT_PROFILES_FILE'
    path = tmp_path / 'private.xml'
    env = {key: str(path)}
    assert profiles(env, 'rmw_fastrtps_cpp')[key] == 'unreadable'
    path.write_text('<profiles>')
    assert profiles(env, 'rmw_fastrtps_cpp')[key] == 'invalid_xml'
    path.write_text('<profiles/>')
    assert profiles(env, 'rmw_fastrtps_cpp')[key] == 'well_formed'
    assert profiles(env, 'rmw_cyclonedds_cpp')[key] == 'other_vendor'
    assert inspect_xml(path.as_uri(), True) == 'well_formed'


def test_cyclone_inline():
    assert inspect_xml('<CycloneDDS/>', True) == 'well_formed'
    assert inspect_xml('<!DOCTYPE a><a/>', True) == 'unchecked'
    assert inspect_xml('<a>' + 'x' * 1048576 + '</a>', True) == 'unchecked'


def test_route_privacy(monkeypatch):
    def run(args, **kwargs):
        assert args == ['ip', '-j', '-4', 'route', 'get', '192.0.2.5']
        return SimpleNamespace(stdout='[{"dev":"eth0","dst":"192.0.2.5","gateway":"192.0.2.1"}]')
    monkeypatch.setattr(network.subprocess, 'run', run)
    assert network.route(False, '192.0.2.5') == [{'dev': 'eth0'}]
    assert network.route(True, '192.0.2.5')[0]['gateway'] == '192.0.2.1'


def test_ip_missing(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError
    monkeypatch.setattr(network.subprocess, 'run', missing)
    assert network.route(False) is None


def test_tunnel_and_redaction(monkeypatch, report):
    stats = SimpleNamespace(flags='up,pointopoint', isup=True, mtu=1400)
    addr = SimpleNamespace(family=socket.AF_INET, address='192.0.2.3')
    monkeypatch.setattr(network.psutil, 'net_if_stats', lambda: {'tun1': stats})
    monkeypatch.setattr(network.psutil, 'net_if_addrs', lambda: {'tun1': [addr]})
    report['interfaces'] = network.interfaces(False)
    report['routes'] = {'main_default': [{'dev': 'eth0'}], 'multicast': [{'dev': 'tun1'}]}
    assert '192.0.2.3' not in json.dumps(report)
    assert network.interfaces(True)[0]['ipv4'] == ['192.0.2.3']
    assert {'MTU', 'ROUTE_SELECTION', 'NO_MULTICAST'} <= codes(report)
    assert not any(f['level'] == 'FAIL' for f in diagnose(report))


def test_xml_hints_are_redacted():
    hints = {}
    xml = ('<CycloneDDS xmlns="urn:example"><NetworkInterface address="192.0.2.4"/>'
           '<AllowMulticast>false</AllowMulticast></CycloneDDS>')
    profiles({'CYCLONEDDS_URI': xml}, 'rmw_cyclonedds_cpp', hints)
    assert hints == {'CYCLONEDDS_URI': ['interface_selection', 'multicast_policy']}
