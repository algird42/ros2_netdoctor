import argparse
import json

from ros2netdoctor.command import NetworkDoctor, snapshot


def test_defaults():
    data = snapshot({})
    assert data['domain_id'] == '0'
    assert data['discovery_range'] == 'unset'
    assert data['static_peers_configured'] is False


def test_allowlist():
    data = snapshot({'ROS_STATIC_PEERS': 'private-peer', 'TOKEN': 'private-token'})
    assert data['static_peers_configured']
    assert 'private-' not in json.dumps(data)


def test_json(monkeypatch, capsys):
    monkeypatch.setenv('ROS_DOMAIN_ID', '42')
    command = NetworkDoctor()
    parser = argparse.ArgumentParser()
    command.add_arguments(parser, 'ros2 netdoctor')
    assert command.main(parser=parser, args=parser.parse_args(['local', '--json'])) == 0
    assert json.loads(capsys.readouterr().out)['domain_id'] == '42'


def test_restricted_environment(monkeypatch):
    def denied():
        raise PermissionError

    monkeypatch.setattr('psutil.net_if_stats', denied)
    assert snapshot({})['interfaces_up'] is None


def test_unexpected_route_json(monkeypatch):
    from types import SimpleNamespace
    from ros2netdoctor.network import route
    monkeypatch.setattr('subprocess.run', lambda *a, **kw: SimpleNamespace(stdout=b'[null]'))
    assert route(False) is None
