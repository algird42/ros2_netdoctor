"""Bounded ROS payload trials with independently counted reception and acknowledgments."""

from array import array
from contextlib import ExitStack
import math
import re
import select
from statistics import pstdev
import struct
import time

import rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSProfile, ReliabilityPolicy
from std_msgs.msg import UInt8MultiArray, UInt64

from .session import mac

POLICIES = ('reliable', 'best_effort')
DIRECTIONS = ('forward', 'reverse')
DRAIN = 0.5


def parse_size(text):
    match = re.fullmatch(r'([0-9]{1,8})([KM]?)', text.strip().upper())
    if not match:
        raise ValueError('Use comma-separated bytes or K/M sizes, e.g. 64,16K,1M')
    return int(match[1]) * {'': 1, 'K': 1024, 'M': 1048576}[match[2]]


def plan(args):
    request = dict(sizes=[parse_size(x) for x in args.sizes.split(',')], count=args.count,
                   rate=args.rate, qos=args.qos, direction=args.direction)
    validate(request)
    return request


def validate(request):
    if not isinstance(request, dict) or set(request) != {'sizes', 'count', 'rate', 'qos', 'direction'}:
        raise ValueError('Invalid sweep request')
    sizes, count, rate = request['sizes'], request['count'], request['rate']
    if not isinstance(sizes, list) or not 1 <= len(sizes) <= 12 or any(
            type(n) is not int or not 8 <= n <= 4 * 1024**2 for n in sizes):
        raise ValueError('Select 1–12 payloads from 8 bytes to 4 MiB')
    if type(count) is not int or not 2 <= count <= 500 or type(rate) is not int or not 1 <= rate <= 100:
        raise ValueError('Expected count 2–500 and rate 1–100 Hz')
    if request['qos'] not in (*POLICIES, 'both') or request['direction'] not in (*DIRECTIONS, 'both'):
        raise ValueError('Invalid QoS or direction')
    copies = (2 if request['qos'] == 'both' else 1) * (2 if request['direction'] == 'both' else 1)
    if max(sizes) * rate * 8 > 100_000_000:
        raise ValueError('Payload rate exceeds 100 Mbit/s. Reduce --rate.')
    if sum(sizes) * (count + 1) * copies > 256 * 1024**2:
        raise ValueError('Sweep exceeds 256 MiB. Reduce --count or --sizes.')
    if len(sizes) * copies * ((count + 1) / rate + DRAIN) > 120:
        raise ValueError('Planned trials exceed 120 seconds. Reduce --count or --sizes.')


def metrics(size, count, received, seconds, rtts):
    """RTT samples are milliseconds. Percentiles use nearest rank."""
    values = sorted(rtts)
    if (type(received) is not int or not 0 <= len(values) <= received <= count
            or not math.isfinite(seconds) or seconds <= 0):
        raise ValueError('Inconsistent sweep counters')

    def percentile(p):
        return round(values[math.ceil(p * len(values) / 100) - 1], 3) if values else None

    return dict(status='PASS' if len(values) == count else 'LOSS' if received < count else 'ACK_LOSS',
                sent=count, received=received, lost=count - received, acks=len(values),
                loss_pct=round(100 * (count - received) / count, 3),
                delivery_pct=round(100 * received / count, 3),
                actual_hz=round(count / seconds, 3),
                goodput_mbps=round(size * received * 8 / seconds / 1e6, 6),
                rtt_p50_ms=percentile(50), rtt_p95_ms=percentile(95), rtt_p99_ms=percentile(99),
                jitter_ms=round(pstdev(values), 3) if len(values) > 1 else None)


def validate_metrics(row, count, received):
    acks = row.get('acks')
    if type(acks) is not int or not 0 <= acks <= received:
        raise ValueError('Invalid sweep acknowledgments')
    # Rebuild invariant fields from the plan and our own receiver count.
    expected = metrics(8, count, received, 1, [0] * acks)
    if row.keys() != expected.keys():
        raise ValueError('Invalid sweep metrics')
    measured = {'actual_hz', 'goodput_mbps', 'rtt_p50_ms', 'rtt_p95_ms', 'rtt_p99_ms', 'jitter_ms'}
    for key, value in row.items():
        if key not in measured or expected[key] is None:
            if type(value) is not type(expected[key]) or value != expected[key]:
                raise ValueError('Inconsistent sweep metrics')
        elif type(value) not in (float, int) or not 0 <= value < math.inf:
            raise ValueError('Invalid sweep measurement')


class Link:
    def __init__(self, node, prefix, qos, sender):
        self.sender = sender
        self.row = None
        profile = QoSProfile(depth=10, reliability=ReliabilityPolicy[qos.upper()])
        data = (UInt8MultiArray, prefix + '/data')
        ack = (UInt64, prefix + '/ack')
        self.pub = node.create_publisher(*(data if sender else ack), profile)
        self.sub = node.create_subscription(*(ack if sender else data), self.receive, profile)

    def ready(self):
        return self.pub.get_subscription_count() > 0 and self.sub.get_publisher_count() > 0

    def reset(self, row, size, count):
        self.row, self.size, self.count = row, size, count
        self.seen = set()
        self.starts = {}
        self.rtts = {}

    def receive(self, msg):
        if self.row is None:
            return
        if self.sender:
            tag = msg.data
        else:
            if len(msg.data) != self.size:
                return
            tag, = struct.unpack_from('!Q', msg.data)
        row, seq = divmod(tag, 1 << 32)
        if row != self.row or seq > self.count:
            return
        if self.sender:
            if seq in self.starts and seq not in self.rtts:
                self.rtts[seq] = (time.monotonic_ns() - self.starts[seq]) / 1e6
        elif seq not in self.seen:
            self.seen.add(seq)
            self.pub.publish(UInt64(data=tag))


