"""Authenticated host protocol; Web never manages Docker here."""
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
import secrets
from gpu_hosts.models import GPUHost
from gpu_hosts.views import _authorized_host, _read_json
from gpu_hosts.services import JobConflict, record_heartbeat
from .models import HostRuntimePolicy
from .services import claim_jupyter_job, report_runtime, leases_for


def _watchdog_host(request,host_id):
    expected=getattr(settings,'GPU_WATCHDOG_TOKENS',{}).get(str(host_id))
    header=request.headers.get('Authorization','')
    if (request.is_secure() and isinstance(expected,str) and expected
            and header.startswith('Bearer ') and secrets.compare_digest(header[7:],expected)):
        return GPUHost.objects.filter(pk=host_id).first()
    return None


@csrf_exempt
@require_POST
def agent_endpoint(request, host_id, operation):
    if operation == 'watchdog':
        host=_watchdog_host(request,host_id)
    else:
        host = _authorized_host(request, host_id)
    if host is None:
        return HttpResponse(status=403)
    try:
        data = _read_json(request)
        if operation == 'heartbeat':
            record_heartbeat(host)
            return JsonResponse({'status':'online'})
        if operation == 'watchdog':
            HostRuntimePolicy.objects.filter(host=host).update(watchdog_seen_at=timezone.now())
            return JsonResponse({'status':'observed'})
        if operation == 'claim':
            job = claim_jupyter_job(host.pk,stop_only=data.get('stop_only') is True)
            return JsonResponse(job) if job else HttpResponse(status=204)
        if operation == 'report':
            rental = report_runtime(host.pk, data)
            return JsonResponse({'rental_id':rental.pk, 'status':rental.status,
                'expires_at':rental.expires_at.isoformat() if rental.expires_at else None,
                'server_now':timezone.now().isoformat()})
        if operation == 'lease':
            return JsonResponse({'leases':leases_for(host.pk, data.get('runtime_ids'))})
        if operation == 'reserve':
            from .workspaces import reserve_workspace
            reserve_workspace(host.pk,data)
            return JsonResponse({'status':'reserved'})
        if operation == 'stop-request':
            from .services import request_stop
            return JsonResponse(request_stop(host.pk,data))
        return HttpResponse(status=404)
    except JobConflict:
        return JsonResponse({'error':'RUNTIME_CONFLICT'}, status=409)
    except (ValueError, TypeError):
        return JsonResponse({'error':'RUNTIME_VALIDATION_FAILED'}, status=400)


@csrf_exempt
@require_POST
def checkpoint(request,host_id,runtime_id,sequence):
    from .workspaces import receive_checkpoint
    from gpu_hosts.workspace_store import MAX_ARCHIVE, StorageQuotaExceeded
    if _authorized_host(request,host_id) is None and _watchdog_host(request,host_id) is None:
        return HttpResponse(status=403)
    try:
        length=int(request.headers.get('Content-Length','0'))
        if not 0<length<=MAX_ARCHIVE or request.content_type!='application/octet-stream':
            return HttpResponse(status=413)
        final=request.headers.get('X-Checkpoint-Final')
        if final not in {'0','1'}: raise ValueError('Invalid final flag')
        def chunks():
            while chunk:=request.read(4*1024*1024): yield chunk
        saved=receive_checkpoint(host_id,runtime_id,sequence,
            request.headers.get('X-Checkpoint-SHA256',''),chunks(),final=final=='1')
        return JsonResponse({'sequence':saved.sequence,'status':'saved'})
    except JobConflict:
        return HttpResponse(status=409)
    except StorageQuotaExceeded:
        return JsonResponse({'error':'QUOTA_EXCEEDED'},status=507)
    except (ValueError,TypeError,OSError):
        return HttpResponse(status=400)
