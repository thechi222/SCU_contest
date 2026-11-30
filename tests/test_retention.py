"""上傳檔與成果的保存期限:結束超過 FILE_RETENTION_DAYS 天自動清除。"""

import os
from datetime import timedelta

import pytest
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.utils import timezone

from core import retention, scheduling
from core.models import Artifact, Event, Job

pytestmark = pytest.mark.django_db


def finished(job, days_ago, status=Job.Status.COMPLETED):
    job.status = status
    job.completed_at = timezone.now() - timedelta(days=days_ago)
    job.save(update_fields=["status", "completed_at"])
    artifact = Artifact(job=job, name="transcript.txt", media_type="text/plain", size=5)
    artifact.file.save("transcript.txt", ContentFile(b"hello"), save=True)
    return artifact


def test_files_older_than_retention_are_removed_and_logged(settings, user, make_job):
    settings.FILE_RETENTION_DAYS = 30
    job = make_job(user)
    artifact = finished(job, days_ago=31)
    input_path, artifact_path = job.input_file.path, artifact.file.path

    removed = retention.purge_expired_files()

    job.refresh_from_db()
    assert removed == 2
    assert not job.input_file and not Artifact.objects.filter(job=job).exists()
    assert not os.path.exists(input_path) and not os.path.exists(artifact_path)
    assert job.status == Job.Status.COMPLETED                     # 工作紀錄保留
    event = Event.objects.get(kind="retention")
    assert event.user == user and "30 天" in event.message and "2 個檔案" in event.message


def test_recent_and_unfinished_jobs_keep_their_files(settings, user, make_job):
    settings.FILE_RETENTION_DAYS = 30
    recent = make_job(user, filename="recent.wav")
    finished(recent, days_ago=5)
    waiting = make_job(user, filename="waiting.wav")
    Job.objects.filter(pk=waiting.pk).update(created_at=timezone.now() - timedelta(days=60))

    assert retention.purge_expired_files() == 0
    recent.refresh_from_db()
    waiting.refresh_from_db()
    assert recent.input_file and Artifact.objects.filter(job=recent).exists()
    assert waiting.input_file


def test_purge_is_idempotent_and_failed_jobs_count_too(settings, user, make_job):
    settings.FILE_RETENTION_DAYS = 30
    finished(make_job(user), days_ago=40, status=Job.Status.FAILED)

    assert retention.purge_expired_files() == 2
    assert retention.purge_expired_files() == 0
    assert Event.objects.filter(kind="retention").count() == 1


def test_purged_job_cannot_be_downloaded_or_retried(client, settings, user, make_job):
    settings.FILE_RETENTION_DAYS = 30
    job = make_job(user)
    finished(job, days_ago=31, status=Job.Status.FAILED)
    retention.purge_expired_files()
    client.force_login(user)

    download = client.get(f"/api/jobs/{job.id}/input")
    retry = client.post(f"/api/jobs/{job.id}/retry")

    assert download.status_code == 404 and "保存期限" in download.json()["detail"]
    assert retry.status_code == 409 and retry.json()["code"] == "JOB_NOT_RETRYABLE"


def test_scheduler_and_command_run_the_purge(settings, user, make_job, monkeypatch):
    settings.FILE_RETENTION_DAYS = 30
    finished(make_job(user), days_ago=31)
    monkeypatch.setattr(scheduling, "_last_purge", None)

    assert scheduling.sweep()["purged_files"] == 2

    finished(make_job(user, filename="second.wav"), days_ago=31)
    call_command("purge_files")
    assert not Job.objects.exclude(input_file="").exists()
