"""Entrypoint for the fixed image. Secrets stay out of env, argv and logs."""
import importlib.util
import logging
import os
from pathlib import Path
import re
import sys
import time


class TokenRedactor(logging.Filter):
    def __init__(self, token):
        super().__init__()
        self._token = token

    def filter(self, record):
        try:
            value = record.getMessage().replace(self._token, '[secret]')
            value = re.sub(r'(?i)(token|authorization|cookie)([=:\s]+)[^\s"\']+', r'\1\2[secret]', value)
        except Exception:
            value = 'Runtime log details suppressed'
        record.msg, record.args = value, ()
        record.exc_info = record.exc_text = None
        return True


def install_template_guard(handler_class, origin):
    # Server2.21.1 constructs dict(token=..., **jinja_template_vars).
    # Overriding token in that config causes duplicate-key TypeError/HTTP500.
    # Replace only the rendered namespace AFTER its normal construction.
    original = handler_class.template_namespace.fget
    def safe_namespace(handler):
        value = original(handler)
        value.update(token='', ws_url=origin.replace('https://','wss://',1))
        return value
    handler_class.template_namespace = property(safe_namespace)


def runtime_config(record):
    public_ws = record['origin'].replace('https://', 'wss://', 1)
    def page_hook(handler, page_config):
        page_config['token'] = ''
        page_config['appendToken'] = False
        page_config['wsUrl'] = public_ws
        return page_config
    return {
        'ip': '0.0.0.0', 'port': 8888, 'port_retries': 0,
        'root_dir': '/workspace', 'base_url': '/', 'default_url': '/lab',
        'open_browser': False, 'allow_root': False,
        'allow_remote_access': False, 'local_hostnames': [record['hostname'], 'localhost'],
        'allow_origin': record['origin'], 'allow_origin_pat': '',
        'disable_check_xsrf': False, 'trust_xheaders': False,
        'allow_unauthenticated_access': False, 'terminals_enabled': False,
        'websocket_url': public_ws,
        'cookie_options': {'secure': True, 'samesite': 'Strict'},
        'tornado_settings': {'page_config_hook': page_hook},
        'jpserver_extensions': {'jupyterlab': True, 'jupyter_server_terminals': False,
                                'notebook_shim': False, 'jupyter_lsp': False},
        'log_level': 'ERROR',
    }


def main():
    path = Path(__file__).with_name('provision.py')
    spec = importlib.util.spec_from_file_location('private_provision', path)
    provision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(provision)
    timeout = time.monotonic() + 120
    while True:
        try:
            record = provision.load_config()
            break
        except (OSError, ValueError):
            if time.monotonic() >= timeout:
                print('Runtime configuration did not arrive', file=sys.stderr)
                return 1
            time.sleep(0.1)
    redactor = TokenRedactor(record['token'])
    original_factory = logging.getLogRecordFactory()
    def factory(*args, **kwargs):
        value = original_factory(*args, **kwargs)
        redactor.filter(value)
        return value
    logging.setLogRecordFactory(factory)
    logging.basicConfig(level=logging.ERROR)
    os.environ.update(HOME='/home/runtime', JUPYTER_RUNTIME_DIR='/run/jupyter',
                      JUPYTER_CONFIG_DIR='/home/runtime/.jupyter',
                      IPYTHONDIR='/home/runtime/.ipython', PYTHONDONTWRITEBYTECODE='1')
    from traitlets.config import Config
    from jupyter_server.serverapp import ServerApp
    from jupyter_server.base.handlers import JupyterHandler
    install_template_guard(JupyterHandler, record['origin'])
    config = Config()
    for key, value in runtime_config(record).items():
        config.ServerApp[key] = value
    config.IdentityProvider.token = record['token']
    config.KernelSpecManager.allowed_kernelspecs = {'python3'}
    config.LabApp.extension_manager = 'readonly'
    config.LabApp.default_locale = 'en'
    config.LabApp.tornado_settings = {'page_config_hook': runtime_config(record)['tornado_settings']['page_config_hook']}
    try:
        server = ServerApp.instance(config=config)
        # This field is not configurable through traitlets in Server2.21.1.
        # Set before start: open_browser=False alone still writes a token HTML file.
        server.no_browser_open_file = True
        # ExtensionApp's own CLI parsing takes place after ServerApp config load.
        server.initialize(['--LabApp.extension_manager=readonly','--LabApp.log_level=ERROR'])
        server.start()
    except Exception:
        print('Runtime server failed', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
