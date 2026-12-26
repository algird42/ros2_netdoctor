"""Compare existing ros2cli daemon observations with a fresh participant."""

from collections import Counter
from contextlib import ExitStack
from http.client import HTTPException
import json
import os
from pathlib import Path
import secrets
import time
from xml.parsers.expat import ExpatError
from xmlrpc.client import Error, ServerProxy, Transport

import rclpy
from rclpy.context import Context
from rclpy.parameter import Parameter
from ros2cli.daemon import get_port, get_xmlrpc_server_url
from ros2cli.helpers import get_ros_domain_id


class LocalTransport(Transport):
    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = 1.0
        return connection


def daemon_tag(argv):
    """Read only the launch tags that Jazzy attaches to its background process."""
    if len(argv) < 3 or argv[1:3] != ['-c', 'from ros2cli.daemon.daemonize import main; main()']:
        return None
    flags = dict(zip(argv[3::2], argv[4::2]))
    if flags.get('--name') != 'ros2-daemon':
        return None
    try:
        return int(flags['--ros-domain-id']), flags['--rmw-implementation']
    except (KeyError, ValueError):
        return None


def daemon_processes():
    found = []
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            if path.stat().st_uid != os.getuid():
                continue
            if not path.with_name('comm').read_bytes().startswith(b'python'):
                continue
            with path.open('rb') as stream:
                data = stream.read(512)
        except OSError:
            continue
        if b'ros2cli.daemon.daemonize' in data:
            tag = daemon_tag(data.decode(errors='replace').split('\0'))
            if tag:
                found.append(tag)
    return found


def visible_node(node):
    return any(not name.startswith('_') and '/_' not in ns
               for name, ns in node.get_node_names_and_namespaces())


def graph(node, observer, hidden):
    def visible(name):
        return hidden or not any(part.startswith('_') for part in name.split('/'))

    def typed(entries):
        return Counter(f'{name} [{kind}]' for name, types in entries if visible(name)
                       for kind in set(types))

    names = [ns.rstrip('/') + '/' + name for name, ns in node.get_node_names_and_namespaces()]
    return {
        'nodes': Counter(n for n in names if n != observer and visible(n)),
        'topics': typed(node.get_topic_names_and_types()),
        'services': typed(node.get_service_names_and_types()),
    }


def counts(snapshot):
    return {kind: sum(items.values()) for kind, items in snapshot.items()}


def compare(first, last):
    """Keep multiplicity, direction and stability of each difference."""
    result = {}
    for side, other in [('direct', 'daemon'), ('daemon', 'direct')]:
        for kind in last[side]:
            before = first[side][kind] - first[other][kind]
            after = last[side][kind] - last[other][kind]
            persistent = before & after
            changed = (before - persistent) + (after - persistent)
            for label, values in [('persistent', persistent), ('transient', changed)]:
                if values:
                    result.setdefault(label, {}).setdefault(side + '_only', {})[kind] = sorted(
                        values.elements())
    return result


