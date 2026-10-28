"""Small authenticated HTTP surface used by pull-based GPU host agents."""

import json
import secrets

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import GPUHost
from .services import JobConflict, claim_next_job, record_heartbeat, report_job


def _authorized_host(request, host_id):
    token = settings.GPU_AGENT_TOKENS.get(str(host_id))
    header = request.headers.get("Authorization", "")
    is_local = request.META.get("REMOTE_ADDR") in ("127.0.0.1", "::1")
    if (
        not request.is_secure() and not is_local
    ) or not isinstance(token, str) or not token or not header.startswith("Bearer "):
        return None
    if not secrets.compare_digest(header[7:], token):
        return None
    return GPUHost.objects.filter(pk=host_id).first()


def _read_json(request):
    if len(request.body) > 16384:
        raise ValueError("Request too large")
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


@csrf_exempt  # Machine-to-machine bearer authentication, not a browser cookie.
@require_POST
def heartbeat(request, host_id):
    host = _authorized_host(request, host_id)
    if host is None:
        return HttpResponse(status=403)
    record_heartbeat(host)
    return JsonResponse({"status": "online"})


@csrf_exempt
@require_POST
def claim(request, host_id):
    host = _authorized_host(request, host_id)
    if host is None:
        return HttpResponse(status=403)
    job = claim_next_job(host.pk)
    return JsonResponse(job) if job else HttpResponse(status=204)


@csrf_exempt
@require_POST
def report(request, host_id):
    host = _authorized_host(request, host_id)
    if host is None:
        return HttpResponse(status=403)
    try:
        rental = report_job(host.pk, _read_json(request))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except JobConflict as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse({"rental_id": rental.pk, "status": rental.status})
