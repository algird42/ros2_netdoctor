import argparse
from array import array
import struct
from types import SimpleNamespace

import pytest

from ros2netdoctor.command import NetworkDoctor
from ros2netdoctor.sweep import Link, metrics, plan, validate


def config(**updates):
    return dict({'sizes': [64, 1024], 'rate': 10, 'count': 20, 'qos': 'both',
                 'direction': 'forward'}, **updates)


def test_cli():
    parser = argparse.ArgumentParser()
    NetworkDoctor().add_arguments(parser, 'ros2 netdoctor')
    args = parser.parse_args(['sweep', '127.0.0.1', '--sizes', '64,1k,1M'])
    assert plan(args) == config(sizes=[64, 1024, 1048576])
    args.sizes = '1MB'
    with pytest.raises(ValueError):
        plan(args)


@pytest.mark.parametrize('updates', [
    {'sizes': []}, {'sizes': [7]}, {'sizes': [4194305]}, {'sizes': [64] * 13},
    {'count': 1}, {'rate': True}, {'rate': 101}, {'direction': 'both', 'count': 500},
    {'qos': 'arbitrary'}, {'sizes': [4194304], 'rate': 10},
    {'sizes': [1048576] * 10, 'count': 15}, {'extra': 1},
])
def test_agent_rechecks_limits(updates):
    with pytest.raises(ValueError):
        validate(config(**updates))


def test_metrics():
    row = metrics(1000, 5, 4, 0.5, [3, 1, 2])
    assert row['lost'] == 1 and row['loss_pct'] == 20 and row['acks'] == 3
    assert row['goodput_mbps'] == 0.064 and row['actual_hz'] == 10
    assert row['rtt_p50_ms'] == 2 and row['rtt_p95_ms'] == row['rtt_p99_ms'] == 3
    assert row['jitter_ms'] == 0.816
    assert row['status'] == 'LOSS'


def test_ack_loss_is_not_message_loss():
    row = metrics(64, 2, 2, 1, [])
    assert row['loss_pct'] == 0 and row['status'] == 'ACK_LOSS'
    assert row['rtt_p50_ms'] is None and row['jitter_ms'] is None
    with pytest.raises(ValueError):
        metrics(64, 2, 0, 1, [1])


def test_receiver_filters_duplicates_and_late_samples():
    acks = []
    link = Link.__new__(Link)
    link.sender = False
    link.pub = SimpleNamespace(publish=lambda msg: acks.append(msg.data))
    link.reset(3, 8, 2)
    for index, seq in [(2, 1), (3, 0), (3, 2), (3, 2), (3, 3)]:
        link.receive(SimpleNamespace(data=array('B', struct.pack('!II', index, seq))))
    assert link.seen - {0} == {2}
    assert acks == [3 << 32, (3 << 32) + 2]


@pytest.mark.parametrize('change', [
    {'received': True}, {'acks': 4}, {'status': 'LOSS'}, {'extra': 0},
    {'actual_hz': 'fast'}, {'jitter_ms': float('inf')}, {'rtt_p99_ms': -1}])
def test_peer_metrics(change):
    from ros2netdoctor.sweep import validate_metrics
    row = metrics(64, 3, 3, 1, [1, 2, 3])
    validate_metrics(row, 3, 3)
    with pytest.raises(ValueError):
        validate_metrics(dict(row, **change), 3, 3)
    with pytest.raises(ValueError):
        metrics(64, 3, True, 1, [])
