"""Exercise archive SDK fallback isolation without a Mac or SDK download."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ci.register_archive_sdk import select_only_device_sdk


class DeviceSDKIsolation(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.registry = self.root / 'SDKs'
        self.registry.mkdir()
        self.stock = self.registry / 'iPhoneOS18.5.sdk'
        self.target = self.registry / 'iPhoneOS15.5.sdk'
        self.stock.mkdir()
        self.target.mkdir()
        self.alias = self.registry / 'iPhoneOS.sdk'
        self.alias.symlink_to(self.stock.name)
        self.quarantine = self.root / 'stock-device-sdk'

    def test_selection_is_not_used_to_remove_destination_sdk(self):
        import ast
        import inspect
        from ci.register_archive_sdk import setup
        tree = ast.parse(inspect.getsource(setup))
        calls = {n.func.id for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertNotIn('select_only_device_sdk', calls)

    def select(self):
        select_only_device_sdk(self.registry, self.target, self.quarantine, '18.5')

    def test_legacy_isolation_helper_still_fails_closed(self):
        pinned = self.target / 'SDKSettings.plist'
        pinned.write_bytes(b'pinned bytes')
        self.select()
        self.assertEqual(self.alias.resolve(strict=True), self.target)
        self.assertEqual(set(self.registry.glob('*.sdk')), {self.alias, self.target})
        self.assertTrue(self.quarantine.is_dir())
        self.assertEqual(pinned.read_bytes(), b'pinned bytes')

    def test_accepts_versioned_alias_layout(self):
        self.alias.unlink()
        self.stock.rename(self.alias)
        self.stock.symlink_to(self.alias.name)
        self.select()
        self.assertEqual(self.alias.resolve(strict=True), self.target)
        self.assertFalse(self.stock.is_symlink())

    def test_rejects_unexpected_device_sdk_before_modifying_registry(self):
        (self.registry / 'iPhoneOS19.0.sdk').mkdir()
        with self.assertRaisesRegex(ValueError, 'layout'):
            self.select()
        self.assertEqual(self.alias.resolve(strict=True), self.stock)
        self.assertFalse(self.quarantine.exists())

    def test_rejects_alias_escaping_the_private_registry(self):
        self.alias.unlink()
        outside = self.root / self.stock.name
        outside.mkdir()
        self.alias.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'layout'):
            self.select()
        self.assertTrue(outside.is_dir())
        self.assertTrue(self.stock.is_dir())


if __name__ == '__main__':
    unittest.main()
