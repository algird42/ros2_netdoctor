"""Bounded live ROS graph, opt-in raw subscriptions and kernel interface counters."""

from collections import Counter, deque
from contextlib import ExitStack
import json
import re
import secrets
import sys
import time

import psutil
import rclpy
from rclpy.context import Context
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.parameter import Parameter
from rclpy.qos import QoSCompatibility, qos_check_compatible, qos_profile_sensor_data
from rosidl_runtime_py.utilities import get_message

from .topic import validate

LIMIT = 16


def counters(interface):
    try:
        stats = psutil.net_io_counters(pernic=True, nowrap=False)
    except (OSError, psutil.Error):
        return {}
    return {k: v for k, v in stats.items() if k == interface or (not interface and k != 'lo')}


def network_rates(previous, current, elapsed):
    common = previous.keys() & current.keys()
    if not common:
        return dict(rx=None, tx=None, drops=None)

    def delta(field):
        return sum(max(0, getattr(current[k], field) - getattr(previous[k], field)) for k in common)

    return dict(rx=delta('bytes_recv') * 8 / elapsed / 1e6,
                tx=delta('bytes_sent') * 8 / elapsed / 1e6,
                drops=delta('dropin') + delta('dropout'))


class Meter:
    def __init__(self, now):
        self.start = now
        self.messages = self.size = 0
        self.last = None
        self.subscription = None

    def receive(self, raw):
        self.messages += 1
        self.size += len(raw)
        self.last = time.monotonic()

    def sample(self, now):
        elapsed = max(0.001, now - self.start)
        age = now - (self.last if self.last is not None else self.start)
        state = 'LIVE' if self.messages else 'IDLE'
        result = dict(hz=round(self.messages / elapsed, 2), mbps=self.size * 8 / elapsed / 1e6,
                      age_s=round(age, 2) if self.last is not None else None, state=state)
        self.start = now
        self.messages = self.size = 0
        return result


