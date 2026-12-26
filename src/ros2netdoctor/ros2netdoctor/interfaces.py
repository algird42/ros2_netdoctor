"""IPv4 local loop tests and explicit, authenticated device-bound tests."""

from contextlib import contextmanager
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import time

import rclpy

from .network import interfaces, route
from .peer import execute, render_peer
from .probes import GROUP

DISCOVERY = '239.255.0.1'


def link_kind(row):
    name = row['name']
    path = Path('/sys/class/net') / name
    if row['loopback']:
        return 'loopback'
    if (path / 'wireless').exists() or (path / 'phy80211').exists():
        return 'wifi'
    if row['tunnel']:
        return 'tunnel'
    if (path / 'bridge').exists():
        return 'bridge'
    if name.startswith('veth'):
        return 'veth'
    return 'other'


def loop_check(address, multicast):
    """A nonce sent to our own IP or through the local multicast loop (TTL 0)."""
    nonce = secrets.token_bytes(24)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rx, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
            tx.bind((address, 0))
            target = GROUP if multicast else address
            rx.bind((target, 0))
            if multicast:
                interface = socket.inet_aton(address)
                rx.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                              socket.inet_aton(GROUP) + interface)
                tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, interface)
                tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
                tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 0)
            tx.sendto(nonce, (target, rx.getsockname()[1]))
            end = time.monotonic() + 0.4
            while time.monotonic() < end:
                rx.settimeout(max(0.001, end - time.monotonic()))
                packet, source = rx.recvfrom(128)
                if packet == nonce and source == tx.getsockname():
                    return 'PASS'
            return 'FAIL'
    except TimeoutError:
        return 'FAIL'
    except OSError:
        return 'UNKNOWN'


def inspect_link(row, show):
    addresses = row['ipv4']
    result = dict(name=row['name'], kind=link_kind(row), up=row['up'], mtu=row['mtu'],
                  multicast_flag=row['multicast'], udp_local='SKIP', multicast_local='SKIP',
                  multicast_oif=None, ipv4_count=None if addresses is None else len(addresses))
    if show:
        result['ipv4'] = addresses
    if not row['up'] or addresses == []:
        return result
    if addresses is None:
        result.update(udp_local='UNKNOWN', multicast_local='UNKNOWN')
        return result
    address = addresses[0]
    result['udp_local'] = loop_check(address, False)
    if row['multicast'] is not False:
        result['multicast_local'] = loop_check(address, True)
        entries = route(False, DISCOVERY, row['name'])
        if entries:
            result['multicast_oif'] = entries[0].get('dev')
    return result


def findings(rows, routes):
    notes = []
    defaults = {r['dev'] for r in routes['main_default'] or [] if 'dev' in r}
    if any(entries is None for entries in routes.values()):
        notes.append('ROUTE_UNKNOWN: check iproute2 and routing permissions.')
    for key in ('multicast', 'peer'):
        for item in routes.get(key) or []:
            dev = item.get('dev')
            if dev and defaults and dev not in defaults:
                notes.append(f'{key.upper()}_ROUTE_DIFFERS: {dev} differs from the main default.')
            if key == 'peer' and dev != rows[0]['name']:
                notes.append('PEER_OVERRIDE: the selected device differs from automatic routing.')
    for row in rows:
        if row['ipv4_count'] and row['ipv4_count'] > 1:
            notes.append(row['name'] + ': testing the first IPv4 address only.')
        if row['kind'] == 'tunnel' and row['up']:
            notes.append(row['name'] + ': possible tunnel. Verify DDS interface selection.')
    return notes


