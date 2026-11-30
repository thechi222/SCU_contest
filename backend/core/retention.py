"""上傳檔與成果的保存期限(使用規範:保存一個月,到期自動清除)。

已結束的工作(完成、失敗、取消、未核准)在結束後超過 `settings.FILE_RETENTION_DAYS` 天,
刪除其輸入檔與成果檔;工作與批次紀錄保留,並以事件記錄每批清除了哪些檔案。
排隊中或執行中的工作不受影響。由排程器定期呼叫,可重複執行。
"""

from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from core import services
from core.models import Artifact, Job

FINISHED = Job.FINISHED


def expired_jobs(now=None):
    """結束超過保存期限、且仍留有檔案的工作。未記錄結束時間者以送出時間計算。"""
    cutoff = (now or timezone.now()) - timedelta(days=settings.FILE_RETENTION_DAYS)
    ended_before = Q(completed_at__lt=cutoff) | Q(completed_at__isnull=True, created_at__lt=cutoff)
    has_files = ~Q(input_file="") | Q(artifacts__isnull=False)
    return (
        Job.objects.filter(status__in=FINISHED).filter(ended_before).filter(has_files)
        .select_related("batch", "user").distinct()
    )


def purge_expired_files(now=None) -> int:
    """清除逾期檔案,回傳刪除的檔案數。"""
    removed = 0
    per_batch = defaultdict(int)
    for job in expired_jobs(now):
        count = 0
        if job.input_file:
            job.input_file.delete(save=False)
            job.save(update_fields=["input_file"])
            count += 1
        for artifact in Artifact.objects.filter(job=job):
            artifact.file.delete(save=False)
            artifact.delete()
            count += 1
        if count:
            per_batch[job.batch] += count
            removed += count

    for batch, count in per_batch.items():
        services.record(
            "retention",
            f"「{batch.name}」的上傳檔與成果已超過保存期限({settings.FILE_RETENTION_DAYS} 天),"
            f"已自動清除 {count} 個檔案",
            user=batch.user,
        )
    return removed
