"""Inspect a topic without forwarding message payloads."""

from contextlib import ExitStack
import hashlib
import math
import os
import re
import secrets
import time

import rclpy
from rclpy.context import Context
from rclpy.exceptions import InvalidTopicNameException
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSCompatibility, qos_check_compatible, qos_profile_sensor_data
from rclpy.validate_full_topic_name import validate_full_topic_name
from rosidl_runtime_py.utilities import get_message


def validate(request):
    if not isinstance(request, dict) or set(request) != {'name', 'seconds'}:
        raise ValueError('Invalid topic request')
    name = request.get('name')
    if not isinstance(name, str) or not name.isascii() or len(name) > 240:
        raise ValueError('Expected a fully qualified ROS topic name')
    try:
        validate_full_topic_name(name)
    except InvalidTopicNameException as exc:
        raise ValueError(str(exc)) from exc
    if type(request.get('seconds')) is not int or not 0 <= request['seconds'] <= 5:
        raise ValueError('Expected 0 to 5 sampling seconds')


def endpoint(info):
    return {
        'node': info.node_namespace.rstrip('/') + '/' + info.node_name,
        'type': info.topic_type,
        'hash': str(info.topic_type_hash) if info.topic_type_hash.version > 0 else None,
        'reliability': info.qos_profile.reliability.name,
        'durability': info.qos_profile.durability.name,
    }


def analyze(pubs, subs):
    writers = list(map(endpoint, pubs))
    readers = list(map(endpoint, subs))
    issues = []
    if not pubs:
        issues.append('NO_PUBLISHER')
    if not subs:
        issues.append('NO_SUBSCRIBER')
    types = {row['type'] for row in writers + readers}
    if len(types) > 1:
        issues.append('TYPE_MISMATCH')
    for name in types:
        hashes = {row['hash'] for row in writers + readers
                  if row['type'] == name and row['hash']}
        if len(hashes) > 1:
            issues.append('HASH_MISMATCH')
            break
    incompatible = []
    for i, pub in enumerate(pubs):
        for j, sub in enumerate(subs):
            if pub.topic_type != sub.topic_type:
                continue
            status, reason = qos_check_compatible(pub.qos_profile, sub.qos_profile)
            if status != QoSCompatibility.OK:
                code = 'QOS_MISMATCH' if status == QoSCompatibility.ERROR else 'QOS_UNCERTAIN'
                if code not in issues:
                    issues.append(code)
                if len(incompatible) < 10:
                    incompatible.append(dict(publisher=i, subscriber=j, code=code, reason=reason))
    return dict(publishers=writers, subscribers=readers, issues=issues, pairs=incompatible)


class Samples:
    def __init__(self):
        self.count = self.stamps = self.age = 0
        self.first = self.last = None

    def receive(self, msg):
        now = time.monotonic()
        if not self.count:
            self.first = now
        self.last = now
        self.count += 1
        stamp = getattr(getattr(msg, 'header', None), 'stamp', None)
        if hasattr(stamp, 'sec') and hasattr(stamp, 'nanosec'):
            ns = stamp.sec * 10**9 + stamp.nanosec
            if ns > 0:
                self.age += time.time_ns() - ns
                self.stamps += 1

    def stats(self):
        hz = None
        if self.count > 1 and self.last > self.first:
            hz = round((self.count - 1) / (self.last - self.first), 2)
        age = round(self.age / self.stamps / 1e6, 2) if self.stamps else None
        return dict(messages=self.count, hz=hz, mean_header_age_ms=age)


def gid_set(infos):
    return {bytes(info.endpoint_gid) for info in infos}


def inspect_topic(request, channel=None):
    validate(request)
    topic, seconds = request['name'], request['seconds']
    with ExitStack() as stack:
        context = Context()
        rclpy.init(args=[], context=context)
        stack.callback(context.try_shutdown)
        node = rclpy.create_node('netdoctor_topic_' + secrets.token_hex(6), context=context,
                                 enable_rosout=False, start_parameter_services=False)
        stack.callback(node.destroy_node)
        executor = SingleThreadedExecutor(context=context)
        stack.callback(executor.shutdown)
        executor.add_node(node)
        time.sleep(1.5)
        pubs = node.get_publishers_info_by_topic(topic)
        subs = node.get_subscriptions_info_by_topic(topic)
        report = analyze(pubs, subs)
        report.update(domain=os.getenv('ROS_DOMAIN_ID') or '0', sample=None)
        initial = gid_set(pubs)
        report['publisher_set'] = hashlib.sha256(b''.join(sorted(initial))).hexdigest()[:16]
        if channel:
            channel.exchange(b'graph_ready', {})
        if not seconds or not pubs or 'HASH_MISMATCH' in report['issues']:
            return report
        types = {pub.topic_type for pub in pubs}
        if len(types) != 1:
            return report
        typename = types.pop()
        samples = Samples()
        try:
            if not re.fullmatch(r'[a-z][a-z0-9_]*/msg/[A-Z][A-Za-z0-9]*', typename):
                raise ValueError('Unsupported message type')
            cls = get_message(typename)
            node.create_subscription(cls, topic, samples.receive, qos_profile_sensor_data)
        except (ImportError, AttributeError, RuntimeError, ValueError):
            report['issues'].append('SUBSCRIPTION_UNAVAILABLE')
            return report
        end = time.monotonic() + seconds
        previous = initial
        changes = {'joined': 0, 'left': 0}
        while time.monotonic() < end:
            tick = min(end, time.monotonic() + 0.2)
            while time.monotonic() < tick:
                executor.spin_once(timeout_sec=max(0, tick - time.monotonic()))
            current = gid_set(node.get_publishers_info_by_topic(topic))
            changes['joined'] += len(current - previous)
            changes['left'] += len(previous - current)
            previous = current
        report['sample'] = dict(**samples.stats(), **changes)
        if not samples.count:
            report['issues'].append('NO_MESSAGES')
        if any(changes.values()):
            report['issues'].append('PUBLISHERS_CHANGED')
        return report


