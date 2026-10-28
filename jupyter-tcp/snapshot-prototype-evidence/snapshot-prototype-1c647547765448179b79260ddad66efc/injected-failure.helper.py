"""Experimental fixed-source helper. No argv, input, tenant controls or host paths.

Normal-path evidence only: same-UID stop cannot establish a security boundary.
Host owns the deadline and must stop its exact container if helper cannot recover.
"""
import hashlib
import io
import json
import os
import signal
import stat
import sys
import tarfile
import time

FAULT = "raise_after_freeze"  # Only Host creates fixed test variants, never tenant input.
HOLD = 0.35
MAX_DATA = 67108864
MAX_ENTRIES = 8192
MAX_ARCHIVE = 80 * 1024 * 1024 - 33
SELF = os.getpid()
STOPPED = {}
DEADLINE = time.monotonic() + 8


def emit(event, **values):
    print(json.dumps(dict(event=event, **values), sort_keys=True), file=sys.stderr, flush=True)


def check_time():
    if time.monotonic() > DEADLINE:
        raise TimeoutError("fixed helper deadline")


def proc(pid):
    raw = open(f"/proc/{pid}/stat").read()
    fields = raw[raw.rfind(")") + 2:].split()
    status = open(f"/proc/{pid}/status").read()
    uid = next(line.split()[1:] for line in status.splitlines() if line.startswith("Uid:"))
    return {"pid": pid, "state": fields[0], "start": int(fields[19]), "uids": list(map(int, uid))}


def inventory():
    result = {}
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in (1, SELF):
            continue
        try:
            item = proc(int(name))
        except (FileNotFoundError, ProcessLookupError):
            continue
        if any(uid != 65532 for uid in item["uids"]):
            raise RuntimeError("unexpected process UID")
        if item["state"] not in ("Z", "X"):
            result[item["pid"]] = item
    return result


def tasks_stopped(pid):
    for tid in os.listdir(f"/proc/{pid}/task"):
        raw = open(f"/proc/{pid}/task/{tid}/stat").read()
        if raw[raw.rfind(")") + 2:].split()[0] not in ("T", "t", "Z", "X"):
            return False
    return True


def freeze():
    # PID 1 is kernel special and must be known init, not a name-only exclusion.
    init_exe = os.readlink("/proc/1/exe")
    init_cmdline = open("/proc/1/cmdline", "rb").read(4096)
    if init_exe != os.path.realpath("/sbin/docker-init") or not init_cmdline.startswith(b"/sbin/docker-init\x00--\x00"):
        raise RuntimeError("PID1 is not expected immutable docker-init")
    emit("identity", pid=SELF, start=proc(SELF)["start"], init=init_exe,
         init_uids=proc(1)["uids"], uid=os.getuid(),
         init_sha256=hashlib.sha256(open("/proc/1/exe", "rb").read()).hexdigest())
    previous = None
    for attempt in range(128):
        check_time()
        current = inventory()
        for pid, item in current.items():
            key = (pid, item["start"])
            if key in STOPPED:
                continue
            try:
                descriptor = os.pidfd_open(pid, 0)
                # If PID recycled before pidfd_open, bind only when stat agrees.
                verified = proc(pid)
                if verified["start"] != item["start"]:
                    os.close(descriptor)
                    continue
                original_stop = verified["state"] in ("T", "t")
                STOPPED[key] = (descriptor, original_stop)
                signal.pidfd_send_signal(descriptor, signal.SIGSTOP, None, 0)
            except ProcessLookupError:
                continue
        time.sleep(0.02)
        after = inventory()
        identity = sorted((pid, row["start"]) for pid, row in after.items())
        stable = all((pid, row["start"]) in STOPPED and tasks_stopped(pid)
                     for pid, row in after.items())
        if stable and identity == previous:
            emit("frozen", pid=SELF, start=proc(SELF)["start"], attempts=attempt + 1,
                 processes=list(after.values()), time_ns=time.monotonic_ns())
            return
        previous = identity if stable else None
    raise RuntimeError("process set did not converge")


class BoundedBuffer(io.BytesIO):
    def write(self, value):
        if self.tell() + len(value) > MAX_ARCHIVE:
            raise ValueError("archive bound exceeded")
        return super().write(value)