class Monitor:
    def __init__(self, node, args, log=None):
        self.log = log
        self.node = node
        self.interface = args.interface
        self.watch = set(args.watch)
        self.meters = {}
        self.failed = {}
        self.topics = {}
        self.nodes = Counter()
        self.history = deque(maxlen=120)
        self.events = deque(maxlen=200)
        self.previous = counters(self.interface)
        if self.interface and self.interface not in self.previous:
            raise ValueError('Interface missing or counters unavailable')
        self.start = self.last = time.monotonic()
        self.domain = node.context.get_domain_id()
        self.rmw = rclpy.get_rmw_implementation_identifier()
        self.event('START', 'Graph observer ready')

    def event(self, kind, text):
        entry = dict(time=time.strftime('%H:%M:%S'), kind=kind, text=text,
                     elapsed_s=round(time.monotonic() - self.start, 3))
        self.events.append(entry)
        if self.log:
            print(json.dumps(entry), file=self.log, flush=True)

    def toggle(self, name):
        if name in self.watch:
            self.watch.remove(name)
            self.remove(name)
            self.event('UNWATCH', name)
        elif len(self.watch) < LIMIT:
            self.watch.add(name)
            self.event('WATCH', name)
        else:
            self.event('LIMIT', 'Maximum 16 watched topics')

    def remove(self, name):
        self.failed.pop(name, None)
        meter = self.meters.pop(name, None)
        if meter:
            self.node.destroy_subscription(meter.subscription)

    def subscribe(self, name, types, now):
        if len(types) != 1 or not re.fullmatch(r'[a-z][a-z0-9_]*/msg/[A-Z][A-Za-z0-9]*', types[0]):
            self.failed[name] = 'TYPE'
        else:
            try:
                meter = Meter(now)
                meter.subscription = self.node.create_subscription(
                    get_message(types[0]), name, meter.receive, qos_profile_sensor_data, raw=True)
                self.meters[name] = meter
                return
            except (ImportError, AttributeError, RuntimeError, ValueError, TypeError):
                self.failed[name] = 'UNAVAILABLE'
        self.event('TYPE', name + ' cannot be sampled; check message packages and types')

    def refresh(self):
        now = time.monotonic()
        names = Counter(ns.rstrip('/') + '/' + name
                        for name, ns in self.node.get_node_names_and_namespaces()
                        if not name.startswith('_') and '/_' not in ns)
        for name in sorted(names.keys() | self.nodes.keys()):
            if names[name] != self.nodes[name]:
                self.event('NODE+' if names[name] > self.nodes[name] else 'NODE-', name)
        self.nodes = names
        found = {name for name, _ in self.node.get_topic_names_and_types() if '/_' not in name}
        # Keep the monitor's own subscriptions out of application counts.
        active = set()
        for name in sorted(found):
            pubs = [info for info in self.node.get_publishers_info_by_topic(name)
                    if info.node_name != self.node.get_name()]
            subs = [info for info in self.node.get_subscriptions_info_by_topic(name)
                    if info.node_name != self.node.get_name()]
            old = self.topics.get(name)
            if not pubs and not subs:
                continue
            active.add(name)
            types = sorted({i.topic_type for i in pubs + subs})
            if old and old['types'] != types:
                self.remove(name)
                self.event('TYPE', name + ' changed')
            if not old:
                self.event('TOPIC+', name)
            for key, count in [('pubs', len(pubs)), ('subs', len(subs))]:
                if old and old[key] != count:
                    self.event(key.upper(), f"{name} {old[key]} -> {count}")
            if name in self.watch and name not in self.meters and name not in self.failed:
                self.subscribe(name, types, now)
            # Bound work on large fan-out topics. None means no verdict.
            mismatch = None
            if pubs and subs and len(pubs) * len(subs) <= 64 and len(types) == 1:
                mismatch = any(qos_check_compatible(p.qos_profile, s.qos_profile)[0]
                               == QoSCompatibility.ERROR for p in pubs for s in subs)
            if mismatch and not (old and old['qos_mismatch']):
                self.event('QOS', name + ' incompatible endpoints')
            elif old and old['qos_mismatch'] and mismatch is False:
                self.event('QOS OK', name)
            row = dict(name=name, pubs=len(pubs), subs=len(subs), types=types, qos_mismatch=mismatch,
                       watched=name in self.watch, hz=None, mbps=None, age_s=None,
                       state=self.failed.get(name, 'GRAPH'))
            if name in self.meters:
                meter = self.meters[name]
                if now > meter.start:
                    row.update(meter.sample(now))
                else:
                    row['state'] = 'WAIT'
            if not pubs:
                row['state'] = 'NO PUB'
            if old and old['state'] != row['state'] and row['state'] in ('IDLE', 'LIVE', 'NO PUB'):
                self.event(row['state'], name)
            self.topics[name] = row
        for name in sorted(set(self.topics) - active):
            self.event('TOPIC-', name)
            self.remove(name)
            del self.topics[name]
        self.sample_network(now)

    def sample_network(self, now):
        current = counters(self.interface)
        for name in sorted(current.keys() ^ self.previous.keys()):
            self.event('LINK+' if name in current else 'LINK-', name)
        rates = network_rates(self.previous, current, max(now - self.last, 0.001))
        if rates['drops']:
            self.event('DROPS', f"{rates['drops']} interface drops in interval")
        if not self.history:
            rates = dict(rx=None, tx=None, drops=None)
        self.previous = current
        self.last = now
        rates['elapsed_s'] = round(now - self.start, 2)
        measured = [row['hz'] for row in self.topics.values() if row['hz'] is not None]
        rates['hz'] = sum(measured) if measured else None
        self.history.append(rates)

    def snapshot(self):
        return dict(domain=self.domain, rmw=self.rmw, interface=self.interface or 'non-loopback',
                    nodes=dict(self.nodes), topics=list(self.topics.values()),
                    watching=sorted(self.watch), history=list(self.history), events=list(self.events))


def run_monitor(args):
    try:
        if args.duration is not None and not 1 <= args.duration <= 86400:
            raise ValueError('Duration must be 1–86400 seconds')
        if len(set(args.watch)) > LIMIT:
            raise ValueError('At most 16 watched topics')
        for name in args.watch:
            validate(dict(name=name, seconds=0))
        if not args.json and not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise ValueError('Use a terminal for interactive mode or pass --json')
        with ExitStack() as stack:
            context = Context()
            rclpy.init(args=[], context=context)
            stack.callback(context.try_shutdown)
            node = rclpy.create_node('_netdoctor_monitor_' + secrets.token_hex(6), context=context,
                                     enable_rosout=False, start_parameter_services=False,
                                     parameter_overrides=[Parameter('start_type_description_service', value=False)])
            stack.callback(node.destroy_node)
            executor = SingleThreadedExecutor(context=context)
            stack.callback(executor.shutdown)
            executor.add_node(node)
            log = stack.enter_context(open(args.event_log, 'x', encoding='utf-8')) if args.event_log else None
            monitor = Monitor(node, args, log)
            if args.json:
                end = monitor.start + (args.duration or 5)
                while context.ok():
                    monitor.refresh()
                    if monitor.last >= end:
                        break
                    spin(executor, min(end, monitor.last + 1))
                print(json.dumps(monitor.snapshot(), indent=2))
            else:
                from .monitor_ui import interactive
                interactive(monitor, executor, args.duration)
        return 0
    except (KeyboardInterrupt, ExternalShutdownException):
        return 130
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({'error': str(exc)}) if args.json else f'[ERROR] {exc}')
        return 2


def spin(executor, deadline):
    while (remaining := deadline - time.monotonic()) > 0:
        executor.spin_once(timeout_sec=min(remaining, 0.05))