def summary(report):
    return dict(domain=report['domain'], publishers=len(report['publishers']),
                subscribers=len(report['subscribers']), publisher_set=report['publisher_set'],
                issues=report['issues'], sample=report['sample'])


def valid_summary(data):
    if not (isinstance(data['domain'], str) and data['domain'].isascii()
            and data['domain'].isdigit() and isinstance(data['publisher_set'], str)
            and isinstance(data['issues'], list)
            and all(isinstance(code, str) and re.fullmatch('[A-Z_]+', code)
                    for code in data['issues'])
            and all(type(data[k]) is int and data[k] >= 0 for k in ('publishers', 'subscribers'))):
        return False
    sample = data['sample']
    return sample is None or (
        isinstance(sample, dict)
        and set(sample) == {'messages', 'joined', 'left', 'hz', 'mean_header_age_ms'}
        and all(type(sample[k]) is int and sample[k] >= 0 for k in ('messages', 'joined', 'left'))
        and all(sample[k] is None or (type(sample[k]) in (int, float)
                                     and -math.inf < sample[k] < math.inf)
                for k in ('hz', 'mean_header_age_ms')))


def diagnose_topic(request, channel=None):
    local = inspect_topic(request, channel)
    result = dict(topic=request['name'], seconds=request['seconds'], local=local)
    if channel:
        here = summary(local)
        remote = channel.exchange(b'topic_summary', here)
        if remote.keys() != here.keys() or not valid_summary(remote):
            raise ValueError('Unexpected agent topic summary')
        result['peer'] = remote
        result['differences'] = [k for k in ('domain', 'publishers', 'subscribers', 'publisher_set')
                                 if remote[k] != here[k]]
    return result


def topic_status(report):
    failures = {'NO_PUBLISHER', 'TYPE_MISMATCH', 'HASH_MISMATCH', 'QOS_MISMATCH',
                'NO_MESSAGES', 'SUBSCRIPTION_UNAVAILABLE'}
    for side in ('local', 'peer'):
        if side in report and failures.intersection(report[side]['issues']):
            return 1
    return 0


def render_topic(report):
    local = report['local']
    print(f"Topic {report['topic']}  |  domain {local['domain']}")
    for group in ('publishers', 'subscribers'):
        print(f"{group.title()} ({len(local[group])})")
        for i, row in enumerate(local[group]):
            print(f"  [{i}] {row['node']}  {row['type']}  {row['reliability']}  {row['durability']}")
            print('      hash:', row['hash'] or 'unknown')
    for pair in local['pairs']:
        print('  {code} pub[{publisher}] -> sub[{subscriber}] {reason}'.format(**pair))
    print('Findings:', ', '.join(local['issues']) or 'none')
    if local['sample']:
        print('Observed: {messages} messages, Hz={hz}, mean header age (ms)={mean_header_age_ms}, '
              'publishers joined={joined}, left={left}'.format(**local['sample']))
    if 'peer' in report:
        peer = report['peer']
        print('Peer domain {domain} | publishers {publishers} | subscribers {subscribers}'.format(**peer))
        print('Peer findings:', ', '.join(peer['issues']) or 'none')
        if peer['sample']:
            print('Peer observed: {messages} messages, Hz={hz}'.format(**peer['sample']))
        print('Differences:', ', '.join(report['differences']) or 'none')

    hints = {
        'NO_PUBLISHER': 'Check the topic spelling, domain and discovery settings.',
        'NO_SUBSCRIBER': 'No application subscription was visible at the graph snapshot.',
        'NO_MESSAGES': 'Check publication rate and lifecycle state. Try a longer sampling window.',
        'QOS_MISMATCH': 'Compare the requested subscription QoS with the offered publisher QoS.',
        'QOS_UNCERTAIN': 'The middleware could not establish compatibility for every policy.',
        'TYPE_MISMATCH': 'Check for different message types using the same topic name.',
        'HASH_MISMATCH': 'Compare interface package versions and rebuild affected workspaces.',
        'SUBSCRIPTION_UNAVAILABLE': 'Check that this message type is installed and sourced.',
    }
    for code in local['issues']:
        if code in hints:
            print('  ' + hints[code])
