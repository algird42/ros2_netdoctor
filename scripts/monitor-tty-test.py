"""Exercise the installed CLI with a real terminal inside the test container."""
import fcntl
import os
import pty
import select
import signal
import struct
import termios
import time


def resize(rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


def expect(text, timeout=5):
    output = bytearray()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if select.select([fd], [], [], 0.2)[0]:
            output.extend(os.read(fd, 65536))
            if text.encode() in output:
                print('TTY:', text, flush=True)
                return
    raise AssertionError((text, output[-150:]))


pid, fd = pty.fork()
if pid == 0:
    os.environ['TERM'] = 'xterm-256color'
    os.execlp('bash', 'bash', '-c',
              'source /ws/install/setup.bash && exec ros2 netdoctor monitor --duration 35')
try:
    resize(28, 110)
    expect('NETDOCTOR')
    expect('/ticks', 10)
    os.write(fd, b'/ticks\r\r')
    expect('WATCH')
    expect('LIVE', 8)
    os.write(fd, b' ')
    expect('PAUSED')
    os.write(fd, b' ')
    expect('LIVE')
    os.write(fd, b'\t')
    expect('NODES')
    os.write(fd, b'e')
    expect('EVENTS')
    os.write(fd, b'?')
    expect('KEYBOARD')
    os.write(fd, b'?t')
    expect('TOPICS')
    os.write(fd, b's')
    expect('hz')
    resize(10, 45)
    expect('Resize')
    resize(24, 100)
    expect('NETDOCTOR')
    os.write(fd, b'q')
    for _ in range(50):
        child, status = os.waitpid(pid, os.WNOHANG)
        if child:
            pid = None
            assert status == 0, status
            break
        time.sleep(0.1)
    assert pid is None, 'Quit timed out'
finally:
    if pid:
        os.kill(pid, signal.SIGTERM)
    os.close(fd)
