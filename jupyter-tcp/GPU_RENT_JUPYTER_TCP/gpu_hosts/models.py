
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


# GPU 提供者的電腦
class GPUHost(models.Model):

    class ConnectionStatus(models.TextChoices):
        UNKNOWN = "unknown", "尚未檢查"
        ONLINE = "online", "連線正常"
        OFFLINE = "offline", "無法連線"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="gpu_hosts"
    )

    name = models.CharField(max_length=100)

    # SSH 連線資訊
    ssh_host = models.CharField(
        max_length=255,
        blank=True
    )

    ssh_port = models.PositiveIntegerField(default=22)

    ssh_username = models.CharField(
        max_length=100,
        blank=True
    )

    # 是否願意共享 GPU
    sharing_enabled = models.BooleanField(default=False)

    connection_status = models.CharField(
        max_length=20,
        choices=ConnectionStatus.choices,
        default=ConnectionStatus.UNKNOWN
    )

    last_heartbeat_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


# 電腦裡面的 NVIDIA GPU
class GPUDevice(models.Model):

    host = models.ForeignKey(
        GPUHost,
        on_delete=models.CASCADE,
        related_name="devices"
    )

    gpu_index = models.PositiveIntegerField()

    name = models.CharField(max_length=100)

    vram_gb = models.PositiveIntegerField(
        validators=[MinValueValidator(1)]
    )

    is_enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["host", "gpu_index"],
                name="unique_gpu_index_per_host"
            )
        ]

    def __str__(self):
        return f"{self.host.name} - {self.name}"
