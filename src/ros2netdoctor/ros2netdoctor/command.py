"""Read-only ROS 2 environment snapshot. No discovery or peer traffic."""

import json
import os
import platform

import psutil
import rclpy
from ros2cli.command import CommandExtension


def snapshot(env):
    """Allowlist settings so the report excludes addresses and profile contents."""
    try:
        interfaces = sorted(
            name for name, info in psutil.net_if_stats().items() if info.isup
        )
    except OSError:
        interfaces = None
    return {
        'ros_distro': env.get('ROS_DISTRO', 'unknown'),
        'python': platform.python_version(),
        'rmw': rclpy.get_rmw_implementation_identifier(),
        'domain_id': env.get('ROS_DOMAIN_ID') or '0',
        'discovery_range': env.get('ROS_AUTOMATIC_DISCOVERY_RANGE') or 'unset',
        'localhost_only': env.get('ROS_LOCALHOST_ONLY') or 'unset',
        'static_peers_configured': bool(env.get('ROS_STATIC_PEERS')),
        'discovery_server_configured': bool(env.get('ROS_DISCOVERY_SERVER')),
        'interfaces_up': interfaces,
    }


class NetworkDoctor(CommandExtension):
    """Inspect the local ROS 2 network environment."""

    def add_arguments(self, parser, cli_name):
        parser.add_argument('action', choices=['local'], help='Show local settings')
        parser.add_argument('--json', action='store_true', help='Print JSON')

    def main(self, *, parser, args):
        data = snapshot(os.environ)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            for name, value in data.items():
                if value is None:
                    value = 'unavailable'
                elif isinstance(value, list):
                    value = ', '.join(value) or 'none'
                print(f'{name:28} {value}')
        return 0
