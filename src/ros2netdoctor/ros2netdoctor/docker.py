"""Inspect local Docker metadata. Active checks require one explicit container."""

from concurrent.futures import ThreadPoolExecutor
import json
import mmap
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile


# Request only the fields used for diagnostics. Never export Config.Env or mounts.
FORMAT = ('[{{json .Id}},{{json .Name}},{{json .State.Status}},'
          '{{json .HostConfig.NetworkMode}},{{json .HostConfig.IpcMode}},'
          '{{json .HostConfig.ShmSize}},{{len .NetworkSettings.Networks}}]')

# Use the container's configured user. Report only a comparison result for the marker.
SHM_CHECK = """
import json, mmap, os, sys
out = {}
for ns in ('net', 'ipc'):
    try:
        out[ns] = os.readlink('/proc/self/ns/' + ns)
    except OSError:
        out[ns] = None
try:
    info = os.statvfs('/dev/shm')
    out.update(total_bytes=info.f_blocks*info.f_frsize, free_bytes=info.f_bavail*info.f_frsize)
    with open('/dev/shm/' + sys.argv[1], 'rb') as stream:
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            out['marker'] = data[:32].hex()
except FileNotFoundError:
    out['marker'] = 'absent' if 'total_bytes' in out else 'unavailable'
except (OSError, ValueError):
    out['marker'] = 'unavailable'
print(json.dumps(out))
"""


def docker(*args):
    try:
        result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=8)
    except FileNotFoundError as exc:
        raise RuntimeError('Docker CLI not installed') from exc
    if result.returncode:
        if 'permission denied' in result.stderr.lower():
            raise RuntimeError('Docker socket access denied. Check the current session’s docker group.')
        if 'no such' in result.stderr.lower():
            raise RuntimeError('Container not found')
        raise RuntimeError('Docker operation failed. Check the daemon, container state and Python 3.')
    return result.stdout.strip()


def metadata(name):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', name):
        raise ValueError('Specify a container name or ID')
    raw = docker('container', 'inspect', '--format', FORMAT, name)
    cid, label, state, network, ipc, size, networks = json.loads(raw)
    return dict(id=cid, name=label.lstrip('/'), state=state, network=network,
                ipc=ipc, configured_shm_bytes=size, network_count=networks)


def check_shm(cid):
    token = secrets.token_bytes(32)
    with tempfile.NamedTemporaryFile(dir='/dev/shm', prefix='netdoctor-') as marker:
        marker.write(bytes(len(token)))
        marker.flush()
        with mmap.mmap(marker.fileno(), len(token)) as data:
            data[:] = token
            raw = docker('exec', cid, 'python3', '-I', '-S', '-c', SHM_CHECK, Path(marker.name).name)
    result = json.loads(raw)
    value = result.pop('marker')
    result['marker_visibility'] = ('shared' if value == token.hex() else
                                   'isolated' if value == 'absent' else 'unknown')
    for ns in ('net', 'ipc'):
        other = result.pop(ns)
        result[ns + '_same_as_host'] = (
            os.readlink('/proc/self/ns/' + ns) == other if other else None)
    return result


def worker(command):
    try:
        proc = subprocess.run(command, timeout=14, capture_output=True, text=True)
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith('NETDOCTOR ') and proc.returncode == 0:
                return json.loads(line.split(' ', 1)[1])
    except subprocess.TimeoutExpired:
        return {'error': 'timeout'}
    return {'error': 'worker unavailable; check ROS setup, Python and RMW'}


def trial(cid, mode):
    token = secrets.token_hex(12)
    script = Path(__file__).with_name('docker_worker.py').read_text()
    setup = ('if [[ "$ROS_DISTRO" =~ ^[a-z]+$ && -f /opt/ros/$ROS_DISTRO/setup.bash ]]; '
             'then source "/opt/ros/$ROS_DISTRO/setup.bash"; fi; exec python3 "$@"')
    remote = ['docker', 'exec', cid, 'bash', '-c', setup, 'netdoctor',
              '-c', script, 'container', token, mode]
    local = [sys.executable, '-c', script, 'host', token, mode]
    with ThreadPoolExecutor(2) as pool:
        result = dict(zip(('container', 'host'), pool.map(worker, [remote, local])))
    if any('error' in side for side in result.values()):
        result['delivery'] = 'UNKNOWN'
    else:
        result['delivery'] = 'PASS' if all(side['received'] for side in result.values()) else 'FAIL'
    return result


