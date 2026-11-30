"""CPU 任務的平台端測試(README §1.2、§4.5):不使用 GPU 的流程驗證任務 sum。"""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core import services
from core.models import Job, Node
from core.profiles import PROFILES

pytestmark = pytest.mark.django_db

CPU_CAPABILITY = {"sum": {"profile": PROFILES["sum"], "cpu_verified": True}}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def cpu_node(make_node):
    node = make_node(token="cpu-only-node", kinds=())
    node.capabilities = CPU_CAPABILITY
    node.save(update_fields=["capabilities"])
    return node


def test_cpu_node_takes_cpu_jobs_but_not_gpu_jobs(cpu_node, user, make_job):
    make_job(user, kind="asr", filename="voice.wav")
    make_job(user, kind="sum", filename="numbers.txt")

    attempt = services.claim_job(cpu_node)

    assert attempt.job.kind == "sum"
    assert services.claim_job(cpu_node) is None


def test_gpu_job_is_not_given_to_a_cpu_only_capability(make_node, user, make_job):
    make_job(user, kind="asr")
    node = make_node(token="fake-gpu-node", kinds=())
    node.capabilities = {"asr": {"profile": PROFILES["asr"], "cpu_verified": True, "peak_vram_mb": 1}}
    node.save(update_fields=["capabilities"])

    assert services.claim_job(node) is None


def test_cpu_stage_marks_job_running(cpu_node, user, make_job):
    job = make_job(user, kind="sum", filename="numbers.txt")
    attempt = services.claim_job(cpu_node)

    assert services.renew_lease(cpu_node, attempt.id, "CPU 運算中", None) is True

    job.refresh_from_db()
    assert job.status == Job.Status.RUNNING and job.stage == "CPU 運算中"


def test_cpu_job_completes_without_gpu_evidence(cpu_node, user, make_job):
    job = make_job(user, kind="sum", filename="numbers.txt")
    attempt = services.claim_job(cpu_node)

    services.complete_attempt(cpu_node, attempt.id, [], {"profile": PROFILES["sum"], "cpu_verified": True})

    attempt.refresh_from_db()
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED
    assert attempt.gpu_verified is False


def test_cpu_only_device_can_pair_and_report_cpu_capability(client, make_user):
    admin = make_user(student_id="ADMIN001", role="staff", is_staff=True)
    client.force_login(admin)
    code = client.post("/api/pairing-codes").json()["code"]
    client.logout()

    response = client.post("/api/agent/pair", {
        "code": code, "name": "團隊筆電", "gpu_uuid": "CPU-0123abcd", "gpu_name": "CPU x86_64",
        "memory_mb": 16384, "capabilities": CPU_CAPABILITY, "environment": {"driver": "cpu"},
    }, content_type="application/json")

    assert response.status_code == 200
    token = response.json()["token"]
    beat = client.post("/api/agent/heartbeat", {"local_enabled": True, "capabilities": CPU_CAPABILITY},
                       content_type="application/json", headers=bearer(token))
    assert beat.status_code == 200
    assert Node.objects.get(gpu_uuid="CPU-0123abcd").capabilities == CPU_CAPABILITY


@pytest.mark.parametrize("capability", [
    {"sum": {"profile": PROFILES["sum"], "cpu_verified": False}},
    {"sum": {"profile": "cpu-sum-v0", "cpu_verified": True}},
    {"sum": {"profile": PROFILES["sum"], "cuda_verified": True, "peak_vram_mb": 1}},
    {"asr": {"profile": PROFILES["asr"], "cpu_verified": True}},
])
def test_unverified_capabilities_are_rejected(client, make_node, capability):
    make_node(token="checked-node")

    response = client.post("/api/agent/heartbeat", {"local_enabled": True, "capabilities": capability},
                           content_type="application/json", headers=bearer("checked-node"))

    assert response.status_code == 400 and response.json()["code"] == "VALIDATION_ERROR"


def test_agent_runs_cpu_job_end_to_end(client, cpu_node, user, make_job):
    job = make_job(user, kind="sum", filename="numbers.txt")
    assignment = client.post("/api/agent/claim", headers=bearer("cpu-only-node")).json()["assignment"]
    assert assignment["kind"] == "sum"

    response = client.post(
        f"/api/agent/attempts/{assignment['attempt_id']}/complete",
        {
            "files": [
                SimpleUploadedFile("result.json", json.dumps({"count": 1024, "sum": 523776}).encode()),
                SimpleUploadedFile("execution-summary.txt", "總和:523,776".encode()),
                SimpleUploadedFile("metadata.json", b"{}"),
            ],
            "metrics": json.dumps({"profile": PROFILES["sum"], "cpu_verified": True, "cpu_seconds": 0.001}),
        },
        headers=bearer("cpu-only-node"),
    )

    assert response.status_code == 200
    job.refresh_from_db()
    assert job.status == Job.Status.COMPLETED
    assert sorted(job.artifacts.values_list("name", flat=True)) == [
        "execution-summary.txt", "metadata.json", "result.json",
    ]
