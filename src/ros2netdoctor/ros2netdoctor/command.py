"""Read-only ROS 2 network diagnostics."""

import ipaddress
import json
import os
import platform

import rclpy
from ros2cli.command import CommandExtension

from .dds import profiles
from .rules import diagnose


def snapshot(env, show=False, peer=None):
    from .network import collect
    data = collect(show, peer)
    rows = data['interfaces']
    rmw = rclpy.get_rmw_implementation_identifier()
    hints = {}
    data.update({
        'ros_distro': env.get('ROS_DISTRO', 'unknown'),
        'python': platform.python_version(),
        'rmw': rmw,
        'domain_id': env.get('ROS_DOMAIN_ID') or '0',
        'discovery_range': env.get('ROS_AUTOMATIC_DISCOVERY_RANGE') or 'unset',
        'localhost_only': env.get('ROS_LOCALHOST_ONLY') or 'unset',
        'static_peers_configured': bool(env.get('ROS_STATIC_PEERS')),
        'discovery_server_configured': bool(env.get('ROS_DISCOVERY_SERVER')),
        'profiles': profiles(env, rmw, hints),
        'profile_hints': hints,
        'interfaces_up': None if rows is None else [r['name'] for r in rows if r['up']],
    })
    data['findings'] = diagnose(data)
    return data


def display(value):
    if value is None:
        return 'unavailable'
    if isinstance(value, list):
        return ', '.join(value) or 'none'
    return str(value)


def render(data):
    print('ROS 2 / DDS')
    for key in ('ros_distro', 'python', 'rmw', 'domain_id', 'discovery_range',
                'localhost_only', 'static_peers_configured', 'discovery_server_configured'):
        print(f'  {key:28} {data[key]}')
    for key, value in data['profiles'].items():
        print(f'  {key}: {value}')
        if key in data['profile_hints']:
            print('    XML elements: ' + ', '.join(data['profile_hints'][key]))
    mode = 'addresses' if data['addresses_visible'] else 'address counts'
    print(f'\nInterfaces ({mode})')
    for row in data['interfaces'] or []:
        state = 'UP' if row['up'] else 'DOWN'
        kind = ' loopback' if row['loopback'] else ' possible tunnel' if row['tunnel'] else ''
        print(f"  {row['name']:16} {state:4} MTU {row['mtu']:5} "
              f"multicast={display(row['multicast'])} IPv4={display(row['ipv4'])} "
              f"IPv6={display(row['ipv6'])}{kind}")
    print('\nIPv4 routes (multicast lookup for 239.255.0.1)')
    for key, entries in data['routes'].items():
        if not entries:
            print(f"  {key}: {'none' if entries == [] else 'unavailable'}")
        for entry in entries or []:
            print(f'  {key}: ' + ' '.join(f'{k}={v}' for k, v in entry.items()))
    print('\nSocket buffers (bytes)')
    for key, value in data['buffers_bytes'].items():
        print(f'  {key:16} {display(value)}')
    print('\nLocal findings')
    for finding in data['findings']:
        print("  [{level}] {code}  {message}".format(**finding))
    if not data['findings']:
        print('  No local issues detected.')
    print('Peer connectivity and actual DDS traffic were not tested.')