def collect():
    root = os.open("/workspace", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    output = BoundedBuffer()
    seen, files, counters = set(), set(), [1, 0]
    manifest = {}
    try:
        with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            top = tarfile.TarInfo("workspace")
            top.type, top.mode = tarfile.DIRTYPE, 0o700
            tar.addfile(top)

            def walk(directory, prefix, depth):
                if depth > 64:
                    raise ValueError("depth limit exceeded")
                for name in sorted(os.listdir(directory)):
                    check_time()
                    relative = prefix + name
                    parts = relative.split("/")
                    if (len(relative) > 100 or "\\" in name or ":" in name
                            or any(ord(char) < 32 for char in name)
                            or any(part in ("", ".", "..") for part in parts)):
                        raise ValueError("unsafe or prototype USTAR path limit")
                    folded = relative.casefold()
                    if folded in seen:
                        raise ValueError("duplicate casefold path")
                    seen.add(folded)
                    counters[0] += 1
                    if counters[0] > MAX_ENTRIES:
                        raise ValueError("inode limit exceeded")
                    before = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    info = tarfile.TarInfo("workspace/" + relative)
                    info.mode = stat.S_IMODE(before.st_mode) & 0o777
                    if stat.S_ISDIR(before.st_mode):
                        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                        try:
                            opened = os.fstat(child)
                            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                                raise ValueError("directory changed")
                            info.type = tarfile.DIRTYPE
                            tar.addfile(info)
                            walk(child, relative + "/", depth + 1)
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(before.st_mode) and before.st_nlink == 1:
                        counters[1] += before.st_size
                        if counters[1] > MAX_DATA:
                            raise ValueError("byte limit exceeded")
                        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                        with os.fdopen(descriptor, "rb") as stream:
                            opened = os.fstat(stream.fileno())
                            signature = lambda value: (value.st_dev, value.st_ino, value.st_mode,
                                value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                            if signature(opened) != signature(before) or not stat.S_ISREG(opened.st_mode):
                                raise ValueError("file changed before open")
                            content = stream.read(before.st_size + 1)
                            if len(content) != before.st_size or signature(os.fstat(stream.fileno())) != signature(before):
                                raise ValueError("file changed while reading")
                            info.size = len(content)
                            tar.addfile(info, io.BytesIO(content))
                            manifest[relative] = {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                    else:
                        raise ValueError("only single-link regular files/directories accepted")
            walk(root, "", 0)
    finally:
        os.close(root)
    return output.getvalue(), manifest, counters


def cancel(signum, frame):
    raise InterruptedError("helper cancellation signal")


signal.signal(signal.SIGTERM, cancel)
signal.signal(signal.SIGINT, cancel)
emit("started", pid=SELF, start=proc(SELF)["start"])
try:
    freeze()
    before_paths = sorted(os.listdir("/workspace"))
    before = open("/workspace/counter", "rb").read() if os.path.isfile("/workspace/counter") else None
    time.sleep(HOLD)
    after = open("/workspace/counter", "rb").read() if os.path.isfile("/workspace/counter") else None
    emit("hold", equal=before == after, before=repr(before), after=repr(after), seconds=HOLD,
         processes=list(inventory().values()), before_paths=before_paths,
         after_paths=sorted(os.listdir("/workspace")))
    if FAULT == "raise_after_freeze":
        raise RuntimeError("fixed diagnostic failure after freeze")
    raw, manifest, counters = collect()
    emit("archive", bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), manifest=manifest,
         inodes=counters[0], data_bytes=counters[1])
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()
except BaseException as error:
    emit("error", type=type(error).__name__, message=str(error))
    raise
finally:
    resumed, failed, preserved = [], [], []
    for (pid, start), (descriptor, original_stop) in STOPPED.items():
        try:
            if original_stop:
                preserved.append([pid, start])
            else:
                signal.pidfd_send_signal(descriptor, signal.SIGCONT, None, 0)
                resumed.append([pid, start])
        except ProcessLookupError:
            pass
        except BaseException as error:
            failed.append([pid, start, repr(error)])
        finally:
            os.close(descriptor)
    emit("resumed", resumed=resumed, preserved=preserved, failed=failed)
