"""派工協定。所有狀態轉換都在交易內完成,並以租約與 attempt 識別避免延遲結果覆蓋新狀態。"""

from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from core.exceptions import ApiError
from core.models import Attempt, Batch, Event, Job, Node, Rental
from core.profiles import capability_verified


def record(kind: str, message: str, *, user=None, node=None, job=None) -> None:
    Event.objects.create(kind=kind, message=message[:300], user=user, node=node, job=job)


def within_schedule(node: Node, now=None) -> bool:
    """節點設定的每日開放時段;未設定時視為全天開放。"""
    if not node.schedule_start or not node.schedule_end:
        return True
    now = now or timezone.now()
    local = now.astimezone(dt_timezone(timedelta(minutes=node.utc_offset_minutes)))
    current = local.strftime("%H:%M")
    if node.schedule_start <= node.schedule_end:
        return node.schedule_start <= current < node.schedule_end
    return current >= node.schedule_start or current < node.schedule_end   # 跨午夜


def node_accepts_work(node: Node) -> bool:
    """是否派「新」工作給這台節點。已在執行的工作不受影響,見 renew_lease。"""
    return bool(
        node.sharing and node.local_enabled and not node.revoked and not node.quarantined
        and within_schedule(node)
    )


def needs_review(user) -> bool:
    """送出的工作是否須先經管理者核准。管理員自己送出的工作免核准。"""
    return bool(settings.JOB_REQUIRE_APPROVAL and not user.is_staff)


def quarantine_node(node: Node, reason: str) -> None:
    """隔離設備:不再派工或租借,直到管理者核對後於管理台解除。"""
    Node.objects.filter(pk=node.pk).update(quarantined=True, quarantine_reason=reason[:200])
    record("node", f"{node.name} 已隔離:{reason}", user=node.owner, node=node)


def end_attempt(attempt: Attempt, outcome: str, error: str = "", *, now=None) -> None:
    attempt.ended_at = now or timezone.now()
    attempt.outcome = outcome
    attempt.error = error[:400]
    attempt.save(update_fields=["ended_at", "outcome", "error"])


def requeue_or_fail(job: Job, reason: str) -> None:
    """Agent 回報失敗(容器已停止並移除)時使用:未達上限則重新排隊,達上限標為失敗。"""
    if job.attempt_count >= settings.MAX_JOB_ATTEMPTS:
        job.status = Job.Status.FAILED
        job.error = reason[:400]
        job.completed_at = timezone.now()
        job.stage = "已結束"
    else:
        job.status = Job.Status.RETRYING
        job.error = reason[:400]
        job.stage = "等待可用設備"
        job.progress = None
    job.save(update_fields=["status", "error", "stage", "progress", "completed_at"])
    record("job", f"{job.filename}:{reason}", user=job.user, job=job)


@transaction.atomic
def claim_job(node: Node) -> Attempt | None:
    """為節點取出一件工作並建立 attempt。節點未開放、已有進行中的 attempt 或無合適工作時回傳 None。"""
    node = Node.objects.select_for_update().get(pk=node.pk)
    if not node_accepts_work(node):
        return None
    if Attempt.objects.filter(node=node, ended_at__isnull=True).exists():
        return None
    if Rental.objects.filter(node=node, status__in=Rental.ON_NODE).exists():
        return None   # 互動式租借期間整台設備由租借者使用(§4.10)

    kinds = [kind for kind in node.capabilities if capability_verified(kind, node.capabilities[kind])]
    if not kinds:
        return None

    over_limit = [
        row["user"]
        for row in Job.objects.filter(status__in=Job.ACTIVE)
        .values("user", "user__max_running")
        .annotate(running=Count("id"))
        if row["running"] >= row["user__max_running"]
    ]

    # 指定設備的批次只派給該設備;指定的設備已撤銷時改由其他設備接手。
    # 篩選會關聯到 Batch,以 of 限定只鎖工作與使用者,避免鎖住整批而讓其他設備無法同時領取同批工作
    job = (
        Job.objects.select_for_update(skip_locked=True, of=("self", "user"))
        .filter(status__in=Job.PENDING, kind__in=kinds)
        .filter(
            Q(batch__node_id__isnull=True) | Q(batch__node_id=node.pk)
            | Q(batch__node_id__in=Node.objects.filter(revoked=True).values("pk"))
        )
        .exclude(user_id__in=over_limit)
        .select_related("user")
        .order_by("user__last_dispatch", "created_at")
        .first()
    )
    if job is None:
        return None

    now = timezone.now()
    attempt = Attempt.objects.create(
        job=job, node=node, lease_until=now + timedelta(seconds=settings.LEASE_SECONDS),
    )
    job.status = Job.Status.LOADING
    job.stage = "下載輸入"
    job.attempt_count += 1
    job.progress = None
    job.save(update_fields=["status", "stage", "attempt_count", "progress"])

    next_turn = (Job.objects.aggregate(top=Max("user__last_dispatch"))["top"] or 0) + 1
    type(job.user).objects.filter(pk=job.user_id).update(last_dispatch=next_turn)
    record("dispatch", f"{job.filename} 派給 {node.name}", user=job.user, node=node, job=job)
    return attempt


