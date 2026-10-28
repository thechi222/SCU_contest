from django.contrib import admin
from .models import Rental


@admin.register(Rental)
class RentalAdmin(admin.ModelAdmin):
    list_display = (
    "id",
    "user",
    "framework",
    "min_vram_gb",
    "duration_minutes",
    "assigned_gpu",
    "status",
    "created_at",
)

    list_filter = ("status", "framework")