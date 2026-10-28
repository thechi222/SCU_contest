"""Additional private-PID-namespace regression: timer resumes, writes, re-stops.
No Host action or new Docker exec occurs between frozen and hold completion.
"""
import hashlib
import json
from pathlib import Path
import run_prototype as p

RESTOP_WORKER = p.TIMER_SETUP + """import os,time,struct,signal
open('/workspace/sentinel.bin','wb').write(bytes(range(256))*16+b'fixed-tmpfs-sentinel')
f=open('/workspace/counter','w+b',buffering=0);f.write(struct.pack('>Q',0));n=0
def resume_write_restop(signum,frame):
 global n
 n+=1;f.seek(0);f.write(struct.pack('>Q',n));os.kill(os.getpid(),signal.SIGSTOP)
signal.signal(signal.SIGCONT,resume_write_restop)
while True:time.sleep(.05)
"""

try:
    p.RESULT["engine"] = p.CLIENT.version()
    p.RESULT["source_sha256"][str(Path(__file__))] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    (p.RUN_DIR / "run_prototype.executed.py").write_bytes(Path(p.__file__).read_bytes())
    (p.RUN_DIR / "run_timer_restop.executed.py").write_bytes(Path(__file__).read_bytes())
    container = p.create("self-continue-restop", program=RESTOP_WORKER)
    p.RESULT["timer_preflight"] = json.loads(p.run_fixed(container,
        "import os,json;out={}\nfor name in os.listdir('/proc'):\n if name.isdigit():\n  try:\n   data=open('/proc/'+name+'/timers').read()\n   if data:out[name]=data\n  except FileNotFoundError:pass\nprint(json.dumps(out))", "timers-preflight"))
    raw, row = p.snapshot(container, "timer-sigcont-write-restop", hold=1.35)
    holds = [event for event in row["events"] if event.get("event") == "hold"]
    frozen = [event for event in row["events"] if event.get("event") == "frozen"]
    assert row["exit_code"] == 0 and holds and not holds[0]["equal"]
    assert all(proc["state"] == "T" for proc in frozen[0]["processes"])
    assert all(proc["state"] == "T" for proc in holds[0]["processes"])
    assert not row["host_action_taken"]
    row["status"] = "FAIL: same-UID POSIX SIGCONT timer writes between two all-T inventories and re-stops"
    row["validator_accepted"] = bool(dict(p.validated_files(raw)))
    row["no_new_exec_during_hold"] = True
    p.persist()
except BaseException as error:
    p.RESULT["exception"] = {"type":type(error).__name__, "message":str(error)}
    raise
finally:
    for container in p.CREATED:
        p.stop(container, "finally retained timer re-stop diagnostic container")
    p.CLIENT.close()
    p.persist()
    print(json.dumps({"status":p.RESULT["status"], "evidence":str(p.RUN_DIR/"evidence.json"),
                      "cases":{k:v.get("status") for k,v in p.RESULT["cases"].items()}}))
