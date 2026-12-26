"""One authenticated, bounded diagnostic session over TCP. No remote commands."""

import hashlib
import hmac
import json
import secrets
import socket
import sys
import time


def mac(key, data):
    return hmac.digest(key, data, hashlib.sha256)


class Channel:
    def __init__(self, sock, key, agent):
        self.sock = sock
        self.out = b'agent' if agent else b'client'
        self.other = b'client' if agent else b'agent'
        self.deadline = time.monotonic() + 25
        nonce = secrets.token_bytes(32)
        sock.settimeout(5)
        sock.sendall(nonce)
        peer = self.read(32)
        pair = nonce + peer if agent else peer + nonce
        self.key = mac(key, b'netdoctor/v1' + pair)
        self.exchange(b'proof', {})

    def read(self, size):
        data = bytearray()
        while len(data) < size:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Session deadline reached')
            self.sock.settimeout(min(remaining, 10))
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError('Peer closed the session')
            data.extend(chunk)
        return bytes(data)

    def exchange(self, phase, obj):
        body = json.dumps(obj).encode()
        if len(body) > 4096:
            raise ValueError('Local report too large')
        tag = mac(self.key, self.out + phase + body)
        self.sock.sendall(len(body).to_bytes(2, 'big') + tag + body)
        length = int.from_bytes(self.read(2), 'big')
        if length > 4096:
            raise ValueError('Peer report too large')
        tag, body = self.read(32), self.read(length)
        if not hmac.compare_digest(tag, mac(self.key, self.other + phase + body)):
            raise ValueError('Authentication failed. Check NETDOCTOR_KEY on both hosts.')
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError('Invalid peer report')
        return result


def bind_device(sock, device):
    if not hasattr(socket, 'SO_BINDTODEVICE'):
        raise ValueError('Binding to a device requires Linux')
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b'\0')


def connect(args, key, run):
    if args.action == 'agent':
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((str(args.bind), args.port))
            listener.listen(1)
            listener.settimeout(args.timeout)
            print(f'Ready on {args.bind}:{args.port} for one session', file=sys.stderr, flush=True)
            conn, _ = listener.accept()
    elif args.action == 'interfaces':
        with socket.socket() as conn:
            conn.settimeout(5)
            bind_device(conn, args.interface)
            conn.bind((args.source, 0))
            conn.connect((str(args.host), args.port))
            return run(Channel(conn, key, False), args.port)
    else:
        conn = socket.create_connection((str(args.host), args.port), timeout=5)
    with conn:
        return run(Channel(conn, key, args.action == 'agent'), args.port)
