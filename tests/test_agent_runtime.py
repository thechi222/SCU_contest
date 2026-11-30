"""Agent 端容器識別的測試:平台以含連字號的 UUID 字串傳遞識別碼(README §4.2)。

不需要 GPU 或 Docker:以假的 docker 指令記錄呼叫內容。
"""

import sys
import types
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for missing in ("pynvml", "psutil"):   # 測試環境沒有 GPU 相關套件時以空模組代替
    if missing not in sys.modules:
        try:
            __import__(missing)
        except ImportError:
            sys.modules[missing] = types.ModuleType(missing)

from agent import runtime  # noqa: E402


@pytest.fixture
def docker_calls(monkeypatch):
    calls = []

    def fake_docker(args, **kwargs):
        calls.append(args)
        return types.SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr(runtime, "docker", fake_docker)
    return calls


def test_owned_containers_accepts_platform_node_id(docker_calls):
    node_id = uuid.uuid4()

    assert runtime.owned_containers(str(node_id)) == []

    assert f"label=relay-owner={node_id.hex}" in docker_calls[0]


def test_cleanup_accepts_platform_node_id(docker_calls):
    runtime.cleanup_owned(str(uuid.uuid4()))

    assert docker_calls and docker_calls[0][:2] == ["ps", "-a"]


def test_container_name_uses_hex_attempt_id():
    attempt_id = uuid.uuid4()

    assert runtime.container_name(str(attempt_id)) == f"relay-{attempt_id.hex}"


def test_runner_labels_containers_with_the_same_owner_form_used_for_cleanup():
    node_id = uuid.uuid4()

    runner = runtime.Runner("GPU-1", {}, str(node_id))

    assert runner.owner_id == node_id.hex


class FakeDocker:
    """模擬 docker:create/start 成功、容器立即以 exit 0 結束,記錄每次呼叫的參數。"""

    def __init__(self):
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        stdout = '{"Running": false, "ExitCode": 0}' if args[0] == "inspect" else ""
        return types.SimpleNamespace(stdout=stdout, stderr="")

    def created(self):
        return next(call for call in self.calls if call[0] == "create")


def run_profile(tmp_path, monkeypatch, device, metrics):
    fake = FakeDocker()
    monkeypatch.setattr(runtime, "docker", fake)
    job_dir = tmp_path / uuid.uuid4().hex
    (job_dir / "output").mkdir(parents=True)
    (job_dir / "source").write_text("1 2 3", encoding="utf-8")
    (job_dir / "output" / "metrics.json").write_text(__import__("json").dumps(metrics), encoding="utf-8")
    profile = {"profile": "p-v1", "image_id": "sha256:" + "a" * 64, "models": str(tmp_path),
               "manifest_sha256": "m" * 64}
    if device:
        profile["device"] = device
    runner = runtime.Runner("GPU-test", {"k": profile}, str(uuid.uuid4()))
    import threading
    return fake, runner.execute("k", job_dir, threading.Event())


def test_cpu_task_runs_without_gpu(tmp_path, monkeypatch):
    fake, metrics = run_profile(tmp_path, monkeypatch, "cpu", {"profile": "p-v1", "cpu_verified": True})

    assert "--gpus" not in fake.created()
    assert metrics["cpu_verified"] is True


def test_gpu_task_still_gets_its_gpu(tmp_path, monkeypatch):
    fake, metrics = run_profile(tmp_path, monkeypatch, None, {"profile": "p-v1", "cuda_verified": True})

    created = fake.created()
    assert created[created.index("--gpus") + 1] == "device=GPU-test"
    assert metrics["cuda_verified"] is True


@pytest.mark.parametrize(("device", "metrics"), [
    ("cpu", {"profile": "p-v1", "cuda_verified": True}),     # CPU 任務沒有 CPU 執行證據
    (None, {"profile": "p-v1", "cpu_verified": True}),       # GPU 任務不接受 CPU 證據
])
def test_missing_execution_evidence_is_rejected(tmp_path, monkeypatch, device, metrics):
    with pytest.raises(RuntimeError):
        run_profile(tmp_path, monkeypatch, device, metrics)


@pytest.mark.parametrize("bad", ["../../etc", "relay; rm -rf /", ""])
def test_malformed_ids_are_rejected(bad, docker_calls):
    with pytest.raises(ValueError):
        runtime.owned_containers(bad)
    with pytest.raises(ValueError):
        runtime.container_name(bad)
    assert docker_calls == []
