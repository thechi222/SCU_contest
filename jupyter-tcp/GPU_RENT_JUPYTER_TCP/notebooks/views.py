import secrets
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse,JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.conf import settings
from gpu_hosts.workspace_store import export_zip
from rentals.models import Rental
from .access import issue_launch_grant
from .models import NotebookRuntime
from .workspaces import store_for


@login_required
@require_POST
@never_cache
def launch(request,rental_id):
    runtime=get_object_or_404(NotebookRuntime,rental_id=rental_id,rental__user=request.user)
    try:
        grant=issue_launch_grant(request.user,request.session.session_key,runtime.pk)
    except ValueError:
        return HttpResponse('Notebook 尚未就緒或租期已結束。',status=403)
    origin=f'https://{runtime.pk.hex}.nb.localhost:{settings.JUPYTER_PUBLIC_PORT}'
    nonce=secrets.token_urlsafe(24)
    body=format_html('<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>開啟 Notebook</title>'
        '<form id="entry" method="post" action="{}/__launch"><input type="hidden" name="grant" value="{}">'
        '<button type="submit">進入我的 JupyterLab</button></form>'
        '<script nonce="{}">document.getElementById("entry").submit()</script></html>',origin,grant,nonce)
    response=HttpResponse(body)
    response['Referrer-Policy']='no-referrer'
    response['Content-Security-Policy']=f"default-src 'none'; script-src 'nonce-{nonce}'; form-action {origin}; frame-ancestors 'none'; base-uri 'none'"
    return response


@login_required
@never_cache
def download(request,rental_id):
    runtime=get_object_or_404(NotebookRuntime,rental_id=rental_id,rental__user=request.user)
    latest=runtime.checkpoints.order_by('-sequence').first()
    if latest is None: return HttpResponse('尚無中央已保存的快照。',status=404)
    try:
        raw=store_for(runtime).read(runtime.pk.hex,latest.storage_sequence)
        response=HttpResponse(export_zip(raw),content_type='application/zip')
    except (ValueError,OSError):
        return HttpResponse('快照驗證失敗，沒有提供未驗證的檔案。',status=503)
    response['Content-Disposition']=f'attachment; filename="rental-{rental_id}-checkpoint-{latest.sequence}.zip"'
    response['X-Content-Type-Options']='nosniff'
    response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response


@login_required
@never_cache
def status(request,rental_id):
    rental=get_object_or_404(Rental,pk=rental_id,user=request.user)
    runtime=NotebookRuntime.objects.filter(rental=rental).first()
    return JsonResponse({'rental_id':rental.pk,'status':rental.status,
        'started_at':rental.started_at.isoformat() if rental.started_at else None,
        'expires_at':rental.expires_at.isoformat() if rental.expires_at else None,
        'last_error':rental.last_error if rental.framework=='jupyter_cpu' else '',
        'last_checkpoint_at':runtime.last_checkpoint_at.isoformat() if runtime and runtime.last_checkpoint_at else None})
