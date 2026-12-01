#!/usr/bin/env python3
"""Minimal CLI wiring tests; no Apple subprocesses."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE/'build-dependencies'))
spec = importlib.util.spec_from_file_location('marisa_entry', HERE/'build-dependencies/build_macos.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class MarisaEntryTests(unittest.TestCase):
    def invoke(self, extra, toolchain='PASS', api='PASS', fail=False):
        with tempfile.TemporaryDirectory() as d:
            report = Path(d)/'report.json'
            argv = ['--cache', d, '--report', str(report), '--build-marisa'] + extra
            with patch.object(b, 'toolchain_preflight', return_value={'status': toolchain}), \
                 patch.object(b, 'source_api_check', return_value={'status': api}), \
                 patch.object(b, 'fetch_sources', return_value=[]), \
                 patch.object(b, 'MarisaIOSBuilder') as builder, \
                 contextlib.redirect_stdout(io.StringIO()):
                builder.return_value.run.return_value = {
                    'status': 'MARISA_IOS_SLICES_BUILT', 'scope': 'MARISA_IOS_ONLY'}
                if fail: builder.return_value.run.side_effect = RuntimeError('test interruption')
                rc = b.main(argv)
                return rc, json.loads(report.read_text()), builder.call_count

    def test_success_is_partial_only(self):
        rc, report, calls = self.invoke(['--work', '/unused-fresh-work'])
        self.assertEqual((rc, calls), (0, 1))
        self.assertEqual(report['scope'], 'MARISA_IOS_ONLY')
        self.assertEqual(report['ios_build'], 'PARTIAL_STATIC_LIBRARIES_ONLY')
        self.assertEqual(report['frameworks_generated'], 0)
        self.assertFalse(report['builder_implemented'])

    def test_missing_work(self):
        rc, report, calls = self.invoke([])
        self.assertEqual((rc, calls), (2, 0))
        self.assertIn('--work is required', report['error'])

    def test_failed_gate_never_calls_builder(self):
        for tc, api in [('FAIL', 'PASS'), ('PASS', 'BLOCKED')]:
            with self.subTest(tc=tc, api=api):
                rc, report, calls = self.invoke(['--work', '/unused'], tc, api)
                self.assertEqual((rc, calls), (2, 0))
                self.assertEqual(report['status'], 'BLOCKED')

    def test_builder_failure_is_retained(self):
        rc, report, calls = self.invoke(['--work', '/unused'], fail=True)
        self.assertEqual((rc, calls), (2, 1))
        self.assertEqual(report['status'], 'FAIL')
        self.assertIn('test interruption', report['error'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
