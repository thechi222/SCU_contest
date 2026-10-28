"""Read only exact retained diagnostic IDs in this prototype's evidence files."""
import hashlib
import json
from pathlib import Path
import docker

root = Path(__file__).resolve().parent
client = docker.from_env(timeout=12)
result = {"status":"PASS", "containers":[], "source_unchanged":{}, "failures":[]}
try:
    for evidence in sorted(root.glob("snapshot-prototype-*/evidence.json")):
        data = json.loads(evidence.read_text())
        for row in data.get("containers", []):
            container = client.containers.get(row["id"])
            assert container.id == row["id"] and len(container.id) == 64
            labels = container.attrs["Config"]["Labels"]
            assert labels.get("snapshot-prototype.run") == data["run"]
            state = container.attrs["State"]
            ok = state["Status"] == "exited" and not any(state.get(k) for k in ("Running", "Paused", "Restarting", "Pid"))
            result["containers"].append({"id":container.id, "name":container.name, "run":data["run"],
                                         "terminated":ok, "state":state})
            if not ok:
                result["failures"].append(container.id)
        for name, expected in data.get("source_sha256", {}).items():
            if "outputs" in Path(name).parts:
                actual = hashlib.sha256(Path(name).read_bytes()).hexdigest()
                result["source_unchanged"][name] = {"sha256":actual,"matches":actual == expected}
                assert actual == expected
    assert not result["failures"]
finally:
    client.close()
    (root / "retained-final-inspection.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({"status":result["status"], "retained_containers":len(result["containers"]),
                      "all_terminated":not result["failures"], "source_checks":len(result["source_unchanged"])}))
