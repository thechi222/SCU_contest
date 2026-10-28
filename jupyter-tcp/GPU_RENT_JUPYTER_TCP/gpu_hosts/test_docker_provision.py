import importlib
import importlib.util
import json
import struct
import unittest
from unittest.mock import Mock


class Wire:
    def __init__(self, payload):
        self.payload, self.sent = bytearray(payload), b''
    def settimeout(self, value): pass
    def sendall(self, value): self.sent += value
    def recv_into(self, buf):
        size = min(len(buf), 2, len(self.payload))
        buf[:size] = self.payload[:size]
        del self.payload[:size]
        return size
    def close(self): pass


class ProvisionTests(unittest.TestCase):
    def invoke(self, frame, code=0):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.docker_provision'),
                             'Read-only rootfs requires fixed exec stdin provisioning')
        module = importlib.import_module('gpu_hosts.docker_provision')
        api, wire = Mock(), Wire(frame)
        api.exec_create.return_value = {'Id':'e' * 64}
        api.exec_start.return_value = wire
        api.exec_inspect.return_value = {'Running':False, 'ExitCode':code}
        module.provision_runtime(api, 'c' * 64, {'token':'secret-test'})
        return api, wire

    def test_fragmented_acknowledgement_and_secret_only_in_stdin(self):
        api, wire = self.invoke(struct.pack('>BxxxI',1,3) + b'ok\n')
        self.assertEqual(json.loads(wire.sent), {'token':'secret-test'})
        self.assertNotIn('secret-test', repr(api.exec_create.call_args))
        self.assertEqual(api.exec_create.call_args.kwargs['user'], '65532:65532')

    def test_truncated_oversized_wrong_stream_and_failed_exec_are_rejected(self):
        for frame, code in [(b'',0), (b'\x01',0),
                            (struct.pack('>BxxxI',1,8193),0),
                            (struct.pack('>BxxxI',2,3)+b'ok\n',0),
                            (struct.pack('>BxxxI',1,3)+b'ok\n',1)]:
            with self.subTest(frame=frame), self.assertRaises(RuntimeError):
                self.invoke(frame, code)
