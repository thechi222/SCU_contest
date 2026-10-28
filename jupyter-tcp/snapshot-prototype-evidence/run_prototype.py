"""Only creates, execs and finally stops new exact-labelled diagnostic containers.
Never pulls/builds images, mounts host data, changes production, or extracts tar.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "outputs/GPU_RENT_JUPYTER_TCP"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE))
import docker
from docker.types import LogConfig
from gpu_hosts.jupyter_profile import seccomp_text
from gpu_hosts.jupyter_executor import WORKSPACE_OPTIONS
from gpu_hosts.workspace_store import validated_files, export_zip

IMAGE = "sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd"
RUN = "snapshot-prototype-" + uuid.uuid4().hex
RUN_DIR = HERE / RUN
RUN_DIR.mkdir()
LABELS = {"snapshot-prototype.run": RUN, "snapshot-prototype.scope": "network-none-fixed-helper"}
HELPER = (HERE / "fixed_helper.py").read_text(encoding="utf-8")
CLIENT = docker.from_env(timeout=12)
CREATED = []
RESULT = {"run": RUN, "status": "BLOCKED", "containers": [], "cases": {}, "commands": [], "source_sha256": {}}
for path in [HERE / "fixed_helper.py", Path(__file__), SOURCE / "gpu_hosts/workspace_store.py",
             SOURCE / "gpu_hosts/jupyter_executor.py", SOURCE / "docker/security/seccomp.json",
             SOURCE / "docker/jupyter-cpu/approved-profile.json"]:
    RESULT["source_sha256"][str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()


def persist():
    (RUN_DIR / "evidence.json").write_text(json.dumps(RESULT, indent=2), encoding="utf-8")


def info(container):
    container.reload()
    attrs = container.attrs
    return {"id": container.id, "name": attrs["Name"], "image": attrs["Image"],
            "Config": attrs["Config"], "HostConfig": attrs["HostConfig"],
            "Mounts": attrs["Mounts"], "State": attrs["State"], "NetworkSettings": attrs["NetworkSettings"]}


def own(container):
    container.reload()
    if (container.id not in [c.id for c in CREATED] or len(container.id) != 64
            or any(container.attrs["Config"]["Labels"].get(k) != v for k, v in LABELS.items())
            or not container.name.startswith(RUN)):
        raise RuntimeError("refusing action: full container identity/labels mismatch")


def stop(container, reason):
    own(container)
    if container.attrs["State"].get("Running"):
        container.stop(timeout=2)
    container.reload()
    state = container.attrs["State"]
    if state.get("Running") or state.get("Paused") or state.get("Restarting") or state.get("Pid"):
        raise RuntimeError("owned diagnostic container did not terminate")
    RESULT.setdefault("stops", []).append({"id": container.id, "reason": reason, "state": state})
    persist()


WORKER = """import os,time,struct
open('/workspace/sentinel.bin','wb').write(bytes(range(256))*16+b'fixed-tmpfs-sentinel')
f=open('/workspace/counter','w+b',buffering=0)
n=0
while True:
 n+=1;f.seek(0);f.write(struct.pack('>Q',n));time.sleep(0.005)
"""

TIMER_SETUP = """import ctypes,signal
class Event(ctypes.Structure):
 _fields_=[('value',ctypes.c_void_p),('signo',ctypes.c_int),('notify',ctypes.c_int),('padding',ctypes.c_byte*48)]
class TS(ctypes.Structure):
 _fields_=[('sec',ctypes.c_long),('nsec',ctypes.c_long)]
class Spec(ctypes.Structure):
 _fields_=[('interval',TS),('value',TS)]