@transaction.atomic
def renew_lease(node: Node, attempt_id, stage: str | None, progress: float | None) -> bool:
    """續約成功回傳 True;attempt 已結束(例如使用者取消)時回傳 False,Agent 應立即停止容器。

    設備收回(關閉分享、機台 stop、離開開放時段)只停止派新工作,進行中的工作照常續約,完成後才釋放設備。
    """
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        return False

    attempt.lease_until = timezone.now() + timedelta(seconds=settings.LEASE_SECONDS)
    attempt.save(update_fields=["lease_until"])

    job = attempt.job
    updates = []
    if stage and job.stage != stage:
        job.stage = stage
        updates.append("stage")
    if job.status != Job.Status.RUNNING and stage in ("GPU 運算中", "CPU 運算中", "上傳結果"):
        job.status = Job.Status.RUNNING
        updates.append("status")
    if progress is not None:
        job.progress = progress
        updates.append("progress")
    if updates:
        job.save(update_fields=updates)
    return True


@transaction.atomic
def complete_attempt(node: Node, attempt_id, artifacts: list, metrics: dict) -> None:
    """只接受仍持有租約的 attempt 回報,避免逾時後的舊結果覆寫重新派工的工作。"""
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        raise ApiError("這次執行已結束,結果不予採用", code="ATTEMPT_NOT_ACTIVE", status_code=409)

    attempt.metrics = metrics
    attempt.gpu_verified = bool(metrics.get("cuda_verified"))
    attempt.save(update_fields=["metrics", "gpu_verified"])
    end_attempt(attempt, "succeeded")

    job = attempt.job
    for artifact in artifacts:
        artifact.job = job
        artifact.save()
    job.status = Job.Status.COMPLETED
    job.stage = "已完成"
    job.progress = 1.0
    job.error = ""
    job.completed_at = timezone.now()
    job.save(update_fields=["status", "stage", "progress", "error", "completed_at"])
    record("job", f"{job.filename} 已完成", user=job.user, node=node, job=job)


@transaction.atomic
def fail_attempt(node: Node, attempt_id, reason: str) -> None:
    attempt = (
        Attempt.objects.select_for_update()
        .filter(pk=attempt_id, node=node, ended_at__isnull=True)
        .select_related("job")
        .first()
    )
    if attempt is None:
        raise ApiError("這次執行已結束", code="ATTEMPT_NOT_ACTIVE", status_code=409)
    end_attempt(attempt, "failed", reason)
    requeue_or_fail(attempt.job, reason)


def expire_leases() -> int:
    """由排程器每秒呼叫。租約逾時代表設備失聯,平台無法確認工作是否已停止、容器是否已清除:
    工作標為失敗且不自動重跑,設備隔離至管理者核對後解除。使用者可在確認後自行重送。
    """
    now = timezone.now()
    expired = list(
        Attempt.objects.filter(ended_at__isnull=True, lease_until__lt=now).select_related("job", "node__owner")
    )
    for attempt in expired:
        with transaction.atomic():
            fresh = Attempt.objects.select_for_update().filter(pk=attempt.pk, ended_at__isnull=True).first()
            if fresh is None:
                continue
            end_attempt(fresh, "expired", "租約逾時")
            job = Job.objects.select_for_update().select_related("user").get(pk=attempt.job_id)
            job.status = Job.Status.FAILED
            job.error = "設備失去聯繫,無法確認執行狀態,平台未自動重跑;可確認後重新送出"
            job.stage = "已結束"
            job.progress = None
            job.completed_at = now
            job.save(update_fields=["status", "error", "stage", "progress", "completed_at"])
            record("job", f"{job.filename}:設備失去聯繫,未自動重跑", user=job.user, node=attempt.node, job=job)
            quarantine_node(attempt.node, f"執行 {job.filename} 時失去聯繫,待管理者核對容器已清除")
    return len(expired)


