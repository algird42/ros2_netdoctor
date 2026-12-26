import argparse
from collections import Counter
from types import SimpleNamespace

import pytest

from ros2netdoctor import daemon
from ros2netdoctor.command import NetworkDoctor


def test_tag():
    command = ['python3', '-c', 'from ros2cli.daemon.daemonize import main; main()',
               '--name', 'ros2-daemon', '--ros-domain-id', '42',
               '--rmw-implementation', 'rmw_fastrtps_cpp']
    assert daemon.daemon_tag(command) == (42, 'rmw_fastrtps_cpp')
    assert daemon.daemon_tag(command[:-2]) is None
    assert daemon.daemon_tag(['python3', 'other.py'] + command[3:]) is None


def test_graph_names():
    node = SimpleNamespace(
        get_node_names_and_namespaces=lambda: [('x', '/ns'), ('x', '/ns'), ('_observer', '/'),
                                               ('_daemon', '/'), ('child', '/_hidden')],
        get_topic_names_and_types=lambda: [('/a', ['T', 'U']), ('/ns/_private', ['T'])],
        get_service_names_and_types=lambda: [('/a', ['S'])])
    view = daemon.graph(node, '/_observer', False)
    assert view['nodes'] == {'/ns/x': 2}
    assert daemon.counts(view) == dict(nodes=2, topics=2, services=1)
    hidden = daemon.graph(node, '/_observer', True)
    assert '/_observer' not in hidden['nodes']
    assert '/_daemon' in hidden['nodes']
    assert '/ns/_private [T]' in hidden['topics']


def test_differences():
    first = dict(direct={'nodes': Counter(['a', 'a', 'b'])}, daemon={'nodes': Counter(['a', 'c'])})
    last = dict(direct={'nodes': Counter(['a', 'a'])}, daemon={'nodes': Counter(['a', 'c', 'd'])})
    delta = daemon.compare(first, last)
    assert delta['persistent'] == {'direct_only': {'nodes': ['a']}, 'daemon_only': {'nodes': ['c']}}
    assert delta['transient'] == {'direct_only': {'nodes': ['b']}, 'daemon_only': {'nodes': ['d']}}


@pytest.mark.parametrize('status,findings,expected', [
    ('not_running', ['NO_DAEMON'], 0), ('running', ['GRAPH_CHANGED'], 0),
    ('running', ['GRAPH_MISMATCH'], 1), ('running', ['RMW_MISMATCH'], 1),
    ('unavailable', ['DAEMON_UNREACHABLE'], 2)])
def test_daemon_exit(monkeypatch, status, findings, expected):
    monkeypatch.setattr(daemon, 'observe', lambda args: dict(status=status, findings=findings))
    command = NetworkDoctor()
    parser = argparse.ArgumentParser()
    command.add_arguments(parser, 'ros2 netdoctor')
    args = parser.parse_args(['daemon', '--json'])
    assert command.main(parser=parser, args=args) == expected
