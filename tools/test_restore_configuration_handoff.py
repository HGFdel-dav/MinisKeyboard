#!/usr/bin/env python3
"""Throw/cancel handoff model and Swift source contracts; NOT Swift execution."""
from pathlib import Path
import tempfile
import unittest
from test_restore_configuration_replay import Replay

ROOT = Path(__file__).resolve().parents[1]
VM = 'Packages/HamsteriOS/Sources/ViewModel/'
BACKUP = VM + 'Backup/BackupViewModel.swift'
SETTINGS = VM + 'Settings/SettingsViewModel.swift'
FINDER = VM + 'Finder/FinderViewModel.swift'
IMPORT = VM + 'InputSchema/InputSchemaViewModel.swift'
RIME = VM + 'RIME/RimeViewModel.swift'
DEPLOY_INTENT = 'Hamster/Shortcuts/Actions/RimeDeployBackgroundIntent.swift'
SYNC_INTENT = 'Hamster/Shortcuts/Actions/RimeSyncIntent.swift'
PATHS = (BACKUP, SETTINGS, FINDER, IMPORT, RIME, DEPLOY_INTENT, SYNC_INTENT)

def block(source, marker):
    """Balanced braces for these fixed source regions (not a Swift parser)."""
    start = source.index('{', source.index(marker))
    depth = 1
    end = start + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start + 1:end - 1]

def contracts(s):
    """Checks are explicitly source-only; return every independently checked item."""
    checks = {}
    def body(path, marker):
        try:
            return block(s[path], marker)
        except (ValueError, IndexError):
            return ''
    h = body(BACKUP, 'public static func withRestoredConfigurationHandoff<T>')
    checks['helper_deferred_conditional_handoff'] = (
        'defer {' in h and 'if let latestPublished {' in h and
        'configuration = latestPublished' in h and
        h.find('defer {') < h.find('return try operation {'))
    checks['helper_captures_only_successful_return'] = (
        'let restored = try publishPendingRestoredConfiguration()\n'
        '      if let restored { latestPublished = restored }\n'
        '      return restored' in h and 'try?' not in h)
    checks['helper_never_captures_old_snapshot'] = (
        'var latestPublished: HamsterConfiguration?' in h and
        'shared.configuration\n' not in h and 'await ' not in h)
    regions = [
        ('backup', BACKUP, 'func backup()'),
        ('finder_copy', FINDER, 'func copyAppGroupDictFileToAppDocument()'),
        ('finder_override', FINDER, 'func overrideAppDocument()'),
        ('import', IMPORT, 'private func importZipFile('),
        ('deploy', RIME, 'func rimeDeploy()'),
        ('sync', RIME, 'func rimeSync()'),
        ('settings', SETTINGS, 'func loadAppData('),
        ('deploy_intent', DEPLOY_INTENT, 'func perform()'),
        ('sync_intent', SYNC_INTENT, 'func perform()'),
    ]
    for name, path, marker in regions:
        b = body(path, marker)
        count = 2 if name in ('import', 'settings') else 1
        checks[name + '_handoff_boundaries'] = b.count('withRestoredConfigurationHandoff { publish in') == count
        # No lease in the caller outside this synchronous boundary for local
        # operations; RIME entry points own/release their internal lease.
        if name in ('backup', 'finder_copy', 'finder_override', 'import'):
            w = block(b, 'withRestoredConfigurationHandoff') if 'withRestoredConfigurationHandoff' in b else ''
            checks[name + '_lease_inside_boundary'] = (
                'RimeDataLease(shared: false' in w and
                ('defer { dataLease.release() }' in w or 'defer { lease.release() }' in w) and
                '_ = try publish()' in w and 'await ' not in w)
        if name not in ('backup', 'finder_copy', 'finder_override'):
            checks[name + '_publisher_forwarded'] = b.count('restoredConfiguration: publish') == (2 if name == 'settings' else 1)
    d = body(RIME, 'func rimeDeploy()')
    checks['deploy_success_before_log_suspension'] = (
        d.find('configuration = hamsterConfiguration') >= 0 and
        d.find('configuration = hamsterConfiguration') < d.find('await checkRimeLogger'))
    i = body(IMPORT, 'private func importZipFile(')
    checks['import_snapshot_after_hud'] = (
        i.find('await ProgressHUD.animate("方案部署中') >= 0 and
        i.find('await ProgressHUD.animate("方案部署中') < i.find('var hamsterConfiguration = HamsterAppDependencyContainer.shared.configuration'))
    checks['reset_does_not_replay_restore'] = (
        'withRestoredConfigurationHandoff' not in body(RIME, 'func rimeRest()') and
        'resetHamsterConfiguration()' in body(RIME, 'func rimeRest()'))
    return checks