def mark_offline_nodes() -> int:
    """心跳中斷的節點不再視為線上;進行中的工作由租約逾時處理。"""
    deadline = timezone.now() - timedelta(seconds=settings.NODE_OFFLINE_SECONDS)
    return Node.objects.filter(
        Q(last_seen__lt=deadline) | Q(last_seen__isnull=True), local_enabled=True,
    ).update(local_enabled=False)


@transaction.atomic
def cancel_job(user, job_id) -> Job:
    job = Job.objects.select_for_update().filter(pk=job_id, user=user).first()
    if job is None:
        raise ApiError("找不到這件工作", code="NOT_FOUND", status_code=404)
    if job.status in Job.FINISHED:
        raise ApiError("這件工作已結束", code="JOB_NOT_ACTIVE", status_code=409)

    active = Attempt.objects.select_for_update().filter(job=job, ended_at__isnull=True).first()
    if active is not None:
        end_attempt(active, "cancelled", "使用者取消")
    job.status = Job.Status.CANCELLED
    job.stage = "已取消"
    job.completed_at = timezone.now()
    job.save(update_fields=["status", "stage", "completed_at"])
    record("job", f"{job.filename} 已取消", user=user, job=job)
    return job


@transaction.atomic
def retry_job(user, job_id) -> Job:
    """重送失敗或已取消的工作。批次尚未經管理者核准時,重送後回到待核准。"""
    job = Job.objects.select_for_update().filter(pk=job_id, user=user).select_related("batch").first()
    if job is None:
        raise ApiError("找不到這件工作", code="NOT_FOUND", status_code=404)
    if job.status not in (Job.Status.FAILED, Job.Status.CANCELLED):
        raise ApiError("只有失敗或已取消的工作可以重送", code="JOB_NOT_RETRYABLE", status_code=409)

    review = job.batch.approved_at is None and needs_review(user)
    job.status = Job.Status.REVIEW if review else Job.Status.QUEUED
    job.attempt_count = 0
    job.error = ""
    job.stage = "等待管理者核准" if review else "等待可用設備"
    job.progress = None
    job.completed_at = None
    job.save(update_fields=["status", "attempt_count", "error", "stage", "progress", "completed_at"])
    record("job", f"{job.filename} 重新送出", user=user, job=job)
    return job


@transaction.atomic
def review_batch(admin, batch_id, approve: bool, note: str = "") -> Batch:
    """管理者核准或駁回一個批次中所有待核准的工作。核准後進入派工佇列,駁回後不可重送。"""
    batch = Batch.objects.select_for_update().filter(pk=batch_id).select_related("user").first()
    if batch is None:
        raise ApiError("找不到這個批次", code="NOT_FOUND", status_code=404)
    jobs = Job.objects.select_for_update().filter(batch=batch, status=Job.Status.REVIEW)
    count = len(jobs)
    if not count:
        raise ApiError("這個批次沒有待核准的工作", code="BATCH_NOT_PENDING", status_code=409)

    now = timezone.now()
    batch.review_note = note[:200]
    if approve:
        batch.approved_at = now
        Job.objects.filter(pk__in=[job.pk for job in jobs]).update(
            status=Job.Status.QUEUED, stage="等待可用設備",
        )
        message = f"{batch.name} 經管理者 {admin.student_id} 核准,{count} 件工作進入佇列"
    else:
        Job.objects.filter(pk__in=[job.pk for job in jobs]).update(
            status=Job.Status.REJECTED, stage="已結束", completed_at=now,
            error=f"管理者未核准:{note}"[:400] if note else "管理者未核准",
        )
        message = f"{batch.name} 未獲管理者 {admin.student_id} 核准" + (f":{note}" if note else "")
    batch.save(update_fields=["approved_at", "review_note"])
    record("review", message, user=batch.user)
    return batch


def check_daily_quota(user, file_count: int) -> None:
    since = timezone.now() - timedelta(days=1)
    used = Job.objects.filter(user=user, created_at__gte=since).count()
    if used + file_count > user.daily_limit:
        raise ApiError(
            f"超過每日上限({user.daily_limit} 個檔案)", code="QUOTA_EXCEEDED", status_code=429,
        )
