from django.urls import path

from . import views

app_name = "gpu_hosts"

urlpatterns = [
    path("hosts/<int:host_id>/heartbeat/", views.heartbeat, name="heartbeat"),
    path("hosts/<int:host_id>/claim/", views.claim, name="claim"),
    path("hosts/<int:host_id>/report/", views.report, name="report"),
]
