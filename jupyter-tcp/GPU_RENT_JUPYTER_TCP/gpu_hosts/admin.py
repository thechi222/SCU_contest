
from django.contrib import admin
from .models import GPUHost, GPUDevice


@admin.register(GPUHost)
class GPUHostAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "owner",
        "sharing_enabled",
        "connection_status",
    )


@admin.register(GPUDevice)
class GPUDeviceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "host",
        "gpu_index",
        "vram_gb",
        "is_enabled",
    )
