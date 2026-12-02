"""Python-only tests for the real archive gate, not an Apple compilation."""
import copy
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from ci.archive_fixed_sdk import check_settings, execute


class ArchiveSDKGate(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.developer = self.root / 'Xcode.app/Contents/Developer'
        self.sdk = self.developer / 'Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS15.5.sdk'
        self.sdk.mkdir(parents=True)
        self.env = {'MINIS_IOS_SDK_ROOT': str(self.sdk), 'DEVELOPER_DIR': str(self.developer)}
        self.report = self.root / 'report.json'
        self.rows = [{'target': name, 'buildSettings': {
            'PLATFORM_NAME': 'iphoneos', 'SDK_NAME': 'iphoneos15.5',
            'SDK_VERSION': '15.5', 'SDKROOT': str(self.sdk)}}
            for name in ('Hamster', 'HamsterKeyboard', 'SbxlmKeyboard')]

    def test_all_targets_checked(self):
        self.assertEqual(check_settings(self.rows, self.sdk),
                         ['Hamster', 'HamsterKeyboard', 'SbxlmKeyboard'])

    def test_scheme_only_settings_do_not_claim_extensions(self):
        self.assertEqual(check_settings(self.rows[:1], self.sdk), ['Hamster'])

    def test_wrong_sdk_and_platform_rejected_for_each_target(self):
        for target in range(3):
            for key, value in [('SDK_NAME', 'iphoneos18.5'), ('SDK_VERSION', '18.5'),
                               ('SDKROOT', '/missing/SDK'), ('PLATFORM_NAME', 'iphonesimulator')]:
                with self.subTest(target=target, key=key):
                    rows = copy.deepcopy(self.rows)
                    rows[target]['buildSettings'][key] = value
                    with self.assertRaises((ValueError, OSError)):
                        check_settings(rows, self.sdk)

    def test_absent_app_malformed_and_duplicate_rejected(self):
        for rows in ([], {}, [None], self.rows[1:], [self.rows[0]] * 2):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                check_settings(rows, self.sdk)

    def test_sdk_path_escape_rejected_before_xcodebuild(self):
        calls = []
        self.env['DEVELOPER_DIR'] = str(self.root / 'other')
        (self.root / 'other').mkdir()
        def run(*args, **kwargs):
            calls.append(args)
            raise AssertionError('must not run')
        self.assertEqual(execute(self.root / 'a.xcarchive', self.report, self.env, run), 2)
        self.assertEqual(calls, [])

    def test_probe_and_archive_have_identical_args_and_environment(self):
        calls = []
        def run(args, **kwargs):
            calls.append((args, kwargs))
            return subprocess.CompletedProcess(args, 0, json.dumps(self.rows), '')
        self.assertEqual(execute(self.root / 'a.xcarchive', self.report, self.env, run), 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0][:-2], calls[1][0])
        self.assertEqual(calls[0][1]['env'], calls[1][1]['env'])
        self.assertEqual(calls[1][1]['env']['XCBUILD_SKIP_RUN_DESTINATION_OVERRIDE'], 'YES')
        self.assertNotIn('XCBUILD_SKIP_RUN_DESTINATION_OVERRIDE', self.env)
        self.assertIn(f'SDKROOT={self.sdk}', calls[1][0])
        self.assertIn('TARGET_SETTINGS_PASS_NOT_ARCHIVE', self.report.read_text())

    def test_bad_probe_never_calls_archive(self):
        for status, output in [(70, ''), (0, 'not json'),
                                (0, json.dumps(self.rows).replace('15.5', '18.5'))]:
            with self.subTest(status=status, output=output[:20]):
                calls = []
                def run(args, **kwargs):
                    calls.append(args)
                    return subprocess.CompletedProcess(args, status, output, 'probe failure')
                self.assertEqual(execute(self.root / 'a.xcarchive', self.report, self.env, run), 2)
                self.assertEqual(len(calls), 1)
                self.assertEqual(json.loads(self.report.read_text())['status'], 'FAIL')

    def test_archive_failure_propagates_without_retry(self):
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0 if len(calls) == 1 else 65,
                                                json.dumps(self.rows), '')
        self.assertEqual(execute(self.root / 'a.xcarchive', self.report, self.env, run), 65)
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()
