"""An asset namespace called docker is not the installed Docker SDK."""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


class SetupReached(Exception):
    pass


class WebBootstrapTests(unittest.TestCase):
    def run_with_spec(self, spec):
        path=Path(__file__).resolve().parent.parent/'docker/web/serve.py'
        module_spec=importlib.util.spec_from_file_location('web_bootstrap_under_test',path)
        module=importlib.util.module_from_spec(module_spec)
        with patch.object(sys,'path',list(sys.path)):
            module_spec.loader.exec_module(module)
            paths=Mock(); paths.exists.return_value=False; paths.read_text.return_value='0'
            django=Mock(); django.setup.side_effect=SetupReached()
            with patch.object(module.importlib.util,'find_spec',return_value=spec), \
                    patch.object(module,'Path',return_value=paths), \
                    patch.dict(sys.modules,{'django':django}), \
                    patch.dict(module.os.environ,{},clear=True):
                module.main()

    def test_source_asset_namespace_does_not_prevent_secure_web_bootstrap(self):
        namespace=importlib.machinery.ModuleSpec('docker',loader=None,is_package=True)
        namespace.submodule_search_locations=['/app/docker']
        with self.assertRaises(SetupReached):
            self.run_with_spec(namespace)

    def test_an_installed_docker_package_still_blocks_web_bootstrap(self):
        package=importlib.machinery.ModuleSpec('docker',loader=Mock(),origin='/site-packages/docker/__init__.py')
        with self.assertRaisesRegex(RuntimeError,'Web isolation checks failed'):
            self.run_with_spec(package)

    def test_an_unexpected_namespace_still_blocks_web_bootstrap(self):
        namespace=importlib.machinery.ModuleSpec('docker',loader=None,is_package=True)
        namespace.submodule_search_locations=['/unexpected/docker']
        with self.assertRaisesRegex(RuntimeError,'Web isolation checks failed'):
            self.run_with_spec(namespace)
