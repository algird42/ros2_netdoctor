import argparse
import json
import os
from pathlib import Path
import socket
from xml.etree import ElementTree

import pytest

from ros2netdoctor import interfaces as links
from ros2netdoctor.command import NetworkDoctor
from ros2netdoctor.session import bind_device


def arguments(*args):
    parser = argparse.ArgumentParser()
    NetworkDoctor().add_arguments(parser, 'ros2 netdoctor')
    return parser.parse_args(['interfaces', *args])


@pytest.fixture
def sample(monkeypatch):
    row = dict(name='tun_test', up=True, mtu=1400, ipv4=['192.0.2.8'],
               multicast=True, loopback=False, tunnel=True)
    monkeypatch.setattr(links, 'interfaces', lambda show: [row])
    monkeypatch.setattr(links, 'loop_check', lambda *args: 'PASS')
    monkeypatch.setattr(links, 'route', lambda show, target=None, device=None:
                        [{'dev': device or ('tun_test' if target else 'wifi0')}])
    return row


def test_private_by_default(sample):
    data = links.diagnose(arguments())
    assert '192.0.2.8' not in json.dumps(data)
    assert data['interfaces'][0]['multicast_oif'] == 'tun_test'
    assert any(f.startswith('MULTICAST_ROUTE_DIFFERS') for f in data['findings'])
    shown = links.diagnose(arguments('--show-addresses'))
    assert shown['interfaces'][0]['ipv4'] == sample['ipv4']


@pytest.mark.parametrize('updates,status', [
    ({'up': False}, 'SKIP'), ({'ipv4': []}, 'SKIP'), ({'ipv4': None}, 'UNKNOWN')])
def test_inactive(sample, updates, status):
    sample.update(updates)
    result = links.inspect_link(sample, False)
    assert result['udp_local'] == result['multicast_local'] == status


@pytest.mark.parametrize('args', [
    ['--peer', '192.0.2.1'], ['--interface', 'missing'], ['--pin-dds'],
    ['--interface', 'tun_test', '--peer', '239.0.0.1']])
def test_invalid_selection(sample, args):
    with pytest.raises(ValueError):
        links.diagnose(arguments(*args))


def test_selected_source(sample, monkeypatch):
    def execute(args):
        assert args.source == sample['ipv4'][0]
        assert args.interface == sample['name']
        return {'control': 'PASS'}
    monkeypatch.setattr(links, 'execute', execute)
    report = links.diagnose(arguments('--interface', 'tun_test', '--peer', '192.0.2.2'))
    assert report['dds_selection'] == 'automatic'
    assert '192.0.2.' not in json.dumps(report)


def test_profile_cleanup(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(links.rclpy, 'get_rmw_implementation_identifier', lambda: 'rmw_fastrtps_cpp')
    key = 'FASTRTPS_DEFAULT_PROFILES_FILE'
    for variable in (key, 'FASTDDS_DEFAULT_PROFILES_FILE', 'FASTDDS_BUILTIN_TRANSPORTS',
                     'SKIP_DEFAULT_XML'):
        monkeypatch.delenv(variable, raising=False)
    with pytest.raises(RuntimeError):
        with links.udp_profile('192.0.2.4'):
            path = Path(os.environ[key])
            xml = ElementTree.parse(path)
            assert xml.findtext('.//{*}address') == '192.0.2.4'
            assert xml.findtext('.//{*}useBuiltinTransports') == 'false'
            raise RuntimeError
    assert key not in os.environ and not path.exists()
    monkeypatch.setenv(key, 'existing.xml')
    with pytest.raises(ValueError):
        with links.udp_profile('192.0.2.4'):
            pytest.fail('Existing profile overridden')
    assert os.environ[key] == 'existing.xml'


def test_loopback_udp():
    assert links.loop_check('127.0.0.1', False) == 'PASS'


def test_bind_device():
    with socket.socket() as sock:
        bind_device(sock, 'lo')
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16) == b"lo" + bytes(1)


def test_cyclone_profile(monkeypatch):
    monkeypatch.setattr(links.rclpy, 'get_rmw_implementation_identifier', lambda: 'rmw_cyclonedds_cpp')
    monkeypatch.delenv('CYCLONEDDS_URI', raising=False)
    with links.udp_profile('192.0.2.4') as selection:
        assert selection == 'cyclonedds_interface_profile_requested'
        xml = ElementTree.fromstring(os.environ['CYCLONEDDS_URI'])
        assert xml.find('./Domain/General/Interfaces/NetworkInterface').get('address') == '192.0.2.4'
    assert 'CYCLONEDDS_URI' not in os.environ
    monkeypatch.setenv('CYCLONEDDS_URI', 'file:///existing.xml')
    with pytest.raises(ValueError, match='Existing Cyclone'):
        with links.udp_profile('192.0.2.4'):
            pytest.fail('Existing profile overridden')
    assert os.environ['CYCLONEDDS_URI'] == 'file:///existing.xml'