def observe(args):
    domain = get_ros_domain_id()
    if domain < 0 or get_port() > 65535:
        raise ValueError('Invalid ROS_DOMAIN_ID for the local daemon port')
    tags = daemon_processes()
    candidates = [rmw for d, rmw in tags if d == domain]
    report = dict(domain=domain, port=get_port(), rmw=rclpy.get_rmw_implementation_identifier(),
                  daemon_rmw=None, other_daemon_domains=sorted({d for d, _ in tags if d != domain}),
                  status='unavailable', duration=args.duration, include_hidden=args.include_hidden,
                  direct=None, daemon=None, differences=None, findings=[])
    findings = report['findings']
    with ExitStack() as stack:
        proxy = stack.enter_context(ServerProxy(get_xmlrpc_server_url(),
                                                transport=LocalTransport(), allow_none=True))
        try:
            methods = proxy.system.listMethods()
            required = {'get_node_names_and_namespaces', 'get_topic_names_and_types',
                        'get_service_names_and_types'}
            if required.issubset(methods):
                report['status'] = 'running'
                if len(candidates) == 1:
                    report['daemon_rmw'] = candidates[0]
                    if candidates[0] != report['rmw']:
                        findings.append('RMW_MISMATCH')
            else:
                findings.append('DAEMON_API_UNAVAILABLE')
        except ConnectionRefusedError:
            report['status'] = 'not_running'
            findings.append('NO_DAEMON')
        except (OSError, HTTPException, Error, ExpatError, ValueError, TypeError):
            findings.append('DAEMON_UNREACHABLE')

        ctx = Context()
        rclpy.init(args=[], context=ctx)
        stack.callback(ctx.try_shutdown)
        start = time.monotonic()
        direct = rclpy.create_node('_netdoctor_' + secrets.token_hex(5), context=ctx,
                                   enable_rosout=False, start_parameter_services=False,
                                   parameter_overrides=[Parameter('start_type_description_service', value=False)],
                                   automatically_declare_parameters_from_overrides=True)
        stack.callback(direct.destroy_node)
        observer = direct.get_fully_qualified_name()
        first_seen = None
        snapshots = []
        for fraction in (0.5, 1.0):
            deadline = start + fraction * args.duration
            while time.monotonic() < deadline:
                if first_seen is None and visible_node(direct):
                    first_seen = round((time.monotonic() - start) * 1000, 1)
                time.sleep(max(0, min(0.05, deadline - time.monotonic())))
            current = graph(direct, observer, args.include_hidden)
            if first_seen is None and visible_node(direct):
                first_seen = round((time.monotonic() - start) * 1000, 1)
            report['direct'] = counts(current)
            if report['status'] == 'running':
                try:
                    cached = graph(proxy, observer, args.include_hidden)
                except (OSError, HTTPException, Error, ExpatError, ValueError, TypeError, AttributeError):
                    report.update(status='unavailable', daemon=None)
                    findings.append('DAEMON_READ_FAILED')
                    continue
                report['daemon'] = counts(cached)
                snapshots.append(dict(direct=current, daemon=cached))
        report['first_visible_node_ms'] = first_seen
        if len(snapshots) == 2:
            differences = compare(*snapshots)
            report['differences'] = differences
            if 'persistent' in differences:
                findings.append('GRAPH_MISMATCH')
            if 'transient' in differences:
                findings.append('GRAPH_CHANGED')
    return report


HINTS = {
    'NO_DAEMON': 'No listener in this domain. Direct ROS discovery can still work.',
    'RMW_MISMATCH': 'Compare the daemon launch RMW with the current shell.',
    'GRAPH_MISMATCH': 'Both samples differ. Check discovery settings and repeat with --duration 10.',
    'GRAPH_CHANGED': 'A difference occurred in only one sample. Allow time for discovery.',
    'DAEMON_READ_FAILED': 'The daemon stopped responding during graph inspection.',
    'DAEMON_API_UNAVAILABLE': 'The local endpoint lacks required ROS graph methods.',
    'DAEMON_UNREACHABLE': 'Could not query the local daemon endpoint.',
}


def render(report):
    print(f"ROS 2 daemon: {report['status']}  |  domain {report['domain']}  |  port {report['port']}")
    print(f"RMW: direct {report['rmw']}  |  daemon {report['daemon_rmw'] or 'unknown'}")
    if report['other_daemon_domains']:
        print('Other daemon domains:', report['other_daemon_domains'])
    ms = report['first_visible_node_ms']
    print('First non-hidden node:', 'not observed' if ms is None else f'{ms} ms')
    print(f"{'Graph':16}{'Direct':>10}{'Daemon':>10}")
    for kind, count in report['direct'].items():
        other = report['daemon'][kind] if report['daemon'] is not None else '-'
        print(f'{kind:16}{count:>10}{other:>10}')
    for label, sides in (report['differences'] or {}).items():
        for side, groups in sides.items():
            for kind, names in groups.items():
                print(f"  {label} {side} {kind}: {', '.join(names)}")
    for code in report['findings']:
        print(f'[{code}] {HINTS[code]}')
    if report['differences'] == {}:
        print('Graph snapshots agree.')


def run_daemon(args):
    try:
        report = observe(args)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({'error': str(exc)}) if args.json else f'[ERROR] {exc}')
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        render(report)
    if report['status'] == 'unavailable':
        return 2
    return int(bool({'GRAPH_MISMATCH', 'RMW_MISMATCH'} & set(report['findings'])))
