from copy import copy
from types import SimpleNamespace

import pytest
from rclpy.qos import LivelinessPolicy, qos_profile_default, qos_profile_sensor_data
from rclpy.type_hash import TypeHash

from ros2netdoctor.topic import analyze, Samples, summary, topic_status, validate


def endpoint(kind='std_msgs/msg/String', digest=1, qos=qos_profile_default):
    qos = copy(qos)
    qos.liveliness = LivelinessPolicy.AUTOMATIC
    return SimpleNamespace(node_namespace='/test', node_name='node', topic_type=kind,
                           topic_type_hash=TypeHash(1, bytes([digest]) * 32) if digest else TypeHash(),
                           qos_profile=qos)


@pytest.mark.parametrize('name,seconds', [('relative', 3), ('/scan', 8), ('/a//b', 1),
                                          ('/a', True), ('/a', -1)])
def test_bad_request(name, seconds):
    with pytest.raises(ValueError):
        validate(dict(name=name, seconds=seconds))


def test_qos_direction():
    sensor = endpoint(qos=qos_profile_sensor_data)
    normal = endpoint()
    assert not analyze([normal], [sensor])['issues']
    report = analyze([sensor], [normal, sensor])
    assert report['issues'] == ['QOS_MISMATCH']
    assert len(report['pairs']) == 1
    assert report['pairs'][0]['subscriber'] == 0


def test_type_comparison():
    assert 'TYPE_MISMATCH' in analyze([endpoint()], [endpoint('std_msgs/msg/Int32')])['issues']
    assert 'HASH_MISMATCH' in analyze([endpoint()], [endpoint(digest=2)])['issues']
    assert not analyze([endpoint()], [endpoint(digest=0)])['issues']


def test_summary_privacy():
    report = analyze([endpoint()], [])
    report.update(domain='0', sample=None, publisher_set='opaque')
    assert '/test/node' not in str(summary(report))
    assert topic_status({'local': report}) == 0
    assert topic_status({'local': report, 'peer': analyze([], [])}) == 1


def test_rate(monkeypatch):
    samples = Samples()
    clock = iter([0, 0.1, 0.2])
    monkeypatch.setattr('ros2netdoctor.topic.time.monotonic', lambda: next(clock))
    samples.receive(object())
    assert samples.stats()['hz'] is None
    samples.receive(object())
    samples.receive(object())
    assert samples.stats() == {'messages': 3, 'hz': 10, 'mean_header_age_ms': None}


def test_unknown_liveliness_is_not_failure():
    pub = endpoint()
    pub.qos_profile = qos_profile_default
    report = analyze([pub], [pub])
    assert report['issues'] == ['QOS_UNCERTAIN']
    assert topic_status({'local': report}) == 0


@pytest.mark.parametrize('change', [
    {'publishers': True}, {'issues': [None]}, {'issues': ['BAD\nCODE']},
    {'sample': {'hz': 10}}, {'domain': 0}])
def test_peer_summary(change):
    from ros2netdoctor.topic import valid_summary
    data = dict(domain='0', publishers=1, subscribers=0, publisher_set='opaque',
                issues=['NO_SUBSCRIBER'], sample=None)
    assert valid_summary(data)
    assert not valid_summary(dict(data, **change))
