import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import socket

import pytest

from ros2netdoctor.command import NetworkDoctor
from ros2netdoctor.peer import direction
from ros2netdoctor.probes import CHECKS
from ros2netdoctor.session import Channel


def test_key_required(monkeypatch, capsys):
    monkeypatch.delenv('NETDOCTOR_KEY', raising=False)
    command = NetworkDoctor()
    parser = argparse.ArgumentParser()
    command.add_arguments(parser, 'ros2 netdoctor')
    args = parser.parse_args(['test', '127.0.0.1', '--json'])
    assert command.main(parser=parser, args=args) == 2
    assert 'NETDOCTOR_KEY' in json.loads(capsys.readouterr().out)['error']


def test_direction_unknown():
    source = {'sent': dict.fromkeys(CHECKS, True)}
    sink = {'received': dict.fromkeys(CHECKS, True)}
    source['sent']['udp'] = False
    sink['received']['multicast'] = None
    sink['received']['ros_message'] = False
    assert direction(source, sink) == dict(udp='UNKNOWN', multicast='UNKNOWN',
                                           ros_match='PASS', ros_message='FAIL')


@pytest.mark.parametrize('bad_key', [True, False])
def test_channel(bad_key):
    a, b = socket.socketpair()

    def exchange(sock, key, role):
        with sock:
            channel = Channel(sock, key, role)
            return channel.exchange(b'settings', {'agent': role})

    with ThreadPoolExecutor(2) as pool:
        agent = pool.submit(exchange, a, b'a' * 32, True)
        client = pool.submit(exchange, b, (b'b' if bad_key else b'a') * 32, False)
        if bad_key:
            for task in (agent, client):
                with pytest.raises(ValueError, match='Authentication failed'):
                    task.result()
        else:
            assert agent.result() == {'agent': False}
            assert client.result() == {'agent': True}


def test_invalid_probe(monkeypatch):
    from types import SimpleNamespace
    from ros2netdoctor import peer
    monkeypatch.setattr(peer, 'probe', lambda *args: {})
    channel = SimpleNamespace(out=b'client', exchange=lambda phase, value:
                              value if phase == b'settings' else {'sent': 'invalid'})
    with pytest.raises(ValueError, match='probe results'):
        peer.session(channel, 45800)
