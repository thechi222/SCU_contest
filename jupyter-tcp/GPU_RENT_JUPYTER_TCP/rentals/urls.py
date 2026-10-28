
from django.urls import path
from . import views

app_name = "rentals"

urlpatterns = [
    path(
        "",
        views.rental_create,
        name="create",
    ),

    path(
        "<int:rental_id>/",
        views.rental_detail,
        name="detail",
    ),
    path("<int:rental_id>/lab/", views.lab_access, name="lab"),
]
