"""Prepare a NEW local installation, source-only Web context and private TLS files."""
import argparse
from datetime import datetime,timedelta,timezone
import ipaddress
import json
from pathlib import Path
import secrets
import shutil
import sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.workspace_store import protected_directory,write_private,load_or_create_key
from tools.jupyter_support import create_jupyter_run,load_jupyter_run


def _context(directory):
    context=directory/'web-context'; context.mkdir()
    fixed={'manage.py','requirements-web.lock','requirements-web.in'}
    config={'__init__.py','settings.py','urls.py','jupyter_settings.py','jupyter_urls.py','jupyter_asgi.py'}
    hosts={'__init__.py','apps.py','admin.py','models.py','views.py','services.py','urls.py','jupyter_profile.py','workspace_store.py'}
    for path in PROJECT.rglob('*'):
        if not path.is_file(): continue
        relative=path.relative_to(PROJECT)
        parts=relative.parts
        if '__pycache__' in parts or path.name.startswith('test') or path.suffix in {'.pyc','.sqlite3'}: continue
        include=(relative.as_posix() in fixed or parts[0] in {'rentals','notebooks'}
            or parts[0]=='config' and path.name in config
            or parts[0]=='gpu_hosts' and (len(parts)==2 and path.name in hosts or len(parts)>2 and parts[1]=='migrations')
            or relative.as_posix() in {'tools/__init__.py','tools/jupyter_support.py'}
            or parts[0]=='docker' and parts[1] in {'jupyter-cpu','security','web'})
        if include:
            target=context/relative; target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
    return context


def _tls(directory):
    host=protected_directory(directory/'host-ca')
    tls=protected_directory(directory/'secrets/tls')
    now=datetime.now(timezone.utc)
    ca_key=ec.generate_private_key(ec.SECP256R1())
    ca_name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'GPU RENT local test CA')])
    ca=(x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
        .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),critical=True)
        .sign(ca_key,hashes.SHA256()))
    key=ec.generate_private_key(ec.SECP256R1())
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'GPU RENT localhost')]))
        .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=7))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1')),
            x509.DNSName('localhost'),x509.DNSName('*.nb.localhost')]),critical=False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
        .add_extension(x509.KeyUsage(True,False,False,False,False,False,False,False,False),critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
        .sign(ca_key,hashes.SHA256()))
    for path,value in [(host/'ca.key',ca_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())),
                       (host/'ca.crt',ca.public_bytes(serialization.Encoding.PEM)),
                       (tls/'server.key',key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())),
                       (tls/'server.crt',cert.public_bytes(serialization.Encoding.PEM)+ca.public_bytes(serialization.Encoding.PEM))]:
        write_private(path,value)


def prepare(parent,*,host='127.0.0.1',port=8443):
    parent=Path(parent)
    if not parent.is_absolute() or host!='127.0.0.1' or type(port) is not int or not 1024<=port<=65535:
        raise ValueError('Use an absolute new test parent and loopback port1024..65535')
    if parent.is_relative_to(PROJECT):
        raise ValueError('Keep private run data outside the delivered source tree')
    directory=create_jupyter_run(parent)
    identity=load_jupyter_run(directory)
    keys=protected_directory(directory/'secrets')
    for name in ('django.key','web.key','agent.key','watchdog.key'): load_or_create_key(keys/name)
    write_private(keys/'test-account.json',json.dumps({'username':'cpu-student','password':secrets.token_urlsafe(32)}).encode())
    _tls(directory); _context(directory)
    namespace=identity['namespace']
    value={'format':'gpu-rent-jupyter-deployment-v2','directory':str(directory),'namespace':namespace,
        'origin':f'https://127.0.0.1:{port}','port':port,'db_volume':namespace+'-state',
        'secret_volume':namespace+'-secrets','front_network':namespace+'-front','backend_network':namespace+'-backend'}
    write_private(directory/'deployment.json',json.dumps(value,indent=2).encode())
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--parent',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8443); options=parser.parse_args()
    value=prepare(options.parent,port=options.port)
    print(json.dumps({k:value[k] for k in ('directory','namespace','origin')}))
    print('CA trust was NOT installed. No database or Docker resource has been created.')


if __name__=='__main__': main()