@contextmanager
def udp_profile(address):
    """Scope an opt-in UDP transport whitelist to this CLI invocation."""
    ip = ipaddress.IPv4Address(address)
    rmw = rclpy.get_rmw_implementation_identifier()
    if rmw == 'rmw_cyclonedds_cpp':
        if os.getenv('CYCLONEDDS_URI'):
            raise ValueError('Existing Cyclone DDS settings detected. Omit --pin-dds.')
        xml = (f'<CycloneDDS><Domain Id="any"><General><Interfaces>'
               f'<NetworkInterface address="{ip}"/>'
               '</Interfaces></General></Domain></CycloneDDS>')
        with profile_environment('CYCLONEDDS_URI', xml):
            yield 'cyclonedds_interface_profile_requested'
        return
    if not rmw.startswith('rmw_fastrtps'):
        raise ValueError('--pin-dds requires Fast DDS or Cyclone DDS on Jazzy')
    if any(os.getenv(k) for k in ('FASTRTPS_DEFAULT_PROFILES_FILE', 'FASTDDS_DEFAULT_PROFILES_FILE',
                                  'FASTDDS_BUILTIN_TRANSPORTS', 'SKIP_DEFAULT_XML')) or \
            Path('DEFAULT_FASTRTPS_PROFILES.xml').exists():
        raise ValueError('Existing Fast DDS settings detected. Omit --pin-dds.')
    with tempfile.TemporaryDirectory(prefix='netdoctor-') as directory:
        path = Path(directory) / 'transport.xml'
        path.write_text(f"""<profiles xmlns="http://www.eprosima.com/XMLSchemas/fastRTPS_Profiles">
<transport_descriptors><transport_descriptor>
  <transport_id>netdoctor_udp</transport_id><type>UDPv4</type>
  <interfaceWhiteList><address>{ip}</address></interfaceWhiteList>
</transport_descriptor></transport_descriptors>
<participant profile_name="netdoctor" is_default_profile="true"><rtps>
  <userTransports><transport_id>netdoctor_udp</transport_id></userTransports>
  <useBuiltinTransports>false</useBuiltinTransports>
</rtps></participant></profiles>""")
        with profile_environment('FASTRTPS_DEFAULT_PROFILES_FILE', str(path)):
            yield 'fastdds_udp_profile_requested'


@contextmanager
def profile_environment(key, value):
    old = os.environ.get(key)
    os.environ[key] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old


def diagnose(args):
    if args.pin_dds and not args.host:
        raise ValueError('--pin-dds requires --peer')
    if args.host and (not args.interface or args.host.is_multicast or args.host.is_unspecified
                      or int(args.host) == 0xffffffff or not 1024 <= args.port <= 65534):
        raise ValueError('Use --interface NAME, a unicast IPv4 peer and port 1024..65534')
    rows = interfaces(True)
    if rows is None:
        raise OSError('Interface enumeration unavailable')
    if args.interface:
        rows = [row for row in rows if row['name'] == args.interface]
        if not rows:
            raise ValueError('Unknown interface')
    routes = {'main_default': route(False), 'multicast': route(False, DISCOVERY)}
    if args.host:
        routes['peer'] = route(False, args.host)
    links = [inspect_link(row, args.show_addresses) for row in rows]
    report = dict(interfaces=links, routes=routes, findings=findings(links, routes))
    if args.host:
        if not rows[0]['up'] or not rows[0]['ipv4']:
            raise ValueError('Selected interface needs an active IPv4 address')
        args.source = rows[0]['ipv4'][0]
        report['device'] = args.interface
        report['dds_selection'] = 'automatic'
        if args.pin_dds:
            with udp_profile(args.source) as selection:
                report['peer'] = execute(args)
            report['dds_selection'] = selection
        else:
            report['peer'] = execute(args)
    return report


def render(data):
    print('Local IPv4 checks (self-delivery only)')
    print(f"{'Interface':18} {'Kind':10} {'State':6} {'MTU':>6}  {'UDP':8} {'Multicast':10} Route (oif)")
    for row in data['interfaces']:
        state = 'UP' if row['up'] else 'DOWN'
        print(f"{row['name']:18} {row['kind']:10} {state:6} {row['mtu']:6}  "
              f"{row['udp_local']:8} {row['multicast_local']:10} {row['multicast_oif'] or '-'}")
        if row.get('ipv4'):
            print('  IPv4:', ', '.join(row['ipv4']))
    print('Automatic IPv4 routes (multicast target 239.255.0.1)')
    for kind, entries in data['routes'].items():
        names = [item.get('dev', '?') for item in entries or []]
        print(f"  {kind}: " + (', '.join(names) or ('unknown' if entries is None else 'none')))
    for note in data['findings']:
        print('  ' + note)
    if 'peer' in data:
        print(f"Peer TCP/UDP device: {data['device']} | DDS: {data['dds_selection']}")
        render_peer(data['peer'])


def run_interfaces(args):
    try:
        data = diagnose(args)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError) as exc:
        print(json.dumps({'error': str(exc)}) if args.json else f'[ERROR] {exc}')
        return 2
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        render(data)
    if 'peer' in data:
        peer = data['peer']
        return int(any(value != 'PASS' for side in ('client_to_agent', 'agent_to_client')
                       for value in peer[side].values()))
    return int(any('FAIL' in (r['udp_local'], r['multicast_local']) for r in data['interfaces']))
