#!/usr/bin/env python3
"""Portable dependency guards; not a macOS/iOS compilation receipt."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'build-dependencies'))
import dependencies as dep
spec = importlib.util.spec_from_file_location('minis_builder', HERE / 'build-dependencies/build_macos.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class DependencyGuards(unittest.TestCase):
    def setUp(self):
        self.lock = dep.load_lock()

    def test_pinned_lock(self):
        self.assertEqual(len(self.lock['sources']), 16)
        self.assertEqual(self.lock['engines']['librime']['version'], '1.18.0')
        self.assertEqual(self.lock['engines']['librime-sbxlm']['source'], 'rime-sbxlm')
        adaptation = self.lock['engines']['librime-sbxlm']['adaptation']
        self.assertEqual(adaptation['base_source'], 'rime')
        self.assertRegex(adaptation['manifest_sha256'], r'^[0-9a-f]{64}$')

    def test_reject_sdk_substitution(self):
        lock = copy.deepcopy(self.lock)
        lock['toolchain']['iphoneos_sdk'] = '16.5'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'lock.json'
            p.write_text(json.dumps(lock))
            with self.assertRaises(dep.Failure):
                dep.load_lock(p)

    def test_offline_miss_never_fetches(self):
        with tempfile.TemporaryDirectory() as d:
            with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('network used')):
                with self.assertRaisesRegex(dep.Failure, 'Offline cache miss'):
                    dep.fetch_sources(self.lock, d, offline=True)

    def test_linux_preflight_rejects_before_commands(self):
        with patch.object(builder.platform, 'system', return_value='Linux'), \
             patch.object(builder, '_run', side_effect=AssertionError('command ran')):
            report = builder.toolchain_preflight(self.lock)
        self.assertEqual(report['status'], 'FAIL')
        self.assertIn('Darwin required', report['error'])

    def test_missing_work_cannot_return_success(self):
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / 'report.json'
            with patch.object(builder, 'toolchain_preflight', return_value={'status': 'PASS'}), \
                 patch.object(builder, 'fetch_sources', return_value=[]), \
                 patch.object(builder, 'source_api_check', return_value={'status': 'PASS'}):
                result = builder.main(['--cache', d, '--report', str(report), '--build'])
            self.assertEqual(result, 2)
            value = json.loads(report.read_text())
            self.assertEqual(value['frameworks_generated'], 0)
            self.assertEqual(value['ios_build'], 'NOT_RUN')
            self.assertFalse(value['builder_implemented'])

    def test_consumer_hash_drift_rejected(self):
        lock = copy.deepcopy(self.lock)
        name = next(iter(lock['abi_contract']['project_files']))
        lock['abi_contract']['project_files'][name] = '0' * 64
        with self.assertRaisesRegex(dep.Failure, 'Consumer changed'):
            dep.source_api_check(lock, Path('/unused'))

    def test_official_table_exactly_100_slots(self):
        header = dep.PROJECT / self.lock['abi_contract']['header']
        fields = dep.api_fields(header.read_text())
        self.assertEqual(len(fields), 101)
        self.assertFalse(any('(*replace_input)' in x for x in fields))


if __name__ == '__main__':
    unittest.main()
