"""Peer configuration, directional observations and CLI presentation."""

import json
import os

import rclpy

from .probes import CHECKS, probe
from .session import connect


def settings():
    return {
        'domain': os.getenv('ROS_DOMAIN_ID') or '0',
        'rmw': rclpy.get_rmw_implementation_identifier(),
        'distro': os.getenv('ROS_DISTRO', 'unknown'),
        'range': os.getenv('ROS_AUTOMATIC_DISCOVERY_RANGE') or 'unset',
        'localhost_only': os.getenv('ROS_LOCALHOST_ONLY') or 'unset',
        'static_peers': bool(os.getenv('ROS_STATIC_PEERS')),
        'discovery_server': bool(os.getenv('ROS_DISCOVERY_SERVER')),
    }


def direction(sender, receiver):
    result = {}
    for kind in CHECKS:
        sent = sender['sent'][kind]
        seen = receiver['received'][kind]
        if sent is not True or seen is None:
            result[kind] = 'UNKNOWN'
        elif seen is True:
            result[kind] = 'PASS'
        else:
            result[kind] = 'FAIL'
    return result


def session(channel, port, request=None, device=None, sweep=None):
    local = settings()
    outbound = dict(local, topic=request) if request else local
    if sweep is not None:
        outbound = dict(local, sweep=sweep)
    remote = channel.exchange(b'settings', outbound)
    if channel.out == b'agent':
        request = remote.pop('topic', None)
        sweep = remote.pop('sweep', None)
    if remote.keys() != local.keys() or any(
            type(remote[k]) is not type(v) for k, v in local.items()):
        raise ValueError('Incompatible peer settings')
    if sweep is not None:
        from .sweep import run
        if request is not None:
            raise ValueError('Conflicting requests')
        return run(channel, sweep, local, remote)
    if request is not None:
        from .topic import diagnose_topic
        if not isinstance(request, dict):
            raise ValueError('Invalid topic request')
        return diagnose_topic(request, channel)
    here = probe(channel, port, device)
    there = channel.exchange(b'results', here)
    for group in ('sent', 'received'):
        values = there.get(group)
        if not isinstance(values, dict) or set(values) != set(CHECKS) or any(
                type(v) is not bool and not (group == 'received' and v is None)
                for v in values.values()):
            raise ValueError('Invalid peer probe results')
    if channel.out == b'agent':
        here, there = there, here
        local, remote = remote, local
    forward = direction(here, there)
    reverse = direction(there, here)
    return {
        'control': 'PASS', 'client': local, 'agent': remote,
        'differences': [k for k in local if local[k] != remote[k]],
        'client_to_agent': forward, 'agent_to_client': reverse,
        'ros_delivery': all(d['ros_message'] == 'PASS' for d in (forward, reverse)),
    }


def render_peer(report):
    print('Authenticated TCP control: PASS')
    print(f"{'Setting':22} {'Client':30} Agent")
    for key, value in report['client'].items():
        print(f"{key:22} {ascii(value):30} {ascii(report['agent'][key])}")
    for key in report['differences']:
        print(f'[INFO] Different {key} settings')
    if 'domain' in report['differences']:
        print('[WARN] Check ROS_DOMAIN_ID for direct DDS communication.')
    print(f"\n{'Probe':22} {'Client -> agent':30} Agent -> client")
    for kind in CHECKS:
        print(f"{kind:22} {report['client_to_agent'][kind]:30} {report['agent_to_client'][kind]}")
    if not report['ros_delivery']:
        print('Bidirectional ROS delivery was not confirmed within four seconds.')


def execute(args):
    request = None
    sweep = None
    if args.action == 'sweep':
        from .sweep import plan
        sweep = plan(args)
    if args.action == 'topic':
        from .topic import diagnose_topic, validate
        request = dict(name=args.name, seconds=0 if args.graph_only else args.duration)
        validate(request)
        if not args.host:
            return diagnose_topic(request)
    key = os.environ.get('NETDOCTOR_KEY', '').encode()
    if len(key) < 32:
        raise ValueError('Set NETDOCTOR_KEY on both hosts to the same random key (at least 32 bytes).')
    device = getattr(args, 'interface', None)
    return connect(args, key, lambda channel, port: session(channel, port, request, device, sweep))


def run_peer(args):
    try:
        result = execute(args)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, RecursionError) as exc:
        error = str(exc) if isinstance(exc, (OSError, ValueError)) else 'Invalid peer data or ROS error'
        print(json.dumps({'error': error}) if args.json else f'[ERROR] {error}')
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    if 'sweep' in result:
        from .sweep import render
        if not args.json:
            render(result)
        return int(any(row['status'] != 'PASS' for row in result['rows']))
    if 'topic' in result:
        from .topic import render_topic, topic_status
        if not args.json:
            render_topic(result)
        return topic_status(result)
    if not args.json:
        render_peer(result)
    return 0 if result['ros_delivery'] else 1
