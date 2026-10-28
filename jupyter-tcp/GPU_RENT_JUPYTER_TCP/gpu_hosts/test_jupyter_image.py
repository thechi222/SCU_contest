"""Image configuration is executable behavior, not Dockerfile string matching."""
import importlib.util
from pathlib import Path
import time
import unittest


class ImageConfigTests(unittest.TestCase):
    def load(self, filename):
        path = Path(__file__).resolve().parent.parent / 'docker/jupyter-cpu' / filename
        self.assertTrue(path.exists(), 'Fixed reviewed image runtime must exist')
        spec = importlib.util.spec_from_file_location('image_' + filename.replace('.', '_'), path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def record(self):
        return {'token': 'secret-marker-' + 't' * 43, 'runtime_id': 'a' * 32, 'rental_id': 7,
                'hostname': 'a' * 32 + '.nb.localhost', 'origin': 'https://' + 'a' * 32 + '.nb.localhost:8443',
                'deadline': time.time() + 3600}

    def test_private_config_rejects_unknown_options_and_invalid_identity(self):
        module = self.load('provision.py')
        self.assertEqual(module.validate_config(self.record())['rental_id'], 7)
        for change in ({'privileged': True}, {'token': ''}, {'rental_id': True},
                       {'hostname': 'attacker.example'}, {'origin': 'http://attacker/'},
                       {'deadline': time.time() - 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                module.validate_config(self.record() | change)

    def test_final_page_hook_removes_jupyter_token_and_selects_public_websocket(self):
        module = self.load('runtime.py')
        config = module.runtime_config(self.record())
        page = {'token': 'secret-marker-' + 't' * 43, 'baseUrl': '/', 'other': 'kept'}
        hook = config['tornado_settings']['page_config_hook']
        result = hook(object(), page)
        self.assertEqual(result['token'], '')
        self.assertEqual(result['wsUrl'], 'wss://' + 'a' * 32 + '.nb.localhost:8443')
        self.assertEqual(result['other'], 'kept')
        self.assertFalse(config['disable_check_xsrf'])
        self.assertEqual(config['allow_origin'], 'https://' + 'a' * 32 + '.nb.localhost:8443')
        self.assertNotEqual(config['allow_origin'], '*')
        self.assertFalse(config.get('jinja_template_vars'))
        self.assertEqual(config['websocket_url'], 'wss://' + 'a' * 32 + '.nb.localhost:8443')

    def test_log_redactor_covers_message_args_and_exception(self):
        import logging
        module = self.load('runtime.py')
        token = self.record()['token']
        redactor = module.TokenRedactor(token)
        try:
            raise RuntimeError(token)
        except RuntimeError:
            import sys
            record = logging.LogRecord('test', 40, 'private', 1, 'bad token=%s', (token,), sys.exc_info())
        redactor.filter(record)
        text = logging.Formatter('%(message)s').format(record)
        self.assertNotIn(token, text)
        self.assertIsNone(record.exc_info)

    def test_no_optional_extensions_or_terminal_server_are_enabled(self):
        module = self.load('runtime.py')
        config = module.runtime_config(self.record())
        self.assertEqual(config['root_dir'], '/workspace')
        self.assertFalse(config['terminals_enabled'])
        self.assertFalse(config['open_browser'])
        self.assertFalse(config['trust_xheaders'])

    def test_template_guard_overrides_after_namespace_creation_without_duplicate_kwargs(self):
        module = self.load('runtime.py')
        self.assertTrue(hasattr(module,'install_template_guard'))
        class Handler:
            @property
            def template_namespace(self):
                return dict(token='private-value', ws_url='ws://internal', other='kept')
        module.install_template_guard(Handler, self.record()['origin'])
        self.assertEqual(Handler().template_namespace,
            {'token':'','ws_url':'wss://'+'a'*32+'.nb.localhost:8443','other':'kept'})
