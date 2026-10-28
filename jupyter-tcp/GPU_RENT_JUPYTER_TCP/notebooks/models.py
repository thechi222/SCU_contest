import secrets
import uuid

from django.conf import settings
from django.db import models
from gpu_hosts.jupyter_profile import PROFILE


def challenge():
    return secrets.token_hex(32)


class HostRuntimePolicy(models.Model):
    host = models.OneToOneField('gpu_hosts.GPUHost', on_delete=models.PROTECT,
                                related_name='notebook_policy')
    enabled = models.BooleanField(default=False)
    namespace = models.CharField(max_length=40)
    profile = models.CharField(max_length=32, default=PROFILE)
    image_id = models.CharField(max_length=71)
    source_sha256 = models.CharField(max_length=64)
    watchdog_seen_at = models.DateTimeField(null=True, blank=True)


class NotebookRuntime(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rental = models.OneToOneField('rentals.Rental', on_delete=models.PROTECT, related_name='notebook_runtime')
    namespace = models.CharField(max_length=40)
    profile = models.CharField(max_length=32, default=PROFILE)
    challenge = models.CharField(max_length=64, default=challenge)
    generation = models.PositiveIntegerField(default=1)
    container_id = models.CharField(max_length=64, blank=True)
    upstream = models.GenericIPAddressField(protocol='IPv4', null=True, blank=True)
    network_id = models.CharField(max_length=64, blank=True)
    token_ciphertext = models.BinaryField(default=bytes)
    workspace_key_ciphertext = models.BinaryField(default=bytes)
    bootstrap_expires_at = models.DateTimeField()
    verification_started_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    evidence = models.JSONField(default=dict)
    kernel_proof = models.JSONField(default=dict)
    last_checkpoint_at = models.DateTimeField(null=True, blank=True)
    last_checkpoint_error = models.CharField(max_length=64, blank=True)

    def __str__(self):
        return f'Notebook runtime {self.pk}'


class LaunchGrant(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    runtime = models.ForeignKey(NotebookRuntime, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    session = models.ForeignKey('sessions.Session', on_delete=models.CASCADE)
    generation = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class GatewaySession(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    csrf_digest = models.CharField(max_length=64)
    runtime = models.ForeignKey(NotebookRuntime, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    session = models.ForeignKey('sessions.Session', on_delete=models.CASCADE)
    generation = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class CheckpointRecord(models.Model):
    runtime = models.ForeignKey(NotebookRuntime, on_delete=models.PROTECT, related_name='checkpoints')
    sequence = models.PositiveIntegerField()
    storage_sequence = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['runtime', 'sequence'], name='notebook_checkpoint_sequence')]