class Cancelled(Exception):
    pass

class Harness:
    def __init__(self, replay):
        self.replay = replay
        self.memory = {'v': 'old'}
        self.held = False
        self.events = []

    def handoff(self, operation):
        latest = None
        def publish(fail=None):
            nonlocal latest
            restored = self.replay.publish(fail)
            if restored is not None:
                latest = restored
            return restored
        try:
            return operation(publish)
        finally:
            if latest is not None:
                assert not self.held, 'handoff under lease'
                self.events.append('handoff')
                self.memory = latest

    def maintenance(self, publish, fault=None, later=None):
        self.held = True
        self.events.append('acquire')
        try:
            publish(fault)
            if later:
                raise later('post-publish')
        finally:
            self.held = False
            self.events.append('release')

class HandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.replay = Replay(Path(temp.name))
        self.h = Harness(self.replay)

    def test_post_publish_throw_and_cancel_release_then_handoff(self):
        for error in (ValueError, Cancelled):
            with self.subTest(error=error.__name__):
                self.replay.marker.write_text('1')
                self.h.events.clear()
                with self.assertRaises(error):
                    self.h.handoff(lambda p: self.h.maintenance(p, later=error))
                self.assertFalse(self.replay.marker.exists())
                self.assertEqual(self.h.memory, {'v': 'restored'})
                self.assertEqual(self.h.events, ['acquire', 'release', 'handoff'])

    def test_partial_publisher_failure_is_not_handoff(self):
        for fault in ('save_app', 'read_app', 'save_merged', 'read_merged', 'flush', 'remove'):
            with self.subTest(fault=fault):
                self.h.events.clear()
                self.h.memory = {'v': 'latest UI'}
                with self.assertRaises(ValueError):
                    self.h.handoff(lambda p: self.h.maintenance(p, fault=fault))
                self.assertTrue(self.replay.marker.exists())
                self.assertEqual(self.h.memory, {'v': 'latest UI'})
                self.assertEqual(self.h.events, ['acquire', 'release'])

    def test_nil_publisher_never_writes_old_snapshot(self):
        self.replay.marker.unlink()
        for error in (None, ValueError, Cancelled):
            self.h.memory = {'v': 'newer UI'}
            try:
                self.h.handoff(lambda p: self.h.maintenance(p, later=error))
            except (ValueError, Cancelled):
                pass
            self.assertEqual(self.h.memory, {'v': 'newer UI'})
            self.assertNotIn('handoff', self.h.events)

    def test_multiple_publish_keeps_latest_success_even_if_next_nil_or_throws(self):
        def operation(p):
            p()
            self.assertIsNone(p())
            self.replay.marker.write_text('1')
            self.replay.expected = {'v': 'second'}
            p()
            self.replay.marker.write_text('1')
            p('flush')
        with self.assertRaises(ValueError):
            self.h.handoff(operation)
        self.assertEqual(self.h.memory, {'v': 'second'})
        self.assertTrue(self.replay.marker.exists())

    def test_success_output_then_later_ui_edit_is_not_deferred_overwrite(self):
        self.h.handoff(lambda p: self.h.maintenance(p))
        self.h.memory = {'v': 'deployment output'}
        # A subsequent HUD/logger await may allow newer UI input. There is no
        # late function-level handoff defer left to overwrite it.
        self.h.memory = {'v': 'newer UI'}
        self.assertEqual(self.h.events[-2:], ['release', 'handoff'])
        self.assertEqual(self.h.memory, {'v': 'newer UI'})

