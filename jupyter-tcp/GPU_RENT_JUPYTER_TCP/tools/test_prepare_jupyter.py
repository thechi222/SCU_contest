"""Deployment boundary tests; never contact or mutate a Docker daemon."""
import json
import os
import ssl
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization


class PrepareTests(unittest.TestCase):
    def test_copied_web_context_passes_url_system_checks_without_host_modules(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            env=dict(os.environ,GPU_JUPYTER_RUN_DIR=str(root),GPU_JUPYTER_SECRETS_DIR=str(root/'secrets'),
                PYTHONPATH='',PYTHONIOENCODING='utf-8')
            result=subprocess.run([sys.executable,str(root/'web-context/manage.py'),'check',
                '--settings=config.jupyter_settings'],cwd=root/'web-context',env=env,
                capture_output=True,text=True,encoding='utf-8',timeout=15)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_generated_certificate_completes_a_strict_verified_tls_handshake(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(prepare(Path(temporary)/'runs')['directory'])
            server_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_context.load_cert_chain(directory/'secrets/tls/server.crt',directory/'secrets/tls/server.key')
            client_context=ssl.create_default_context(cafile=str(directory/'host-ca/ca.crt'))
            client_context.verify_flags |= ssl.VERIFY_X509_STRICT
            client_in,client_out,server_in,server_out=(ssl.MemoryBIO() for _ in range(4))
            client=client_context.wrap_bio(client_in,client_out,server_hostname='127.0.0.1')
            server=server_context.wrap_bio(server_in,server_out,server_side=True)
            done=set()
            for _ in range(20):
                for name,peer in (('client',client),('server',server)):
                    try:
                        peer.do_handshake(); done.add(name)
                    except ssl.SSLWantReadError:
                        pass
                if client_out.pending: server_in.write(client_out.read())
                if server_out.pending: client_in.write(server_out.read())
                if len(done)==2: break
            self.assertEqual(done,{'client','server'})
            self.assertEqual(client.version(),'TLSv1.3')

    def test_prepare_creates_new_private_identity_and_tls_without_ca_private_key_in_web(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            first = prepare(Path(temporary) / 'runs', port=9443)
            second = prepare(Path(temporary) / 'runs', port=9443)
            self.assertNotEqual(first['namespace'], second['namespace'])
            directory = Path(first['directory'])
            self.assertFalse((directory / 'jupyter-e2e.sqlite3').exists())
            self.assertEqual(first['origin'], 'https://127.0.0.1:9443')
            for name in ('django.key', 'web.key', 'agent.key', 'watchdog.key'):
                self.assertEqual(len((directory / 'secrets' / name).read_bytes()), 32)
            certificate = x509.load_pem_x509_certificate((directory / 'secrets/tls/server.crt').read_bytes())
            names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            self.assertIn('*.nb.localhost', names.get_values_for_type(x509.DNSName))
            self.assertEqual([str(x) for x in names.get_values_for_type(x509.IPAddress)], ['127.0.0.1'])
            ca = serialization.load_pem_private_key((directory / 'host-ca/ca.key').read_bytes(), password=None)
            self.assertIsNotNone(ca)
            self.assertFalse((directory / 'secrets/ca.key').exists())
            self.assertEqual(first['db_volume'], first['namespace'] + '-state')
            credentials = json.loads((directory / 'secrets/test-account.json').read_text())
            self.assertGreaterEqual(len(credentials['password']), 40)

    def test_web_build_context_has_no_host_administration_or_original_database(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            result = prepare(Path(temporary) / 'runs')
            context = Path(result['directory']) / 'web-context'
            self.assertTrue((context / 'manage.py').is_file())
            self.assertTrue((context / 'gpu_hosts/jupyter_profile.py').is_file())
            self.assertFalse((context / 'gpu_hosts/executors.py').exists())
            self.assertFalse((context / 'gpu_hosts/jupyter_executor.py').exists())
            self.assertFalse((context / 'tools/jupyter_deploy.py').exists())
            self.assertFalse(list(context.rglob('*.sqlite3')))

    def test_prepare_rejects_relative_parent_and_nonloopback_or_invalid_publication(self):
        from tools.prepare_jupyter import prepare
        with self.assertRaises(ValueError):
            prepare(Path('relative'))
        with tempfile.TemporaryDirectory() as temporary:
            for host, port in [('0.0.0.0', 8443), ('localhost', 8443), ('127.0.0.1', 0), ('127.0.0.1', True)]:
                with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                    prepare(Path(temporary) / 'runs', host=host, port=port)


class DeploymentTests(unittest.TestCase):
    def test_policy_activation_is_blocked_without_real_tmpfs_snapshot_evidence(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            executor=Mock()
            with (patch.object(deploy,'verify_ingress'),patch.object(deploy,'registered_executor',return_value=executor),
                  self.assertRaisesRegex(ValueError,'BLOCKED.*snapshot')):
                deploy.enable_policy(Mock(),root)
            executor.web.exec_run.assert_not_called()

    def test_transient_tls_eof_waits_for_backend_without_disabling_verification(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            data=prepare(Path(temporary)/'runs');root=Path(data['directory'])
            executor=Mock(web=Mock(id='a'*64),ingress=Mock(id='b'*64))
            with (patch.object(deploy,'preflight'),patch.object(deploy,'registered_executor',return_value=executor),
                  patch.object(deploy,'probe_https',side_effect=[ssl.SSLEOFError(8,'backend starting'),200]) as probe):
                try: result=deploy.verify_ingress(Mock(),root,timeout=1)
                except ssl.SSLEOFError: result=None
                self.assertIsNotNone(result,'Transport EOF during startup must permit a bounded strict-TLS retry')
                self.assertEqual(result['status'],'PASS');self.assertEqual(probe.call_count,2)

    def test_review_evidence_cannot_qualify_another_image(self):
        import hashlib
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            image={'image_id':'sha256:'+'b'*64,'context_sha256':deploy.context_digest(root/'web-context')}
            (root/'web-image.json').write_text(json.dumps(image))
            contents={'python_audit':{'dependencies':[{'name':'Django','version':'5.2.18','vulns':[]}]},
                      'os_scan':{'Metadata':{'ImageID':image['image_id']}},
                      'qualification':{'status':'PASS','image_id':'sha256:'+'c'*64,
                                       'probe':{'context_sha256':image['context_sha256']}},
                      'risk_review':{'scope':'local test fixture'}}
            evidence={}
            for key,value in contents.items():
                name=key+'.json';raw=json.dumps(value).encode();(root/name).write_bytes(raw)
                evidence[key]={'file':name,'sha256':hashlib.sha256(raw).hexdigest()}
            (root/'web-review.json').write_text(json.dumps(image|{'format':'gpu-rent-web-review-v1',
                'scope':'windows-loopback-cpu','decision':'approved-local-cpu','evidence':evidence}))
            with self.assertRaisesRegex(ValueError,'review'): deploy.load_web_image(root)

    def test_context_digest_is_identical_on_windows_and_linux_path_ordering(self):
        import hashlib
        from tools.jupyter_deploy import context_digest
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            (root/'a.txt').write_bytes(b'a');(root/'Z.txt').write_bytes(b'z')
            self.assertEqual(context_digest(root),hashlib.sha256(b'Z.txt\0z\0a.txt\0a\0').hexdigest())

    def test_context_change_during_build_does_not_get_a_valid_image_record(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        from docker.errors import ImageNotFound
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            client=Mock(); client.images.get.side_effect=ImageNotFound('not present')
            def build(**kwargs):
                (root/'web-context/config/jupyter_urls.py').write_text('modified during build')
                return Mock(id='sha256:'+'b'*64),[]
            client.images.build.side_effect=build
            with patch.object(deploy,'preflight'),self.assertRaisesRegex(ValueError,'context'):
                deploy.build_web(client,root)
            self.assertFalse((root/'web-image.json').exists())

    def test_prepared_context_change_invalidates_the_built_image_record(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        self.assertTrue(callable(getattr(deploy,'context_digest',None)),
                        'Build context must be bound to the immutable Image')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            record={'image_id':'sha256:'+'b'*64,'tag':'test-only',
                    'context_sha256':deploy.context_digest(root/'web-context')}
            (root/'web-image.json').write_text(json.dumps(record))
            self.assertEqual(deploy.load_web_image(root,require_review=False)['image_id'],
                             'sha256:'+'b'*64)
            (root/'web-context/config/jupyter_urls.py').write_text('changed after build')
            with self.assertRaisesRegex(ValueError,'context'):
                deploy.load_web_image(root,require_review=False)

    def test_unreviewed_image_cannot_be_started_even_with_matching_context(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        self.assertTrue(callable(getattr(deploy,'load_web_image',None)),
                        'Deployment must require real review evidence')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            (root/'web-image.json').write_text(json.dumps({'image_id':'sha256:'+'b'*64,
                'context_sha256':deploy.context_digest(root/'web-context')}))
            with self.assertRaisesRegex(ValueError,'review'):
                deploy.load_web_image(root)

    def test_current_engine_is_rejected_before_profile_or_any_mutation(self):
        from tools.jupyter_deploy import preflight
        class OldEngine:
            class api:
                base_url='http+docker://localnpipe'
            def info(self):
                return {'ServerVersion': '27.2.0', 'OSType': 'linux'}
        with self.assertRaisesRegex(ValueError, 'Engine >=28'):
            preflight(OldEngine())

    def test_unapproved_image_is_rejected_even_on_new_engine(self):
        from tools.jupyter_deploy import preflight
        class NewEngine:
            class api:
                base_url='http+docker://localnpipe'
            def info(self):
                return {'ServerVersion': '28.0.0', 'OSType': 'linux'}
        with tempfile.TemporaryDirectory() as temporary, self.assertRaisesRegex(ValueError, 'reviewed fixed'):
            preflight(NewEngine(), profile_path=Path(temporary) / 'missing.json')

    def test_deploy_claim_rejects_run_reuse_without_touching_original_database(self):
        from tools.prepare_jupyter import prepare
        from tools.jupyter_deploy import claim_deployment
        with tempfile.TemporaryDirectory() as temporary:
            result = prepare(Path(temporary) / 'runs')
            original = Path(temporary) / 'db.sqlite3'
            original.write_bytes(b'original database sentinel')
            claim_deployment(result['directory'])
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                claim_deployment(result['directory'])
            self.assertEqual(original.read_bytes(), b'original database sentinel')

    def test_web_has_no_publication_and_only_ingress_publishes_without_mounts(self):
        from tools.prepare_jupyter import prepare
        from tools.jupyter_deploy import web_arguments,ingress_arguments
        with tempfile.TemporaryDirectory() as temporary:
            result = prepare(Path(temporary) / 'runs')
            arguments = web_arguments(result, 'sha256:' + 'a' * 64)
            self.assertFalse(arguments.get('ports'))
            self.assertEqual(arguments['network'],result['backend_network'])
            ingress=ingress_arguments(result,'sha256:'+'a'*64,'172.30.0.2')
            self.assertEqual(ingress['ports'],{'8443/tcp':('127.0.0.1',8443)})
            self.assertFalse(ingress.get('volumes'))
            self.assertEqual(ingress['nano_cpus'],250000000)
            self.assertEqual(ingress['mem_limit'],134217728)
            self.assertEqual(ingress['pids_limit'],32)
            self.assertEqual(ingress['environment'],{'GPU_INGRESS_UPSTREAM':'172.30.0.2'})
            self.assertEqual(arguments['volumes'], {
                result['db_volume']: {'bind': '/state', 'mode': 'rw'},
                result['secret_volume']: {'bind': '/secrets', 'mode': 'ro'},
            })
            self.assertEqual(arguments['user'], '10001:10001')
            self.assertTrue(arguments['read_only'])
            self.assertEqual(arguments['cap_drop'], ['ALL'])
            self.assertEqual(arguments['environment']['GPU_JUPYTER_RUN_DIR'], '/state/' + Path(result['directory']).name)
            self.assertFalse(any(str(Path(temporary)) in str(value) for value in arguments['volumes']))

    def test_tampered_deployment_cannot_change_to_bind_mount_or_public_ip(self):
        from tools.prepare_jupyter import prepare
        from tools.jupyter_deploy import load_prepared
        with tempfile.TemporaryDirectory() as temporary:
            result = prepare(Path(temporary) / 'runs')
            manifest = Path(result['directory']) / 'deployment.json'
            for key, value in [('db_volume', 'C:/original/db.sqlite3'), ('origin', 'https://0.0.0.0:8443')]:
                modified = result | {key: value}
                manifest.write_text(json.dumps(modified))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    load_prepared(result['directory'])


if __name__ == '__main__':
    unittest.main()
