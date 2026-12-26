"""Linux network observations. Route lookups never send packets to the target."""

import ipaddress
import json
from pathlib import Path
import socket
import subprocess

import psutil


def interfaces(show):
    try:
        stats = psutil.net_if_stats()
    except (OSError, psutil.Error):
        return None
    try:
        addresses = psutil.net_if_addrs()
    except (OSError, psutil.Error):
        addresses = None
    rows = []
    for name, stat in sorted(stats.items()):
        flags = set(stat.flags.split(',')) if stat.flags else set()
        row = dict(name=name, up=stat.isup, mtu=stat.mtu,
                   multicast='multicast' in flags if flags else None,
                   loopback='loopback' in flags or name == 'lo',
                   tunnel='pointopoint' in flags or name.startswith(
                       ('tun', 'tap', 'wg', 'tailscale', 'zt', 'ppp')))
        for key, family in [('ipv4', socket.AF_INET), ('ipv6', socket.AF_INET6)]:
            ips = [] if addresses is None else [
                a.address for a in addresses.get(name, []) if a.family == family]
            row[key] = None if addresses is None else (ips if show else len(ips))
        rows.append(row)
    return rows


def route(show, target=None, device=None):
    command = ['ip', '-j', '-4', 'route']
    command += ['get', str(ipaddress.IPv4Address(target))] if target else ['show', 'default']
    if device:
        command += ['oif', device]
    try:
        result = subprocess.run(command, capture_output=True, timeout=2, check=True)
        entries = json.loads(result.stdout)
        if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
            return None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    keys = ['dev', 'metric', 'table', 'type']
    if show:
        keys.extend(['gateway', 'prefsrc', 'dst'])
    return [{k: entry[k] for k in keys if k in entry} for entry in entries]


def read_number(name):
    try:
        return int((Path('/proc/sys/net/core') / name).read_text())
    except (OSError, ValueError):
        return None


def collect(show=False, peer=None):
    routes = {'main_default': route(show), 'multicast': route(show, '239.255.0.1')}
    if peer:
        routes['peer'] = route(show, peer)
    return {
        'interfaces': interfaces(show),
        'routes': routes,
        'buffers_bytes': {key: read_number(key) for key in
                          ('rmem_default', 'rmem_max', 'wmem_default', 'wmem_max')},
        'addresses_visible': show,
    }