def spin_until(executor, end):
    while (remaining := end - time.monotonic()) > 0:
        executor.spin_once(timeout_sec=min(remaining, 0.05))


def trial(channel, executor, link, index, size, count, rate):
    link.reset(index, size, count)
    if link.sender:
        msg = UInt8MultiArray(data=array('B', [0]) * size)
    phase = f'sweep/{index}/'.encode()
    channel.exchange(phase + b'start', {})
    if link.sender:
        # Sequence zero warms up serialization, allocation and the ROS transport.
        for seq in range(count + 1):
            if time.monotonic() >= channel.deadline:
                raise TimeoutError('Sweep deadline exceeded')
            struct.pack_into('!Q', msg.data, 0, (index << 32) | seq)
            start = time.monotonic()
            if seq == 1:
                first = start
            if seq:
                link.starts[seq] = time.monotonic_ns()
            link.pub.publish(msg)
            spin_until(executor, start + 1 / rate)
        seconds = time.monotonic() - first
    else:
        # The authenticated TCP end frame marks the end of the publishing window.
        while not select.select([channel.sock], [], [], 0)[0]:
            if time.monotonic() >= channel.deadline:
                raise TimeoutError('Sweep deadline exceeded')
            executor.spin_once(timeout_sec=0.01)
    channel.exchange(phase + b'end', {})
    spin_until(executor, time.monotonic() + DRAIN)
    if link.sender:
        remote = channel.exchange(phase + b'counts', {})
        result = metrics(size, count, remote['received'], seconds, link.rtts.values())
        channel.exchange(phase + b'metrics', result)
    else:
        received = len(link.seen - {0})
        channel.exchange(phase + b'counts', {'received': received})
        result = channel.exchange(phase + b'metrics', {})
        validate_metrics(result, count, received)
    link.row = None
    return result


def run(channel, request, local, remote):
    validate(request)
    channel.deadline = time.monotonic() + 155
    policies = POLICIES if request['qos'] == 'both' else (request['qos'],)
    directions = DIRECTIONS if request['direction'] == 'both' else (request['direction'],)
    agent = channel.out == b'agent'
    rows = []
    with ExitStack() as stack:
        context = Context()
        rclpy.init(args=[], context=context)
        stack.callback(context.try_shutdown)
        name = 'netdoctor_sweep_' + mac(channel.key, b'sweep').hex()[:16]
        node = rclpy.create_node(name + '_' + channel.out.decode(), context=context,
                                 enable_rosout=False, start_parameter_services=False)
        stack.callback(node.destroy_node)
        executor = SingleThreadedExecutor(context=context)
        stack.callback(executor.shutdown)
        executor.add_node(node)
        links = {(d, q): Link(node, f'/{name}/{d}/{q}', q, (d == 'reverse') == agent)
                 for d in directions for q in policies}
        end = time.monotonic() + 5
        while not all(link.ready() for link in links.values()) and time.monotonic() < end:
            executor.spin_once(timeout_sec=0.05)
        ready = [link.ready() for link in links.values()]
        other = channel.exchange(b'sweep/matched', {'ready': ready})['ready']
        if not isinstance(other, list) or any(type(flag) is not bool for flag in other):
            raise ValueError('Invalid sweep readiness')
        matched = {key: a and b for key, a, b in zip(links, ready, other, strict=True)}
        for i, size in enumerate(request['sizes']):
            for d in directions:
                for q in (policies if i % 2 == 0 else policies[::-1]):
                    result = dict(status='NO_MATCH', sent=0)
                    if matched[d, q]:
                        result = trial(channel, executor, links[d, q], len(rows) + 1, size,
                                       request['count'], request['rate'])
                    rows.append(dict(direction=d, qos=q, bytes=size, **result))
    client, server = (remote, local) if agent else (local, remote)
    return dict(sweep=request, client=client, agent=server, rows=rows)


def render(report):
    print('Direction QoS            Bytes  Rx/Tx    ACKs   Loss%    Mbit/s    P50    P95    P99 Jitter  Status')
    for row in report['rows']:
        def fmt(key, width, digits=2):
            n = row.get(key)
            return f'{n:{width}.{digits}f}' if n is not None else '-'.rjust(width)

        ratio = f"{row['received']}/{row['sent']}" if row['sent'] else '-'
        print(f"{row['direction']:9} {row['qos']:12} {row['bytes']:7}  {ratio:8} "
              f"{fmt('acks', 4, 0)} {fmt('loss_pct', 7)} {fmt('goodput_mbps', 9, 4)} "
              + ' '.join(fmt(k, 6) for k in ('rtt_p50_ms', 'rtt_p95_ms', 'rtt_p99_ms', 'jitter_ms'))
              + '  ' + row['status'])
    print('Milliseconds: RTT to a short ACK, jitter = RTT population standard deviation.')
    if any(r['status'] == 'NO_MATCH' for r in report['rows']):
        print('Check discovery and ROS_DOMAIN_ID on both hosts.')
