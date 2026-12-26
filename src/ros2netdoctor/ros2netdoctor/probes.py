"""Small bidirectional probes. Missing observations remain distinct from failures."""

from contextlib import ExitStack
import socket
import time

import rclpy
import rclpy.executors
from rclpy.context import Context
from std_msgs.msg import String

from .session import bind_device, mac

GROUP = '239.255.77.77'
CHECKS = ('udp', 'multicast', 'ros_match', 'ros_message')


def datagram(stack, local, port, multicast, device=None):
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    if device:
        bind_device(sock, device)
    sock.setblocking(False)
    if multicast:
        interface = socket.inet_aton(local[0])
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((GROUP, port + 1))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                        socket.inet_aton(GROUP) + interface)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, interface)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    else:
        sock.bind(local)
    return sock


def probe(channel, port, device=None):
    with ExitStack() as stack:
        local, remote = channel.sock.getsockname(), channel.sock.getpeername()
        received = dict.fromkeys(CHECKS, False)
        sent = dict.fromkeys(CHECKS, False)
        sockets = {}
        for kind, dest in [('udp', remote), ('multicast', (GROUP, port + 1))]:
            try:
                sock = datagram(stack, local, port, kind == 'multicast', device)
                sockets[kind] = (sock, dest)
            except OSError:
                received[kind] = None

        def token(role, kind):
            return mac(channel.key, role + kind.encode())

        def callback(msg):
            if msg.data == token(channel.other, 'ros').hex():
                received['ros_message'] = True

        node = None
        try:
            context = Context()
            rclpy.init(args=[], context=context)
            stack.callback(context.try_shutdown)
            name = 'netdoctor_' + mac(channel.key, b'topic').hex()[:16]
            node = rclpy.create_node(name + '_' + channel.out.decode(), context=context,
                                     enable_rosout=False, start_parameter_services=False)
            stack.callback(node.destroy_node)
            pub = node.create_publisher(String, '/' + name + '/' + channel.out.decode(), 5)
            sub = node.create_subscription(String, '/' + name + '/' + channel.other.decode(),
                                           callback, 5)
            executor = rclpy.executors.SingleThreadedExecutor(context=context)
            stack.callback(executor.shutdown)
            executor.add_node(node)
        except (RuntimeError, ValueError, OSError):
            node = None
            received['ros_match'] = received['ros_message'] = None

        channel.exchange(b'ready', {})
        end = time.monotonic() + 4
        next_send = 0
        while time.monotonic() < end:
            now = time.monotonic()
            if now >= next_send:
                next_send = now + 0.2
                for kind, (sock, dest) in sockets.items():
                    try:
                        sock.sendto(token(channel.out, kind), dest)
                        sent[kind] = True
                    except OSError:
                        pass
                if node:
                    pub.publish(String(data=token(channel.out, 'ros').hex()))
                    sent['ros_message'] = sent['ros_match'] = True
            for kind, (sock, _) in sockets.items():
                for _ in range(16):
                    try:
                        packet = sock.recv(128)
                    except BlockingIOError:
                        break
                    except OSError:
                        received[kind] = None
                        break
                    if packet == token(channel.other, kind):
                        received[kind] = True
            if node:
                received['ros_match'] |= sub.get_publisher_count() > 0
                executor.spin_once(timeout_sec=0.025)
            else:
                time.sleep(0.025)
        return dict(sent=sent, received=received)