def findings(row):
    notes = []
    shm = row.get('shm', {})
    if row['network'] == 'host' and (shm.get('marker_visibility') == 'isolated' or
                                     (not shm and row['ipc'] == 'private')):
        notes.append('HOST_PRIVATE_SHM')
    if row['ipc'] == 'host' and shm.get('marker_visibility') == 'isolated':
        notes.append('SHM_MOUNT_DIFFERS')
    if shm.get('free_bytes') == 0:
        notes.append('SHM_FULL')
    if shm.get('marker_visibility') == 'unknown':
        notes.append('SHM_UNKNOWN')
    baseline = row.get('default', {})
    udp = row.get('udp', {})
    if any(udp.get(side, {}).get('fastdds_shm_mapped') for side in ('container', 'host')):
        notes.append('UDP_PROFILE_SHM_ACTIVE')
    if baseline.get('delivery') in ('PASS', 'FAIL'):
        if baseline['host']['domain'] != baseline['container']['domain']:
            notes.append('DOMAIN_MISMATCH')
        if baseline['host']['rmw'] != baseline['container']['rmw']:
            notes.append('RMW_DIFFERS')
        if baseline['delivery'] == 'FAIL':
            notes.append('DELIVERY_FAILED')
            if all(baseline[side]['matched'] for side in ('container', 'host')):
                notes.append('MATCHED_WITHOUT_DELIVERY')
            if udp.get('delivery') == 'PASS' and 'UDP_PROFILE_SHM_ACTIVE' not in notes:
                notes.append('UDP_RECOVERED')
    return notes


def diagnose(args):
    active = args.probe or args.ros_test
    if active and not args.container:
        raise ValueError('An active test requires a single named container')
    endpoint = docker('context', 'inspect', '--format', '{{.Endpoints.docker.Host}}')
    if not endpoint.startswith('unix://'):
        raise ValueError('Docker Doctor requires a local Linux Docker socket')
    targets = [args.container] if args.container else docker('ps', '--quiet', '--no-trunc').splitlines()
    rows = []
    for target in targets:
        row = metadata(target)
        cid = row.pop('id')
        if active:
            if row['state'] != 'running':
                raise ValueError('Select a running container for active checks')
            row['shm'] = check_shm(cid)
        if args.ros_test:
            default = row['default'] = trial(cid, 'default')
            if all(default[side].get('rmw', '').startswith('rmw_fastrtps')
                   for side in ('host', 'container')):
                row['udp'] = trial(cid, 'udp')
        row['findings'] = findings(row)
        rows.append(row)
    return {'containers': rows}


HINTS = {
    'HOST_PRIVATE_SHM': 'Host networking with separate shared memory. Compare ROS delivery with UDP.',
    'SHM_MOUNT_DIFFERS': 'Host IPC is configured but the host marker was absent.',
    'SHM_FULL': 'No available space on /dev/shm.',
    'SHM_UNKNOWN': 'Marker access unavailable. Check the mount and user permissions.',
    'DOMAIN_MISMATCH': 'Compare ROS_DOMAIN_ID on the host and in the container.',
    'RMW_DIFFERS': 'The two test processes loaded different middleware.',
    'DELIVERY_FAILED': 'Two-way ROS delivery was not confirmed in the default trial.',
    'UDP_PROFILE_SHM_ACTIVE': 'A Fast DDS SHM mapping remained with the UDP profile. Check LOCALHOST settings.',
    'MATCHED_WITHOUT_DELIVERY': 'Both subscriptions matched. Check data transport and SHM visibility.',
    'UDP_RECOVERED': 'Delivery recovered with a UDP profile. Investigate SHM and DDS profiles.',
}


def render(report):
    if not report['containers']:
        print('No running containers.')
    for row in report['containers']:
        print('{name} ({state})  network={network}  IPC={ipc}  networks={network_count}'.format(**row))
        print('  Configured SHM bytes:', row['configured_shm_bytes'])
        if 'shm' in row:
            data = row['shm']
            print('  Same namespace as host: net={net_same_as_host} IPC={ipc_same_as_host}'.format(**data))
            print('  /dev/shm marker:', data['marker_visibility'],
                  '| free / total bytes:', data.get('free_bytes'), '/', data.get('total_bytes'))
        for mode in ('default', 'udp'):
            if mode in row:
                result = row[mode]
                print(' ', mode, 'delivery:', result['delivery'])
                for side in ('host', 'container'):
                    info = result[side]
                    if 'error' in info:
                        print('   ', side, info['error'])
                    else:
                        print(f"    {side}: {info['rmw']} domain={info['domain']} "
                              f"matched={info['matched']} received={info['received']} "
                              f"SHM mapped={info['fastdds_shm_mapped']}")
        for code in row['findings']:
            print(f'  [{code}] {HINTS[code]}')


def run_docker(args):
    try:
        report = diagnose(args)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, KeyError, TypeError) as exc:
        error = 'Docker command timed out' if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        print(json.dumps({'error': error}) if args.json else f'[ERROR] {error}')
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        render(report)
    for row in report['containers']:
        if 'SHM_UNKNOWN' in row['findings'] or any(
                row.get(k, {}).get('delivery') == 'UNKNOWN' for k in ('default', 'udp')):
            return 2
    return int(any(set(row['findings']) & {'SHM_FULL', 'DELIVERY_FAILED', 'SHM_MOUNT_DIFFERS'}
                   for row in report['containers']))
