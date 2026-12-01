#!/usr/bin/env python3
"""Offline tests of gate accounting; no native tests are claimed here."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
path = Path(__file__).resolve().parents[1] / 'check_rime_input_native.py'
spec = importlib.util.spec_from_file_location('rime_gate', path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class NativeGateTests(unittest.TestCase):
    def successful_log(self):
        return '\n'.join(f"Test Case '-[RimeKitTests.{name}]' passed (0.01 seconds)." for name in gate.NATIVE_NAMES) + '\nExecuted 5 tests, with 0 failures (0 unexpected)\n'

    def testPositiveFiveNamedTests(self):
        self.assertTrue(gate.native_log_ok(self.successful_log(), 0))

    def testZeroTestsCannotPass(self):
        self.assertFalse(gate.native_log_ok('Executed 0 tests, with 0 failures', 0))

    def testCountsWithoutNamedTestsCannotPass(self):
        self.assertFalse(gate.native_log_ok('Executed 5 tests, with 0 failures', 0))

    def testNamedTestsWithoutCountsCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log().split('Executed')[0], 0))

    def testNonzeroExitCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log(), 65))

    def testFailedTestCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log().replace('0 failures', '1 failures'), 0))

    def testSkippedTestCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log() + '1 skipped', 0))

    def testMissingEngineTestCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log().replace('testRequiredRealEngineInputReplacement', 'unrelated'), 0))

    def testExtraTestsCannotPass(self):
        self.assertFalse(gate.native_log_ok(self.successful_log().replace('Executed 5', 'Executed 6'), 0))

    def testMissingNativeToolIsRequiredFailure(self):
        with patch.object(gate.shutil, 'which', return_value=None):
            result, code = gate.native_check(Path('/unused'), 'RimeKit-Package', 'platform=iOS Simulator,OS=15.5')
        self.assertEqual(code, 2)
        self.assertEqual(result['status'], 'NOT_RUN_MISSING_REQUIRED_TOOLS')
        self.assertEqual(result['tests_run'], 0)
        self.assertEqual(result['real_rime'], 'NOT_RUN')

if __name__ == '__main__':
    unittest.main()
