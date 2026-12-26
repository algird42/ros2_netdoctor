"""Exercise the installed CLI in an isolated Jazzy container."""
from contextlib import contextmanager
import json
import os
import selectors
import secrets
import subprocess


@contextmanager
def child(*args, stderr=None):
    process = subprocess.Popen(args, stderr=stderr, stdout=subprocess.PIPE, text=True)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


def check(*args, status=0):
    print('Checking', *args, flush=True)
    result = subprocess.run(['ros2', 'netdoctor', *args, '--json'], stdout=subprocess.PIPE,
                            timeout=35, text=True)
    assert result.returncode == status, result.stdout
    return json.loads(result.stdout)


def paired(*args, status=0):
    with child('ros2', 'netdoctor', 'agent', '--timeout', '15', '--json',
               stderr=subprocess.PIPE) as agent:
        with selectors.DefaultSelector() as selector:
            selector.register(agent.stderr, selectors.EVENT_READ)
            if not selector.select(10) or not agent.stderr.readline().startswith('Ready on '):
                raise RuntimeError('Agent did not start')
        result = check(*args, status=status)
        output, _ = agent.communicate(timeout=10)
        assert agent.returncode == 0, output
        return result, json.loads(output)


if __name__ == '__main__':
    os.environ.update(NETDOCTOR_KEY=secrets.token_hex(32), ROS_DOMAIN_ID='42')
    assert check('local')['rmw'] == os.environ['RMW_IMPLEMENTATION']
    assert check('daemon', '--duration', '1')['status'] == 'not_running'
    assert check('interfaces', '--interface', 'lo')['interfaces'][0]['udp_local'] == 'PASS'
    with child('python3', 'scripts/topic-fixture.py'):
        report, _ = paired('topic', '/ticks', '--peer', '127.0.0.1', '--duration', '2')
        assert not report['differences'], report
        for side in ('local', 'peer'):
            assert report[side]['sample']['messages'] > 0, report
        assert 'QOS_MISMATCH' in check('topic', '/bad', '--graph-only', status=1)['local']['issues']
        rows = check('monitor', '--watch', '/ticks', '--duration', '5')['topics']
        assert any(row['name'] == '/ticks' and row['hz'] for row in rows), rows
    report, peer = paired('test', '127.0.0.1')
    assert report == peer and report['ros_delivery'], report
    report, peer = paired('sweep', '127.0.0.1', '--sizes', '64,1K', '--count', '3',
                          '--direction', 'both')
    assert report == peer and len(report['rows']) == 8, report
