"""Fixed exec stdin protocol. No credential enters Docker argv, env or errors."""
import json
import struct
import time


def provision_runtime(api, container_id, payload):
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode() + b'\n'
    if len(raw) > 4096:
        raise ValueError('Private provisioning record exceeds limit')
    execute = api.exec_create(container_id,
        ['python', '-I', '/opt/runtime/provision.py'],
        stdin=True, stdout=True, stderr=True, tty=False, user='65532:65532')
    attached = api.exec_start(execute['Id'], socket=True, tty=False)
    wire = getattr(attached, '_sock', attached)
    try:
        wire.settimeout(10)
        wire.sendall(raw)
        def read_exact(size):
            buf, pos = bytearray(size), 0
            while pos < size:
                count = wire.recv_into(memoryview(buf)[pos:])
                if not count:
                    raise RuntimeError('Private provisioning acknowledgement is truncated')
                pos += count
            return bytes(buf)
        stream, length = struct.unpack('>BxxxI', read_exact(8))
        if stream != 1 or length != 3 or read_exact(length) != b'ok\n':
            raise RuntimeError('Private provisioning was rejected')
        deadline = time.monotonic() + 10
        while True:
            result = api.exec_inspect(execute['Id'])
            if result.get('Running') is False:
                if result.get('ExitCode') != 0:
                    raise RuntimeError('Private provisioning did not complete')
                return
            if time.monotonic() >= deadline:
                raise RuntimeError('Private provisioning confirmation timed out')
            time.sleep(0.05)
    finally:
        attached.close()
