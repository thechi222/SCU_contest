"""管理者核准任務與設備隔離的測試(README §4.5、§4.12)。"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core import services
from core.models import Event, Job, Node

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin(make_user):
    return make_user(student_id="ADMIN001", role="staff", name="管理員", is_staff=True)


def upload(client, count=2):
    files = [SimpleUploadedFile(f"sample-{index}.wav", b"x" * 32) for index in range(count)]
    response = client.post("/api/batches", {"kind": "asr", "name": "期末錄音", "files": files})
    assert response.status_code == 201
    return response.json()


def test_upload_waits_for_admin_approval(client, user, node):
    client.force_login(user)

    batch = upload(client)

    assert {job["status"] for job in batch["jobs"]} == {"review"}
    assert services.claim_job(node) is None


def test_admin_uploads_skip_review(client, admin):
    client.force_login(admin)

    batch = upload(client, count=1)

    assert batch["jobs"][0]["status"] == "queued"


def test_overview_lists_batches_waiting_for_approval(client, user, admin):
    client.force_login(user)
    batch = upload(client, count=2)
    client.force_login(admin)

    body = client.get("/api/admin/overview").json()

    assert body["summary"]["jobs_review"] == 2
    pending = body["pending_batches"]
    assert [row["id"] for row in pending] == [batch["id"]]
    assert pending[0]["files"] == 2 and pending[0]["user"] == user.student_id


def test_approved_batch_enters_dispatch_queue(client, user, admin, node):
    client.force_login(user)
    batch = upload(client, count=1)
    client.force_login(admin)

    response = client.post(f"/api/admin/batches/{batch['id']}/approve", {}, content_type="application/json")

    assert response.status_code == 200
    assert response.json()["jobs"][0]["status"] == "queued"
    assert services.claim_job(node).job.batch_id.hex == batch["id"].replace("-", "")
    assert Event.objects.filter(kind="review", user=user, message__contains="核准").exists()


def test_rejected_batch_shows_reason_and_cannot_be_retried(client, user, admin):
    client.force_login(user)
    batch = upload(client, count=1)
    client.force_login(admin)

    response = client.post(
        f"/api/admin/batches/{batch['id']}/reject", {"note": "非課程或研究用途"},
        content_type="application/json",
    )

    job = response.json()["jobs"][0]
    assert job["status"] == "rejected" and "非課程或研究用途" in job["error"]
    client.force_login(user)
    retry = client.post(f"/api/jobs/{job['id']}/retry")
    assert retry.status_code == 409 and retry.json()["code"] == "JOB_NOT_RETRYABLE"


def test_batch_can_only_be_reviewed_once(client, user, admin):
    client.force_login(user)
    batch = upload(client, count=1)
    client.force_login(admin)
    client.post(f"/api/admin/batches/{batch['id']}/approve", {}, content_type="application/json")

    again = client.post(f"/api/admin/batches/{batch['id']}/reject", {}, content_type="application/json")

    assert again.status_code == 409 and again.json()["code"] == "BATCH_NOT_PENDING"


def test_students_cannot_review_batches(client, user):
    client.force_login(user)
    batch = upload(client, count=1)

    response = client.post(f"/api/admin/batches/{batch['id']}/approve", {}, content_type="application/json")

    assert response.status_code == 403 and response.json()["code"] == "PERMISSION_DENIED"
    assert Job.objects.get().status == Job.Status.REVIEW


def test_job_cancelled_before_approval_returns_to_review_on_retry(client, user):
    client.force_login(user)
    job = upload(client, count=1)["jobs"][0]

    assert client.post(f"/api/jobs/{job['id']}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/jobs/{job['id']}/retry").json()["status"] == "review"


def test_admin_releases_quarantined_node_after_review(client, admin, make_node, user, make_job, expire_lease):
    node = make_node()
    make_job(user)
    expire_lease(services.claim_job(node))
    services.expire_leases()
    client.force_login(admin)

    listed = client.get("/api/admin/overview").json()
    assert listed["summary"]["nodes_quarantined"] == 1
    assert listed["nodes"][0]["quarantined"] is True and listed["nodes"][0]["quarantine_reason"]

    response = client.patch(f"/api/nodes/{node.id}", {"quarantined": False}, content_type="application/json")

    assert response.status_code == 200
    assert response.json()["quarantined"] is False and response.json()["quarantine_reason"] == ""
    assert Event.objects.filter(node=node, message__contains="解除隔離").exists()


def test_admin_cannot_set_quarantine_by_hand(client, admin, node):
    client.force_login(admin)

    response = client.patch(f"/api/nodes/{node.id}", {"quarantined": True}, content_type="application/json")

    assert response.status_code == 400 and response.json()["code"] == "VALIDATION_ERROR"
    node.refresh_from_db()
    assert node.quarantined is False


def test_heartbeat_of_quarantined_node_reports_no_sharing(client, make_node):
    node = make_node(token="quarantined-token", quarantined=True, quarantine_reason="失聯")

    response = client.post(
        "/api/agent/heartbeat", {"local_enabled": True}, content_type="application/json",
        headers={"Authorization": "Bearer quarantined-token"},
    )

    assert response.json()["sharing"] is False
    assert Node.objects.get(pk=node.pk).quarantined is True
