"""Host-side source/review binding and strict loopback HTTPS verification."""
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit

from gpu_hosts.workspace_store import _not_link
from gpu_hosts.jupyter_profile import load_profile


def context_digest(directory):
    directory=Path(directory)
    if not directory.is_dir(): raise ValueError('Missing Web build context')
    digest=hashlib.sha256()
    for path in sorted(directory.rglob('*'),key=lambda p:p.relative_to(directory).as_posix()):
        _not_link(path)
        if not path.is_file(): continue
        digest.update(path.relative_to(directory).as_posix().encode()+b'\0')
        digest.update(path.read_bytes()); digest.update(b'\0')
    return digest.hexdigest()


def _json(path, limit=16384):
    _not_link(path)
    if path.stat().st_size>limit: raise ValueError('Oversized private manifest')
    value=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value,dict): raise ValueError('Invalid private manifest')
    return value


def load_web_image(directory, *, require_review=True):
    root=Path(directory)
    record=_json(root/'web-image.json')
    if (not re.fullmatch(r'sha256:[a-f0-9]{64}',str(record.get('image_id','')))
            or record.get('context_sha256')!=context_digest(root/'web-context')):
        raise ValueError('Web image build context differs from its recorded source')
    if require_review:
        try:
            review=_json(root/'web-review.json')
            if (review.get('format')!='gpu-rent-web-review-v1'
                    or review.get('scope')!='windows-loopback-cpu'
                    or review.get('decision')!='approved-local-cpu'
                    or any(review.get(k)!=record[k] for k in ('image_id','context_sha256'))):
                raise ValueError('Image review does not match this exact build')
            evidence=review.get('evidence',{})
            if not isinstance(evidence,dict) or set(evidence)!={'python_audit','os_scan','risk_review','qualification'}:
                raise ValueError('Image review needs all raw evidence')
            for item in evidence.values():
                if not isinstance(item,dict): raise ValueError('Invalid review evidence')
                name=item['file']
                if not isinstance(name,str) or not re.fullmatch(r'[a-zA-Z0-9_-]+\.(json|md)',name):
                    raise ValueError('Review evidence must be a local filename')
                path=root/name; _not_link(path)
                if (path.stat().st_size>32*1024*1024
                        or hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']):
                    raise ValueError('Image review evidence changed')
            qualification=_json(root/evidence['qualification']['file'],32*1024*1024)
            os_scan=_json(root/evidence['os_scan']['file'],32*1024*1024)
            audit=_json(root/evidence['python_audit']['file'],32*1024*1024)
            if (qualification.get('status')!='PASS'
                    or qualification.get('image_id')!=record['image_id']
                    or (qualification.get('probe') or {}).get('context_sha256')!=record['context_sha256']
                    or (os_scan.get('Metadata') or {}).get('ImageID')!=record['image_id']
                    or not audit.get('dependencies')
                    or any('vulns' not in d or d['vulns'] or 'skip_reason' in d
                           for d in audit['dependencies'])):
                raise ValueError('Image review raw results do not qualify this exact build')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            raise ValueError('A matching image review with raw evidence is required') from exc
    return record


def probe_https(origin, ca_file, *, timeout=3):
    url=urlsplit(origin)
    if (url.scheme!='https' or url.hostname!='127.0.0.1' or url.port is None
            or url.username or url.password or url.path or url.query or url.fragment):
        raise ValueError('Ingress probe requires an exact HTTPS loopback origin')
    context=ssl.create_default_context(cafile=str(ca_file))
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    connection=HTTPSConnection(url.hostname,url.port,context=context,timeout=timeout)
    try:
        connection.request('GET','/accounts/login/',headers={'Accept-Encoding':'identity'})
        response=connection.getresponse()
        body=response.read(65537)
        if response.status!=200 or len(body)>65536:
            raise ValueError('Ingress HTTPS login readiness failed')
        return response.status
    finally:
        connection.close()


def require_snapshot_qualification(directory):
    """Fail closed until the actual collector captures tmpfs and ZIP bytes."""
    project=Path(__file__).resolve().parent.parent
    digest=hashlib.sha256()
    for relative in ('gpu_hosts/jupyter_agent.py','gpu_hosts/jupyter_watchdog.py',
                     'gpu_hosts/workspace_store.py'):
        digest.update(relative.encode()+b'\0');digest.update((project/relative).read_bytes());digest.update(b'\0')
    try:
        root=Path(directory);profile=load_profile()
        record=_json(root/'snapshot-qualification.json')
        raw_path=root/'snapshot-evidence.json';_not_link(raw_path)
        raw=_json(raw_path)
        expected=raw.get('expected_sha256','')
        if (record.get('format')!='gpu-rent-tmpfs-snapshot-qualification-v1'
                or record.get('status')!='PASS' or record.get('runtime_image_id')!=profile['image_id']
                or record.get('collector_sha256')!=digest.hexdigest()
                or record.get('evidence_sha256')!=hashlib.sha256(raw_path.read_bytes()).hexdigest()
                or not re.fullmatch(r'[a-f0-9]{64}',expected)
                or type(raw.get('file_bytes')) is not int or not 0<raw['file_bytes']<=64*1024*1024
                or raw.get('captured_sha256')!=expected or raw.get('zip_roundtrip_sha256')!=expected):
            raise ValueError('tmpfs collection or ZIP byte proof does not match')
        return record
    except (OSError,ValueError,TypeError,KeyError) as exc:
        raise ValueError('BLOCKED: exact tmpfs snapshot qualification is required; snapshot revision awaits approval/integration') from exc
