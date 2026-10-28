from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

class Rental(models.Model):

    class Status(models.TextChoices):
        QUEUED = "queued", "排隊中"
        STARTING = "starting", "啟動中"
        READY = "ready", "可使用"
        STOPPING = "stopping", "停止中"
        FAILED = "failed", "失敗"
        ENDED = "ended", "已結束"

    # 誰建立租借
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT
    )
    # 分配到的 GPU 設備
    assigned_gpu = models.ForeignKey(
        "gpu_hosts.GPUDevice",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rentals",
    )

    # 租借環境
    framework = models.CharField(
        max_length=30,
        default="pytorch"
    )

    # 最低需要多少 GPU 記憶體（GB）
    min_vram_gb = models.PositiveIntegerField(
        default=8,
        validators=[MinValueValidator(1)]
    )

    # 租借時間（分鐘）
    duration_minutes = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(1)]
    )

    # 租借狀態
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.QUEUED
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    started_at = models.DateTimeField(
        null=True,
        blank=True
    )

    expires_at = models.DateTimeField(
        null=True,
        blank=True
    )

    ended_at = models.DateTimeField(
        null=True,
        blank=True
    )

    agent_claim_id = models.UUIDField(null=True, blank=True)
    agent_claimed_at = models.DateTimeField(null=True, blank=True)
    container_id = models.CharField(max_length=128, blank=True)
    runtime_mode = models.CharField(max_length=20, blank=True)
    last_error = models.TextField(blank=True)
    
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assigned_gpu"],
                condition=Q(status__in=["starting", "ready", "stopping"]),
                name="unique_active_rental_per_gpu",
            )
        ]

    def __str__(self):
        return f"Rental #{self.id} - {self.status}"
