"""Pure diagnostic rules. No changes to the system or ROS graph."""


def diagnose(data):
    results = []

    def add(level, code, message):
        results.append(dict(level=level, code=code, message=message))

    rmw = data['rmw']
    fast = rmw.startswith('rmw_fastrtps')
    dds = fast or rmw.startswith('rmw_cyclonedds')
    domain = data['domain_id']
    if not domain.isascii() or not domain.isdecimal() or len(domain) > 10:
        add('FAIL', 'DOMAIN_INVALID', 'Set ROS_DOMAIN_ID to a non-negative decimal integer.')
    elif dds and int(domain) > 232:
        add('WARN', 'DOMAIN_PORTS', 'Domain exceeds 232. Check DDS port mapping.')
    discovery = data['discovery_range']
    if dds:
        if discovery not in ('unset', 'SUBNET', 'LOCALHOST', 'OFF', 'SYSTEM_DEFAULT'):
            add('FAIL', 'DISCOVERY_RANGE', 'Check ROS_AUTOMATIC_DISCOVERY_RANGE spelling.')
        if discovery == 'OFF':
            add('WARN', 'DISCOVERY_OFF', 'Discovery is disabled, including static peers.')
        elif discovery == 'LOCALHOST' and not data['static_peers_configured']:
            add('WARN', 'LOCAL_ONLY', 'Local discovery only. Check peer settings for remote use.')
        if data['localhost_only'] == '1':
            add('WARN', 'LEGACY_LOCAL', 'ROS_LOCALHOST_ONLY=1 can restrict discovery. Review legacy settings.')
        elif data['localhost_only'] not in ('unset', '0'):
            add('WARN', 'LEGACY_VALUE', 'Use 0 or 1 for ROS_LOCALHOST_ONLY.')
    else:
        add('INFO', 'RMW_OTHER', 'DDS-specific discovery rules skipped for this middleware.')
    if data['discovery_server_configured']:
        add('INFO', 'SERVER', 'Check Fast DDS server reachability separately.' if fast else
            'ROS_DISCOVERY_SERVER is a Fast DDS setting. Check your middleware configuration.')
    for key, status in data['profiles'].items():
        if status in ('unreadable', 'invalid_xml'):
            add('WARN', 'PROFILE', f'{key}: {status}. Check the local file and XML syntax.')
        elif status == 'other_vendor':
            add('INFO', 'PROFILE_VENDOR', f'{key} belongs to another middleware.')
    if fast and 'FASTDDS_DEFAULT_PROFILES_FILE' in data['profiles']:
        add('INFO', 'PROFILE_VERSION', 'Fast DDS 2.14 uses FASTRTPS_DEFAULT_PROFILES_FILE. Verify the installed version.')

    rows = data['interfaces']
    routes = data['routes']
    if rows is None or any(r['ipv4'] is None for r in rows):
        add('UNKNOWN', 'INTERFACES', 'Interface or address information is unavailable.')
    else:
        active = [r for r in rows if r['up'] and not r['loopback'] and r['ipv4']]
        if not active:
            add('WARN', 'NO_IPV4', 'No active non-loopback IPv4 interface. Check the intended link.')
        if len(active) > 1:
            add('INFO', 'MULTIPLE_LINKS', 'Multiple IPv4 links. Check DDS interface selection and advertised addresses.')
        if active and all(r['multicast'] is False for r in active):
            add('INFO', 'NO_MULTICAST', 'No active IPv4 link advertises multicast. Check unicast discovery options.')
        for row in active:
            if 0 < row['mtu'] < 1500:
                add('INFO', 'MTU', f"{row['name']} MTU below 1500. Check path MTU if larger samples fail.")
    defaults = {r.get('dev') for r in routes['main_default'] or []}
    tunnels = {r['name'] for r in rows or [] if r['tunnel']}
    for key, entries in routes.items():
        if entries is None:
            add('UNKNOWN', 'ROUTE_LOOKUP', f'{key}: check iproute2, permissions and route availability.')
        elif not entries:
            add('INFO', 'NO_ROUTE', f'{key}: no entries. Directly connected peers may still work.')
        elif key != 'main_default':
            dev = entries[0].get('dev')
            if dev and (dev in tunnels or (defaults and dev not in defaults)):
                add('INFO', 'ROUTE_SELECTION', f'{key} uses {dev}. Check policy routing and DDS interface binding.')
    if None in data['buffers_bytes'].values():
        add('UNKNOWN', 'BUFFERS', 'Some Linux socket buffer settings are unavailable.')
    return results
