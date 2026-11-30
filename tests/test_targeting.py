"""使用者指定設備的測試(README §4.2、§4.5):指定的批次只派給該設備。"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core import services
from core.models import Batch, Job, Node

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def no_review(settings):
    settings.JOB_REQUIRE_APPROVAL = False


def upload(client, node=None, kind="asr"):
    payload = {"kind": kind, "name": "指定設備", "files": [SimpleUploadedFile("a.wav", b"x" * 32)]}
    if node is not None:
        payload["node"] = str(node)
    return client.post("/api/batches", payload)


def test_upload_can_target_a_device(client, user, make_node):
    target = make_node(token="target-node")
    client.force_login(user)

    response = upload(client, node=target.id)

    assert response.status_code == 201
    body = response.json()
    assert body["node_id"] == str(target.id) and body["node_name"] == target.name
    assert Batch.objects.get().node == target


def test_upload_without_target_is_unassigned(client, user):
    client.force_login(user)

    body = upload(client).json()

    assert body["node_id"] is None and body["node_name"] is None


def test_targeted_job_goes_only_to_that_device(client, user, make_node):
    target, other = make_node(token="target-node"), make_node(token="other-node")
    client.force_login(user)
    upload(client, node=target.id)

    assert services.claim_job(other) is None
    attempt = services.claim_job(target)
    assert attempt is not None and attempt.node == target


def test_other_devices_still_take_unassigned_jobs(client, user, make_node):
    target, other = make_node(token="target-node"), make_node(token="other-node")
    client.force_login(user)
    upload(client, node=target.id)
    upload(client)

    attempt = services.claim_job(other)

    assert attempt is not None and attempt.job.batch.node is None


def test_job_for_a_revoked_device_falls_back_to_others(client, user, make_node):
    target, other = make_node(token="target-node"), make_node(token="other-node")
    client.force_login(user)
    upload(client, node=target.id)
    Node.objects.filter(pk=target.pk).update(revoked=True)

    attempt = services.claim_job(other)

    assert attempt is not None and attempt.node == other


@pytest.mark.parametrize("problem", ["unknown", "revoked", "untested"])
def test_upload_rejects_unusable_target(client, user, make_node, problem):
    import uuid
    if problem == "unknown":
        node_id = uuid.uuid4()
    elif problem == "revoked":
        node_id = make_node(token="revoked-node", revoked=True).id
    else:
        node_id = make_node(token="no-asr-node", kinds=("upscale",)).id
    client.force_login(user)

    response = upload(client, node=node_id)

    assert response.status_code == 400 and response.json()["code"] == "VALIDATION_ERROR"
    assert not Job.objects.exists()