class HandoffSourceTests(unittest.TestCase):
    def sources(self, root=ROOT):
        return {p: (root / p).read_text() for p in PATHS}

    def test_all_throwing_exit_source_contracts(self):
        checks = contracts(self.sources())
        self.assertTrue(all(checks.values()), checks)

    def test_pre_fix_sources_are_rejected(self):
        before = ROOT.parent / 'reviews/restore-maintenance-20261201/throwing-exit-before'
        checks = contracts(self.sources(before))
        rejected = [k for k, ok in checks.items() if not ok]
        print('BEFORE_REJECTED:', ', '.join(rejected))
        self.assertIn('helper_deferred_conditional_handoff', rejected)
        for key in ('backup', 'finder_copy', 'finder_override', 'import', 'deploy',
                    'sync', 'settings', 'deploy_intent', 'sync_intent'):
            self.assertIn(key + '_handoff_boundaries', rejected)

    def test_handoff_mutants_are_rejected(self):
        base = self.sources()
        mutants = []
        for path in PATHS:
            broken = dict(base)
            broken[path] = broken[path].replace('withRestoredConfigurationHandoff { publish in',
                                               'missingHandoff { publish in', 1)
            mutants.append(('drop-boundary:' + path, broken))
        for name, old, new in (
            ('no-defer', '    defer {\n      if let latestPublished {', '    do {\n      if let latestPublished {'),
            ('nil-overwrites-ui', 'if let latestPublished {', 'if let latestPublished = latestPublished ?? HamsterConfiguration() {'),
            ('swallow-publish-error', 'let restored = try publishPendingRestoredConfiguration()',
             'let restored = try? publishPendingRestoredConfiguration()'),
        ):
            broken = dict(base)
            broken[BACKUP] = broken[BACKUP].replace(old, new, 1)
            mutants.append((name, broken))
        for name, sources in mutants:
            with self.subTest(mutant=name):
                rejected = [k for k, ok in contracts(sources).items() if not ok]
                self.assertTrue(rejected, name)
                print('MUTANT_REJECTED:', name, ', '.join(rejected))

    def test_existing_restore_and_launch_safe_exits_remain(self):
        s = self.sources()
        restore = block(s[BACKUP], 'func restore(fileInfo:')
        # Already-correct restore retains the most recent successful publish,
        # releases explicitly on success and unwinds its lease before catch.
        self.assertIn('defer { dataLease.release() }', restore)
        self.assertEqual(restore.count('configuration = latestRestored'), 2)
        self.assertLess(restore.index('dataLease.release()\n'),
                        restore.index('configuration = latestRestored'))
        catch = restore[restore.index('    } catch {'):]
        self.assertLess(catch.index('configuration = latestRestored'), catch.index('await '))
        launch = block(s[SETTINGS], 'func loadAppData(')
        self.assertIn('restoredAtLaunch = try diagnostics.perform(.restoredConfiguration) { try BackupViewModel.publishPendingRestoredConfiguration() }\n    }\n'
                      '    if let restoredAtLaunch {', launch)

    def test_reset_marker_semantics_stay_separate(self):
        # Reset stages only complete existing DB units, then bundled non-DBs.
        # A local pending marker is not a DB unit, so a committed reset discards
        # it with old non-DB config; before commit, no publisher consumes it.
        fm = (ROOT / 'Packages/HamsterKit/Sources/Extensions/FileManager+.swift').read_text()
        reset = block(fm, 'static func resetSandboxRimeDataPreservingDictionaries()')
        self.assertEqual(reset.count('mode: .importReplacingNonDatabases'), 2)
        self.assertIn('try replaceRimeDataTrees(', reset)
        stage = (ROOT / 'Packages/HamsterKit/Sources/Extensions/RimeUserDatabaseFiles.swift').read_text()
        self.assertIn('case .importReplacingNonDatabases = mode', stage)
        context = (ROOT / 'Packages/HamsterKeyboardKit/Sources/RimeContext/RimeContext.swift').read_text()
        reset_context = block(context, 'func restRime()')
        self.assertNotIn('restoredConfiguration', reset_context)
        self.assertIn('try FileManager.resetSandboxRimeDataPreservingDictionaries()', reset_context)

if __name__ == '__main__':
    unittest.main(verbosity=2)
