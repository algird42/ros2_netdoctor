"""Inspect explicitly configured local XML without exposing paths or content."""

import os
from pathlib import Path
from xml.parsers import expat


def reject_doctype(*args):
    raise ValueError('DTD disabled')


def inspect_xml(value, cyclone=False, hints=None):
    limit = 1024 * 1024
    try:
        if cyclone and value.lstrip().startswith('<'):
            data = value.encode()
        else:
            if cyclone and (',' in value or '${' in value):
                return 'unchecked'
            path = value.removeprefix('file://') if cyclone else value
            if '://' in path or not Path(path).is_file() or not os.access(path, os.R_OK):
                return 'unreadable'
            with open(path, 'rb') as stream:
                data = stream.read(limit + 1)
        if len(data) > limit:
            return 'unchecked'
        # Record element presence only. Values may contain private endpoints.
        selectors = {
            'interfaceWhiteList': 'interface_filter',
            'interfaces': 'interface_filter',
            'NetworkInterface': 'interface_selection',
            'NetworkInterfaceAddress': 'interface_selection',
            'AllowMulticast': 'multicast_policy',
            'initialPeersList': 'initial_peers',
            'Peers': 'initial_peers',
            'useBuiltinTransports': 'builtin_transport_policy',
            'transport_descriptors': 'custom_transports',
            'discoveryProtocol': 'discovery_protocol',
            'metatrafficMulticastLocatorList': 'discovery_multicast',
        }
        found = set()

        def start(name, attrs):
            key = name.split('}')[-1]
            if key in selectors:
                found.add(selectors[key])

        parser = expat.ParserCreate(namespace_separator='}')
        parser.StartElementHandler = start
        parser.StartDoctypeDeclHandler = reject_doctype
        parser.Parse(data, True)
        if hints is not None:
            hints.extend(sorted(found))
        return 'well_formed'
    except OSError:
        return 'unreadable'
    except expat.ExpatError:
        return 'invalid_xml'
    except (ValueError, LookupError):
        return 'unchecked'


def profiles(env, rmw, hints=None):
    fast = rmw.startswith('rmw_fastrtps')
    result = {}

    def check(key, value, cyclone=False):
        found = []
        result[key] = inspect_xml(value, cyclone, found)
        if hints is not None and found:
            hints[key] = found

    for key in ('FASTRTPS_DEFAULT_PROFILES_FILE', 'FASTDDS_DEFAULT_PROFILES_FILE',
                'CYCLONEDDS_URI'):
        if env.get(key):
            cyclone = key == 'CYCLONEDDS_URI'
            relevant = rmw == 'rmw_cyclonedds_cpp' if cyclone else fast
            if relevant:
                check(key, env[key], cyclone)
            else:
                result[key] = 'other_vendor'
    if fast and env.get('SKIP_DEFAULT_XML') != '1':
        default = 'DEFAULT_FASTRTPS_PROFILES.xml'
        if Path(default).is_file():
            check(default, default)
    return result
