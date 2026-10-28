
from django.contrib import admin
from django.contrib.auth.views import LoginView
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", LoginView.as_view(), name="login"),
    path("agent/", include("gpu_hosts.urls")),

    path(
        "rentals/",
        include("rentals.urls"),
    ),
]
