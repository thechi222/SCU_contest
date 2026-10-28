
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import never_cache
from django.http import HttpResponse
from django.utils import timezone
from django.conf import settings

from .forms import RentalCreateForm
from .models import Rental


@login_required
@require_http_methods(["GET", "POST"])
def rental_create(request):

    if request.method == "POST":

        form = RentalCreateForm(request.POST)

        if form.is_valid():

            rental = form.save(commit=False)

            rental.user = request.user
            rental.status = Rental.Status.QUEUED

            rental.save()

            return redirect(
                "rentals:detail",
                rental_id=rental.id,
            )

    else:
        form = RentalCreateForm()

    return render(
        request,
        "rentals/create.html",
        {"form": form},
    )


@login_required
def rental_detail(request, rental_id):

    rental = get_object_or_404(
        Rental,
        id=rental_id,
        user=request.user,
    )

    return render(
        request,
        "rentals/detail.html",
        {
            "rental": rental,
            "can_access_lab": (
                rental.status == Rental.Status.READY
                and rental.expires_at is not None
                and rental.expires_at > timezone.now()
                and rental.runtime_mode == "fake"
            ),
            "notebook_enabled":getattr(settings,'GPU_JUPYTER_ENABLED',False) and rental.framework=='jupyter_cpu',
            "can_access_notebook":(
                getattr(settings,'GPU_JUPYTER_ENABLED',False) and rental.framework=='jupyter_cpu'
                and rental.status==Rental.Status.READY and rental.runtime_mode=='jupyter-cpu-v1'
                and rental.expires_at is not None and rental.expires_at>timezone.now()),
        },
    )


@login_required
@require_http_methods(["GET"])
@never_cache
def lab_access(request, rental_id):
    """Authenticated simulator entry; no remote Jupyter service is exposed."""
    rental = get_object_or_404(
        Rental,
        pk=rental_id,
        user=request.user,
        status=Rental.Status.READY,
        expires_at__gt=timezone.now(),
    )
    if rental.runtime_mode != "fake":
        return HttpResponse("Jupyter 代理尚未設定", status=503)
    return render(request, "rentals/lab_simulated.html", {"rental": rental})
