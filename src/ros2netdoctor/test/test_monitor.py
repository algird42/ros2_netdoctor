import argparse
import curses
from io import StringIO
import json
from types import SimpleNamespace

import pytest

from ros2netdoctor import monitor
from ros2netdoctor.command import NetworkDoctor
from ros2netdoctor.monitor_ui import View, spark, number


def test_counters():
    def io(rx, tx, drops):
        return SimpleNamespace(bytes_recv=rx, bytes_sent=tx, dropin=drops, dropout=0)
    old = {'eth0': io(500, 100, 3), 'gone': io(3, 4, 5)}
    new = {'eth0': io(250500, 10, 6), 'new': io(99999, 200, 100)}
    assert monitor.network_rates(old, new, 2) == dict(rx=1, tx=0, drops=3)
    assert monitor.network_rates(old, {}, 1)['rx'] is None


def test_sampling(monkeypatch):
    monkeypatch.setattr(monitor.time, 'monotonic', lambda: 11)
    meter = monitor.Meter(10)
    meter.receive(b'x' * 100)
    meter.receive(b'x' * 150)
    assert meter.sample(12) == dict(state='LIVE', age_s=1, hz=1, mbps=0.001)
    assert meter.sample(14) == dict(state='IDLE', age_s=3, hz=0, mbps=0)


def test_history_and_log(monkeypatch):
    monkeypatch.setattr(monitor, 'counters', lambda _: {})
    node = SimpleNamespace(context=SimpleNamespace(get_domain_id=lambda: 5))
    log = StringIO()
    model = monitor.Monitor(node, SimpleNamespace(watch=[], interface=None), log)
    for i in range(220):
        model.event('NODE+', str(i))
        model.sample_network(model.last + 1)
    assert len(model.history) == 120 and len(model.events) == 200
    assert json.loads(log.getvalue().splitlines()[0])['kind'] == 'START'
    assert len(log.getvalue().splitlines()) == 221
    for i in range(17):
        model.toggle('/t' + str(i))
    assert len(model.watch) == 16 and model.events[-1]['kind'] == 'LIMIT'


def test_spark():
    assert spark([0, 1, None, 2], 3, True) == '+ @'
    assert spark([None, 0], 4) == '   ▁'
    assert number(None) == '-'
    assert number(0.003, 3) == '0.003'


def test_navigation():
    data = dict(topics=[dict(name='/foo', hz=None), dict(name='/bar', hz=8)],
                nodes={'/test': 1}, events=[])
    view = View()
    model = SimpleNamespace(snapshot=lambda: data.copy())
    view.rows(data)
    assert view.selected == '/bar'
    view.key(curses.KEY_DOWN, model)
    view.rows(data)
    assert view.selected == '/foo'
    for key in '/bar\n':
        view.key(ord(key), model)
    assert len(view.rows(data)) == 1 and view.selected == '/bar'
    view.key(27, model)
    view.key(ord('s'), model)
    assert view.rows(data)[0]['hz'] == 8
    view.key(ord(' '), model)
    assert view.frozen
    view.key(ord('n'), model)
    assert view.rows(data)[0]['name'] == '/test'
    view.key(ord('e'), model)
    assert not view.rows(data)
    assert not view.key(ord('q'), model)


@pytest.mark.parametrize('options', [['--duration', '0'], ['--watch', 'relative'],
                                     ['--duration', '86401']])
def test_invalid_cli(options, capsys):
    parser = argparse.ArgumentParser()
    command = NetworkDoctor()
    command.add_arguments(parser, 'ros2 netdoctor')
    args = parser.parse_args(['monitor', '--json', *options])
    assert command.main(parser=parser, args=args) == 2
    assert 'error' in json.loads(capsys.readouterr().out)