lib=ctypes.CDLL(None,use_errno=True)
lib.timer_create.argtypes=[ctypes.c_int,ctypes.POINTER(Event),ctypes.POINTER(ctypes.c_void_p)]
lib.timer_settime.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.POINTER(Spec),ctypes.c_void_p]
event=Event();event.signo=signal.SIGCONT;event.notify=0;timer=ctypes.c_void_p()
assert lib.timer_create(1,ctypes.byref(event),ctypes.byref(timer))==0,ctypes.get_errno()
spec=Spec(TS(0,250000000),TS(1,0))
assert lib.timer_settime(timer,0,ctypes.byref(spec),None)==0,ctypes.get_errno()
"""


def create(suffix, health=False, program=WORKER):
    if CLIENT.images.get(IMAGE).id != IMAGE:
        raise RuntimeError("exact existing image unavailable")
    kwargs = dict(image=IMAGE, name=RUN + "-" + suffix, labels=LABELS,
        entrypoint=["python", "-I", "-c", program], command=[], user="65532:65532",
        working_dir="/workspace", network_mode="none", read_only=True, privileged=False,
        cap_drop=["ALL"], security_opt=["no-new-privileges=true", "seccomp=" + seccomp_text()],
        nano_cpus=1_000_000_000, mem_limit=1_073_741_824, memswap_limit=1_073_741_824,
        pids_limit=128, runtime="runc", init=True, auto_remove=False,
        restart_policy={"Name": "no"}, tmpfs={"/workspace": WORKSPACE_OPTIONS},
        log_config=LogConfig(type="json-file", config={"max-size":"1m", "max-file":"2"}))
    if health:
        healthcode = "import os,time;open('/workspace/health-events','ab').write((str(os.getpid())+'\\n').encode());time.sleep(0.2)"
        kwargs["healthcheck"] = {"test":["CMD", "python", "-I", "-c", healthcode],
                               "interval":1_000_000_000, "timeout":2_000_000_000,
                               "retries":1, "start_period":1_000_000_000}
    else:
        kwargs["healthcheck"] = {"test":["NONE"]}
    container = CLIENT.containers.create(**kwargs)
    CREATED.append(container)
    RESULT["containers"].append(info(container))
    persist()
    attrs = container.attrs
    host = attrs["HostConfig"]
    assert attrs["Image"] == IMAGE and attrs["Config"]["User"] == "65532:65532"
    assert host["NetworkMode"] == "none" and not host["PortBindings"] and not host["Binds"]
    assert host["ReadonlyRootfs"] and not host["Privileged"] and host["CapDrop"] == ["ALL"]
    assert host["NanoCpus"] == 1_000_000_000 and host["Memory"] == host["MemorySwap"] == 1_073_741_824
    assert host["PidsLimit"] == 128 and host["Init"] and host["Runtime"] == "runc" and not host["PidMode"]
    assert host["Tmpfs"] == {"/workspace": WORKSPACE_OPTIONS}
    assert "no-new-privileges=true" in host["SecurityOpt"] and "seccomp=" + seccomp_text() in host["SecurityOpt"]
    container.start()
    time.sleep(0.2)
    return container


def run_fixed(container, code, name):
    own(container)
    RESULT["commands"].append({"case":name, "container":container.id, "argv":["python", "-I", "-c", code]})
    result = container.exec_run(["python", "-I", "-c", code], user="65532:65532", demux=True)
    out, err = result.output
    (RUN_DIR / (name + ".stdout")).write_bytes(out or b"")
    (RUN_DIR / (name + ".stderr")).write_bytes(err or b"")
    if result.exit_code:
        raise RuntimeError(f"fixed diagnostic command {name} exited {result.exit_code}: {(err or b'')[:1000]!r}")
    return out or b""


def counter(container, name):
    raw = run_fixed(container, "import struct;print(struct.unpack('>Q',open('/workspace/counter','rb').read(8))[0])", name)
    return int(raw)


def snapshot(container, name, *, fault="none", hold=.35, bound=64 * 1024 * 1024,
             inode_bound=8192, cancel_signal=None, inject=False):
    own(container)
    program = HELPER.replace('FAULT = "none"', f'FAULT = "{fault}"').replace("HOLD = 0.35", f"HOLD = {hold}")
    program = program.replace("MAX_DATA = 64 * 1024 * 1024", f"MAX_DATA = {bound}")
    program = program.replace("MAX_ENTRIES = 8192", f"MAX_ENTRIES = {inode_bound}")
    (RUN_DIR / (name + ".helper.py")).write_text(program, encoding="utf-8")
    RESULT["commands"].append({"case":name,"container":container.id,"argv":["python", "-I", "-c", program],
        "helper_sha256":hashlib.sha256(program.encode()).hexdigest()})
    eid = CLIENT.api.exec_create(container.id, ["python", "-I", "-c", program],
                                 user="65532:65532", stdout=True, stderr=True)["Id"]
    events = queue.Queue()
    state = {"stdout":bytearray(), "stderr":bytearray(), "error":None}
    def consume():
        try:
            for out, err in CLIENT.api.exec_start(eid, stream=True, demux=True):
                if out:
                    state["stdout"].extend(out)
                if err:
                    state["stderr"].extend(err)
                    events.put(bytes(err))
                if len(state["stdout"]) > 80 * 1024 * 1024 or len(state["stderr"]) > 1024 * 1024:
                    raise ValueError("Host response bound exceeded")
        except BaseException as error:
            state["error"] = repr(error)
        finally:
            events.put(None)
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    transcript = b""
    acted = False
    limit = time.monotonic() + 12
    while thread.is_alive():
        if time.monotonic() > limit:
            stop(container, "Host deadline after helper timeout")
            break
        try:
            chunk = events.get(timeout=.1)
        except queue.Empty:
            continue
        if chunk is not None:
            transcript += chunk
        if (cancel_signal or inject) and not acted:
            for line in transcript.splitlines():
                try:
                    row = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if row.get("event") == "frozen":
                    pid, start = row["pid"], row["start"]
                    if cancel_signal:
                        code = ("import os,signal;pid=" + str(pid) + ";start=" + str(start) +
                            ";raw=open('/proc/%d/stat'%pid).read();assert int(raw[raw.rfind(')')+2:].split()[19])==start;"
                            "fd=os.pidfd_open(pid,0);signal.pidfd_send_signal(fd," + str(cancel_signal) + ",None,0);os.close(fd)")
                        run_fixed(container, code, name + "-signal")
                    if inject:
                        run_fixed(container, "import os;open('/workspace/late-exec','wb').write(b'new exec after stable freeze');print(os.getpid())", name + "-late-exec")
                    acted = True
                    break
    thread.join(timeout=3)
    raw, stderr = bytes(state["stdout"]), bytes(state["stderr"])
    (RUN_DIR / (name + ".tar")).write_bytes(raw)
    (RUN_DIR / (name + ".stderr")).write_bytes(stderr)
    details = CLIENT.api.exec_inspect(eid)
    rows = []
    for line in stderr.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    case = {"exit_code": details.get("ExitCode"), "exec_running": details.get("Running"),
        "stdout_bytes":len(raw), "stdout_sha256":hashlib.sha256(raw).hexdigest(), "events":rows,
        "stream_error":state["error"], "host_action_taken":acted}
    RESULT["cases"][name] = case
    persist()
    return raw, case


def resumed_proof(container, case_name):
    a = counter(container, case_name + "-counter1")
    time.sleep(.08)
    b = counter(container, case_name + "-counter2")
    RESULT["cases"][case_name]["worker_after"] = [a,b]
    RESULT["cases"][case_name]["worker_resumed"] = b > a
    persist()
    assert b > a


def main():
    try:
        RESULT["engine"] = CLIENT.version()
        base = create("baseline")
        RESULT["cases"]["security-probe"] = json.loads(run_fixed(base,
            "import os,json;print(json.dumps({'uid':os.getuid(),'gid':os.getgid(),'status':open('/proc/self/status').read(),'mountinfo':open('/proc/self/mountinfo').read(),'pid1exe':os.readlink('/proc/1/exe'),'pid1cmdline':repr(open('/proc/1/cmdline','rb').read())}))", "security-probe"))
        raw, case = snapshot(base, "roundtrip")
        assert case["exit_code"] == 0 and not case["stream_error"]
        accepted = dict(validated_files(raw))
        sentinel = bytes(range(256))*16+b"fixed-tmpfs-sentinel"
        assert accepted["sentinel.bin"] == sentinel and len(accepted["counter"]) == 8
        zipped = export_zip(raw)
        (RUN_DIR / "roundtrip.zip").write_bytes(zipped)
        with zipfile.ZipFile(io.BytesIO(zipped)) as z:
            assert {name:z.read(name) for name in z.namelist()} == accepted
        case.update(status="PASS", validator="original validated_files/export_zip, no extraction",
            zip_bytes=len(zipped), zip_sha256=hashlib.sha256(zipped).hexdigest(),
            sentinel_sha256=hashlib.sha256(sentinel).hexdigest(), contents_identical=True)
        resumed_proof(base, "roundtrip")

        for name, setup, teardown in [
            ("symlink-rejected", "import os;os.symlink('/etc/passwd','/workspace/link')", "import os;os.unlink('/workspace/link')"),
            ("fifo-rejected", "import os;os.mkfifo('/workspace/fifo')", "import os;os.unlink('/workspace/fifo')"),
            ("hardlink-rejected", "import os;os.link('/workspace/sentinel.bin','/workspace/hard')", "import os;os.unlink('/workspace/hard')"),
            ("unsafe-name-rejected", "open('/workspace/colon:name','wb').write(b'x')", "import os;os.unlink('/workspace/colon:name')"),
            ("sparse-over-limit-rejected", "f=open('/workspace/huge','wb');f.truncate(67108865);f.close()", "import os;os.unlink('/workspace/huge')")]:
            run_fixed(base, setup, name + "-setup")
            raw, row = snapshot(base, name)
            assert row["exit_code"] != 0 and not raw and any(e.get("event") == "resumed" and not e["failed"] for e in row["events"])
            row["status"] = "PASS"
            resumed_proof(base, name)
            run_fixed(base, teardown, name + "-cleanup")

        raw, row = snapshot(base, "inode-budget-rejected", inode_bound=2)
        assert row["exit_code"] != 0 and not raw
        row["status"] = "PASS: fixed reduced helper budget; physical quota checked separately"
        resumed_proof(base, "inode-budget-rejected")
        quota = json.loads(run_fixed(base,
            "import os,json,errno\ncreated=0\ntry:\n for n in range(8193):\n  fd=os.open('/workspace/quota-%04d'%n,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd);created+=1\nexcept OSError as e:\n print(json.dumps({'created':created,'errno':e.errno,'enospc':e.errno==errno.ENOSPC}))", "physical-inode-quota"))
        assert quota["enospc"] and quota["created"] == 8189
        RESULT["cases"]["physical-inode-quota"] = {"status":"PASS", **quota}
        run_fixed(base, "import os\nfor n in range(8189):os.unlink('/workspace/quota-%04d'%n)", "physical-inode-quota-cleanup")
        raw, row = snapshot(base, "injected-failure", fault="raise_after_freeze")
        assert row["exit_code"] != 0 and not raw
        row["status"] = "PASS"
        resumed_proof(base, "injected-failure")
        raw, row = snapshot(base, "cancel-term", hold=2, cancel_signal=15)
        assert row["exit_code"] != 0 and not raw and row["host_action_taken"]
        row["status"] = "PASS"
        resumed_proof(base, "cancel-term")

        raw, row = snapshot(base, "late-exec-breaks-freeze", hold=1, inject=True)
        assert row["exit_code"] == 0 and b"late-exec" in raw
        row["status"] = "FAIL: fixed-point scan is not closed to later Docker exec"
        resumed_proof(base, "late-exec-breaks-freeze")

        raw, row = snapshot(base, "helper-sigkill", hold=2, cancel_signal=9)
        assert row["exit_code"] == 137 and not raw
        states = json.loads(run_fixed(base,
            "import os,json;out=[]\nfor name in os.listdir('/proc'):\n if name.isdigit():\n  try: raw=open('/proc/'+name+'/stat').read();out.append({'pid':int(name),'state':raw[raw.rfind(')')+2:].split()[0]})\n  except FileNotFoundError:pass\nprint(json.dumps(out))", "helper-sigkill-inspect"))
        row.update(status="FAIL: SIGKILL skips finally; Host must stop exact container", states_after_kill=states)
        assert any(item["state"] == "T" for item in states)
        stop(base, "SIGKILL recovery fail-closed: stopped only exact owned diagnostic container")

        health = create("healthcheck", health=True)
        raw, row = snapshot(health, "healthcheck-breaks-freeze", hold=2.3)
        row["status"] = "OBSERVED: inspect frozen vs hold inventory and health-events manifest; no adversarial guarantee"
        if row["exit_code"] == 0:
            rows = dict(validated_files(raw))
            row["health_events"] = rows.get("health-events", b"").decode()
            resumed_proof(health, "healthcheck-breaks-freeze")
        timer_container = create("self-continue-timer", program=TIMER_SETUP + WORKER)
        raw, row = snapshot(timer_container, "timer-sigcont-breaks-freeze", hold=1.5)
        holds = [event for event in row["events"] if event.get("event") == "hold"]
        assert row["exit_code"] == 0 and holds and not holds[0]["equal"]
        row["status"] = "FAIL: pre-armed same-UID SIGCONT timer resumes a frozen worker without any new exec"
        resumed_proof(timer_container, "timer-sigcont-breaks-freeze")
        timeout_container = create("timeout")
        raw, row = snapshot(timeout_container, "helper-sigstop-host-timeout", hold=2, cancel_signal=19)
        assert row["host_action_taken"] and not raw and not row["exec_running"]
        row["status"] = "PASS: uncatchable helper stop reached Host deadline; exact owned container stopped"
        persist()
    except BaseException as error:
        RESULT["exception"] = {"type":type(error).__name__,"message":str(error)}
        raise
    finally:
        for container in CREATED:
            try:
                stop(container, "finally retained diagnostic container")
            except BaseException as error:
                RESULT.setdefault("cleanup_errors", []).append({"id":container.id,"error":repr(error)})
        CLIENT.close()
        persist()
        print(json.dumps({"status":RESULT["status"],"evidence":str(RUN_DIR/"evidence.json"),"cases":{k:v.get("status") for k,v in RESULT["cases"].items()}}))


if __name__ == "__main__":
    main()
