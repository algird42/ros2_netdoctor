"""Standalone code executed in two disposable Python processes by Docker Doctor."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time


def exchange(role, session):
    import rclpy
    from std_msgs.msg import String

    other = 'host' if role == 'container' else 'container'
    prefix = 'netdoctor_' + session + '_'
    rclpy.init(args=[])
    node = rclpy.create_node(prefix + role, enable_rosout=False, start_parameter_services=False)
    received = False

    def callback(msg):
        nonlocal received
        if msg.data == session + other:
            received = True

    pub = node.create_publisher(String, '/' + prefix + role, 5)
    sub = node.create_subscription(String, '/' + prefix + other, callback, 5)
    matched = False
    end = time.monotonic() + 5
    send = 0
    while time.monotonic() < end:
        if time.monotonic() >= send:
            pub.publish(String(data=session + role))
            send = time.monotonic() + 0.2
        rclpy.spin_once(node, timeout_sec=0.05)
        matched |= sub.get_publisher_count() > 0
    try:
        shm_mapped = '/dev/shm/fastrtps_' in Path('/proc/self/maps').read_text(errors='replace')
    except OSError:
        shm_mapped = None
    result = dict(fastdds_shm_mapped=shm_mapped, matched=matched, received=received, domain=node.context.get_domain_id(),
                  rmw=rclpy.get_rmw_implementation_identifier())
    node.destroy_node()
    rclpy.shutdown()
    return result


def main(role, session, mode):
    with tempfile.TemporaryDirectory(prefix='netdoctor-') as directory:
        if mode == 'udp':
            profile = Path(directory) / 'udp.xml'
            profile.write_text("""<profiles xmlns="http://www.eprosima.com/XMLSchemas/fastRTPS_Profiles">
<transport_descriptors><transport_descriptor>
<transport_id>doctor_udp</transport_id><type>UDPv4</type>
</transport_descriptor></transport_descriptors>
<participant profile_name="doctor_udp" is_default_profile="true"><rtps>
<userTransports><transport_id>doctor_udp</transport_id></userTransports>
<useBuiltinTransports>false</useBuiltinTransports>
</rtps></participant></profiles>""")
            os.environ['FASTRTPS_DEFAULT_PROFILES_FILE'] = str(profile)
        print('NETDOCTOR ' + json.dumps(exchange(role, session)))


if __name__ == '__main__':
    main(*sys.argv[1:])
