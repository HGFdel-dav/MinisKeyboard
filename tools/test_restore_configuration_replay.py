#!/usr/bin/env python3
"""Portable replay/fault model + source contract checks, NOT native Swift tests."""
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BACKUP = ROOT / 'Packages/HamsteriOS/Sources/ViewModel/Backup/BackupViewModel.swift'
SETTINGS = ROOT / 'Packages/HamsteriOS/Sources/ViewModel/Settings/SettingsViewModel.swift'

class Replay:
    def __init__(self, root):
        self.marker = root / 'pending'
        self.marker.write_text('1')
        self.store = {'app': {'v': 'old'}, 'merged': {'v': 'old'}}
        self.expected = {'v': 'restored'}
        self.applied = None
        self.events = []

    def publish(self, fail=None):
        if not self.marker.exists():
            return None
        if self.marker.read_text() != '1':
            raise ValueError('marker')
        for key in ('app', 'merged'):
            self.events.append('save_' + key)
            if fail == 'save_' + key:
                raise ValueError(fail)
            self.store[key] = dict(self.expected)
            readback = {'v': 'stale'} if fail == 'read_' + key else self.store[key]
            if json.dumps(readback, sort_keys=True) != json.dumps(self.expected, sort_keys=True):
                raise ValueError('stale read')
        if fail in ('flush', 'remove'):
            raise ValueError(fail)
        self.marker.unlink()
        self.applied = dict(self.expected)
        return self.applied

class RestoreConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.replay = Replay(Path(self.temp.name))

    def test_success_consumes_marker(self):
        self.assertEqual(self.replay.publish(), {'v': 'restored'})
        self.assertFalse(self.replay.marker.exists())

    def test_failures_retain_marker_then_relaunch_retries(self):
        for fault in ('save_app', 'read_app', 'save_merged', 'read_merged', 'flush', 'remove'):
            with self.subTest(fault=fault):
                self.replay.marker.write_text('1')
                self.replay.applied = None
                with self.assertRaises(ValueError):
                    self.replay.publish(fault)
                self.assertTrue(self.replay.marker.exists())
                self.assertIsNone(self.replay.applied)
                self.assertEqual(self.replay.publish(), {'v': 'restored'})

    def test_replay_is_idempotent(self):
        self.replay.publish()
        before = dict(self.replay.store)
        self.assertIsNone(self.replay.publish())
        self.assertEqual(before, self.replay.store)

    def test_bad_marker_never_publishes(self):
        self.replay.marker.write_text('bad')
        with self.assertRaises(ValueError):
            self.replay.publish()
        self.assertEqual(self.replay.events, [])
        self.assertTrue(self.replay.marker.exists())

    def test_swift_readback_checks_and_flush_precede_consumption(self):
        s = BACKUP.read_text().split('public static func publishPendingRestoredConfiguration()', 1)[1]
        marks = ['saveAppConfigurationToUserDefaults(config)', 'verifyRestoredConfiguration(config, savedApp)',
                 'saveToUserDefaults(restored)', 'verifyRestoredConfiguration(restored, savedMerged)',
                 'UserDefaults.hamster.synchronize()', 'try fm.removeItem(at: marker)',
                 'applicationConfiguration = config']
        indices = [s.index(m) for m in marks]
        self.assertEqual(indices, sorted(indices))
        self.assertIn('encoder.outputFormatting = [.sortedKeys]', s)
        self.assertIn('encoder.encode(expected) == encoder.encode(actual)', s)

    def test_swift_normal_launch_retries_before_first_run_guard(self):
        s = SETTINGS.read_text().split('func loadAppData(diagnostics: RimeInitializationDiagnostics) async throws {', 1)[1]
        marks = ['RimeDataLease(shared: false', 'defer { dataLease.release() }',
                 'recoverRimeDataTransactions()', 'publishPendingRestoredConfiguration()',
                 'configuration = restoredAtLaunch', 'guard UserDefaults.standard.isFirstRunning']
        indices = [s.index(m) for m in marks]
        self.assertEqual(indices, sorted(indices))

    def test_swift_restore_stages_before_cancel_and_commit(self):
        s = BACKUP.read_text().split('func restore(fileInfo:', 1)[1].split('/// 修改备份', 1)[0]
        marks = ['makeRimeUserDataStage(', 'try Task.checkCancellation()',
                 'try FileManager.replaceRimeDataTrees(', 'filesCommitted = true']
        self.assertEqual([s.index(m) for m in marks], sorted(s.index(m) for m in marks))
        self.assertNotIn('selectRestoreFileURL.remove', s)

if __name__ == '__main__':
    # Include the neighboring throwing-exit model/source guards in the existing
    # portable regression entry point. Neither suite executes Swift.
    from test_restore_configuration_handoff import HandoffTests, HandoffSourceTests
    unittest.main(verbosity=2)