class NetworkDoctor(CommandExtension):
    """Diagnose local settings or test a ROS 2 peer."""

    def add_arguments(self, parser, cli_name):
        actions = parser.add_subparsers(dest='action', required=True)
        local = actions.add_parser('local', help='Inspect local network and DDS')
        local.add_argument('--show-addresses', action='store_true',
                           help='Include IP addresses and gateways in the report')
        local.add_argument('--peer', type=ipaddress.IPv4Address,
                           help='Look up the kernel route to an IPv4 address offline')
        monitor = actions.add_parser('monitor', help='Follow ROS graph events and live network rates')
        monitor.add_argument('--watch', action='append', default=[], metavar='/TOPIC',
                             help='Subscribe for live rate measurements (repeatable, up to 16)')
        monitor.add_argument('--interface', metavar='NAME', help='Network counters for one interface')
        monitor.add_argument('--event-log', metavar='PATH', help='Create a new JSON Lines event log')
        monitor.add_argument('--duration', type=int, metavar='SEC',
                             help='Stop after 1–86400 seconds (JSON default: 5)')
        monitor.add_argument('--json', action='store_true', help='Print the final snapshot without a TUI')
        docker = actions.add_parser('docker', help='Inspect local Docker network, IPC and shared memory')
        docker.add_argument('container', nargs='?', help='Name or ID (default: list running containers)')
        docker.add_argument('--probe', action='store_true', help='Run a Python namespace and /dev/shm test')
        docker.add_argument('--ros-test', action='store_true',
                            help='Include --probe and test ROS 2 delivery with temporary nodes')
        links = actions.add_parser('interfaces', help='Compare IPv4 interfaces and test a selected link')
        links.add_argument('--interface', metavar='NAME', help='Limit checks to one interface')
        links.add_argument('--show-addresses', action='store_true', help='Include local IPv4 addresses')
        links.add_argument('--peer', dest='host', type=ipaddress.IPv4Address,
                           help='Run an authenticated test over --interface')
        links.add_argument('--pin-dds', action='store_true',
                           help='Request a client interface profile for Fast DDS 2 or Cyclone DDS')
        daemon = actions.add_parser('daemon', help='Compare the running CLI daemon with direct discovery')
        daemon.add_argument('--duration', type=int, choices=range(1, 11), default=5,
                            help='Observation window in seconds (default 5)')
        daemon.add_argument('--include-hidden', action='store_true',
                            help='Include hidden graph names')
        agent = actions.add_parser('agent', help='Accept one authenticated test')
        agent.add_argument('--bind', type=ipaddress.IPv4Address, default='127.0.0.1')
        agent.add_argument('--timeout', type=int, default=60, help='Seconds to wait for a client')
        test = actions.add_parser('test', help='Test a running Network Doctor agent')
        test.add_argument('host', type=ipaddress.IPv4Address)
        sweep = actions.add_parser('sweep', help='Measure ROS payload delivery, goodput and RTT')
        sweep.add_argument('host', type=ipaddress.IPv4Address, help='One-shot agent IPv4 address')
        sweep.add_argument('--sizes', default='64,1K,16K,64K,256K,1M',
                           help='Comma-separated payload bytes, K=1024, M=1048576')
        sweep.add_argument('--rate', type=int, default=10, help='Messages per second (1–100)')
        sweep.add_argument('--count', type=int, default=20, help='Measured messages per row (2–500)')
        sweep.add_argument('--qos', choices=['both', 'reliable', 'best_effort'], default='both')
        sweep.add_argument('--direction', choices=['forward', 'reverse', 'both'], default='forward',
                           help='Forward sends from client to agent')
        topic = actions.add_parser('topic', help='Check endpoints, QoS and delivery on a topic')
        topic.add_argument('name', help='Fully qualified topic, e.g. /scan')
        topic.add_argument('--peer', dest='host', type=ipaddress.IPv4Address,
                           help='Compare with an authenticated agent')
        mode = topic.add_mutually_exclusive_group()
        mode.add_argument('--duration', type=int, choices=range(1, 6), default=3,
                          help='Sampling window in seconds (default 3)')
        mode.add_argument('--graph-only', action='store_true', help='Do not subscribe')
        for action in (agent, test, topic, links, sweep):
            action.add_argument('--port', type=int, default=45800)
        for action in (local, daemon, agent, test, topic, links, docker, sweep):
            action.add_argument('--json', action='store_true', help='Print JSON')

    def main(self, *, parser, args):
        from rclpy.executors import ExternalShutdownException
        try:
            return self.dispatch(parser, args)
        except (KeyboardInterrupt, ExternalShutdownException):
            return 130

    def dispatch(self, parser, args):
        if args.action == 'monitor':
            from .monitor import run_monitor
            return run_monitor(args)
        if args.action == 'docker':
            from .docker import run_docker
            return run_docker(args)
        if args.action == 'interfaces':
            from .interfaces import run_interfaces
            return run_interfaces(args)
        if args.action == 'daemon':
            from .daemon import run_daemon
            return run_daemon(args)
        if args.action != 'local':
            from .peer import run_peer
            if not 1024 <= args.port <= 65534:
                parser.error('port must be 1024..65534')
            if args.action == 'agent' and not 1 <= args.timeout <= 3600:
                parser.error('timeout must be 1..3600 seconds')
            return run_peer(args)
        data = snapshot(os.environ, args.show_addresses, args.peer)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            render(data)
        return int(any(item['level'] == 'FAIL' for item in data['findings']))
