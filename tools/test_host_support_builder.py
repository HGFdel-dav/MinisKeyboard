#!/usr/bin/env python3
"""Portable orchestration regressions. ALL compiler outputs are FAKE.

No subprocess, network, Apple SDK or actual dictionary compilation is used.
Passing these tests is NOT evidence of a successful macOS/iOS build.
"""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS / 'build-dependencies'))
import host_support as hs
from dependencies import Failure, PROJECT, load_lock, digest
from build_macos import create_shared_support

CONFIGS = ('hk2s hk2sp hk2t jp2t s2hk s2hkp s2t s2tw s2twp t2hk '
           't2jp t2s t2tw tw2s tw2sp tw2t').split()


class HostSupportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.lock = load_lock()
        self.tc = dict(self.lock['toolchain'], status='PASS')
        self.api = {'status': 'PASS', 'engines': {
            k: {'status': 'PASS'} for k in self.lock['engines']}}
        self.calls = []
        self.fault = None
        self.sdk = self.base / 'sdk'
        self.sdk.mkdir()
        self.cc = self.base / 'clang'
        self.cc.touch()
        self.cxx = self.base / 'clang++'
        self.cxx.touch()
        for target, value in (
            ('platform.system', 'Darwin'), ('platform.machine', 'arm64'),
            ('fetch_sources', []), ('source_api_check', self.api)):
            p = patch('host_support.' + target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.extract = patch('host_support.extract_source', side_effect=self.fake_extract)
        self.extract.start()
        self.addCleanup(self.extract.stop)
        self.builder = hs.HostSupportBuilder(self.lock, self.base / 'cache',
                                            self.base / 'work', self.tc,
                                            self.api, runner=self.runner)

    def fake_extract(self, cache, spec, dst):
        dst.mkdir(parents=True)
        if spec['id'] == 'opencc':
            marisa = dst / 'deps/marisa-0.3.1/CMakeLists.txt'
            marisa.parent.mkdir(parents=True)
            marisa.write_text('# FAKE source fixture')
            configs = dst / 'data/config'
            configs.mkdir(parents=True)
            for name in CONFIGS:
                (configs / (name + '.json')).write_text(json.dumps({
                    'name': name, 'dict': {'file': 'STCharacters.ocd2'}}))
        elif spec['id'] == 'prelude':
            for name in ('default.yaml', 'key_bindings.yaml', 'punctuation.yaml', 'symbols.yaml'):
                (dst / name).write_text('schema_list: []\n' if name == 'default.yaml' else '# fake\n')
        elif spec['id'] == 'essay':
            (dst / 'essay.txt').write_text('FAKE essay\n')
        elif spec['id'] == 'emoji':
            for name in ('emoji.json', 'emoji_word.txt', 'emoji_category.txt'):
                (dst / name).write_text('{}' if name.endswith('.json') else 'FAKE\n')
        return dst

    def runner(self, argv, **kwargs):
        self.calls.append(argv)
        if '--build' in argv:
            if isinstance(self.fault, BaseException):
                raise self.fault
            if self.fault == 'nonzero':
                return subprocess.CompletedProcess(argv, 7, 'fake stdout', 'fake compiler error')
            if '--target' in argv and 'opencc_dict' in argv:
                tool = self.builder.build / 'src' / 'tools' / 'opencc_dict'
                tool.parent.mkdir(parents=True, exist_ok=True)
                tool.write_bytes(b'fake tool')
        out = ''
        if argv == ['xcodebuild', '-version']:
            out = 'Xcode 16.4\nBuild version 16F6'
            if self.fault == 'xcode':
                out = 'Xcode 99.0\nBuild version BAD'
        elif argv == ['cmake', '--version']:
            out = 'cmake version ' + ('99.0' if self.fault == 'cmake' else '3.31.5')
        elif '--show-sdk-version' in argv:
            out = '15.5'
            if self.fault == 'sdk':
                out = '99.0'
        elif '--show-sdk-path' in argv:
            out = 'relative/sdk' if self.fault == 'sdkpath' else str(self.sdk)
        elif '--find' in argv:
            out = str(self.cxx if argv[-1] == 'clang++' else self.cc)
        elif '--install' in argv:
            data = self.builder.install / 'share/opencc'
            data.mkdir(parents=True)
            for name in self.lock['shared_support']['expected_opencc_ocd2']:
                (data / name).write_bytes(b'FAKE NOT AN OPENCC DICTIONARY')
            for name in CONFIGS:
                shutil.copyfile(self.builder.sources / 'opencc/data/config' / (name + '.json'),
                                data / (name + '.json'))
            if self.fault == 'missing':
                (data / 'STCharacters.ocd2').unlink()
            elif self.fault == 'empty':
                (data / 'STCharacters.ocd2').write_bytes(b'')
            elif self.fault == 'nested':
                (data / 'nested').mkdir()
                (data / 'STCharacters.ocd2').rename(data / 'nested/STCharacters.ocd2')
            elif self.fault == 'symlink':
                (data / 'evil.json').symlink_to(data / 't2s.json')
            elif self.fault == 'config':
                (data / 't2s.json').write_text('{}')
            elif self.fault == 'missingconfig':
                (data / 't2s.json').unlink()
        return subprocess.CompletedProcess(argv, 0, out, '')

    def run_builder(self, callback=create_shared_support):
        return self.builder.run('a' * 64, callback, PROJECT)

    def receipt(self):
        return json.loads((self.builder.work / 'host-support-receipt.json').read_text())

    def test_success_fake_outputs_real_packager(self):
        result = self.run_builder()
        self.assertEqual(result['status'], 'HOST_SUPPORT_BUILT_AND_VERIFIED')
        self.assertEqual(result['validation']['opencc_ocd2_count'], 22)
        self.assertFalse(result['validation']['rime_schemas_deployed'])
        self.assertEqual(result['frameworks_generated'], 0)
        self.assertEqual(result['ios_build'], 'NOT_RUN')
        configure = next(c for c in self.calls if '-S' in c)
        self.assertIn('-DUSE_SYSTEM_MARISA=OFF', configure)
        self.assertIn('-DFETCHCONTENT_FULLY_DISCONNECTED=ON', configure)
        self.assertIn('-DBUILD_OPENCC_JIEBA_PLUGIN=OFF', configure)
        self.assertIn('-DOPENCC_DICT_FORMAT=ocd2', configure)
        self.assertIn('-DCMAKE_INSTALL_DATAROOTDIR=share', configure)
        self.assertTrue(all(c['status'] == 'PASS' for c in self.receipt()['commands']))
        self.assertEqual(self.builder.env['CMAKE_GENERATOR'], 'Unix Makefiles')
        with self.assertRaises(Failure):
            self.run_builder()  # Non-resumable workspace; never overwrite a receipt.

    def test_platform_blocked_before_runner(self):
        with patch('host_support.platform.system', return_value='Linux'):
            with self.assertRaisesRegex(Failure, 'Darwin'):
                self.run_builder()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.builder.work.exists())

    def test_partial_engine_receipt_rejected(self):
        self.api['engines'].pop('librime-sbxlm')
        with self.assertRaisesRegex(Failure, 'individual engine'):
            self.run_builder()
        self.assertEqual(self.calls, [])

    def test_bad_toolchain_receipt_rejected(self):
        self.tc['cmake_version'] = '99.0'
        with self.assertRaisesRegex(Failure, 'receipt differs'):
            self.run_builder()
        self.assertEqual(self.calls, [])

    def test_real_api_result_rechecked(self):
        with patch('host_support.source_api_check', return_value={'status': 'BLOCKED'}):
            with self.assertRaisesRegex(Failure, 'Both engine'):
                self.run_builder()
        self.assertEqual(self.calls, [])

    def test_offline_source_failure_no_commands(self):
        with patch('host_support.fetch_sources', side_effect=Failure('bad archive')) as fetch:
            with self.assertRaisesRegex(Failure, 'bad archive'):
                self.run_builder()
            self.assertTrue(fetch.call_args.kwargs['offline'])
        self.assertEqual(self.calls, [])

    def test_command_nonzero_logs_and_failure_receipt(self):
        self.fault = 'nonzero'
        with self.assertRaises(Failure):
            self.run_builder()
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'FAIL')
        command = receipt['commands'][-1]
        self.assertEqual(command['returncode'], 7)
        self.assertEqual(command['status'], 'FAIL')
        log = self.builder.work / ('command-%03d.stderr.log' % len(self.calls))
        self.assertEqual(log.read_text(), 'fake compiler error')
        self.assertFalse(any('--install' in c for c in self.calls))

    def test_keyboard_interrupt_records_failure_and_reraises(self):
        self.fault = KeyboardInterrupt('FAKE cancel')
        with self.assertRaises(KeyboardInterrupt):
            self.run_builder()
        self.assertEqual(self.receipt()['status'], 'FAIL')
        self.assertEqual(self.receipt()['commands'][-1]['status'], 'FAIL')
        self.assertFalse(any('--install' in c for c in self.calls))

    def test_runner_exception_records_failure(self):
        self.fault = OSError('FAKE missing executable')
        with self.assertRaises(OSError):
            self.run_builder()
        self.assertEqual(self.receipt()['status'], 'FAIL')
        self.assertIn('missing executable', self.receipt()['error'])

    def test_packager_exception_records_failure(self):
        def bad(*args, **kwargs):
            raise ValueError('FAKE archive error')
        with self.assertRaises(ValueError):
            self.run_builder(bad)
        self.assertEqual(self.receipt()['status'], 'FAIL')


# Separate fixtures for every variant: no test reuses a failed workspace.
def add_failure_test(fault):
    def test(self):
        self.fault = fault
        with self.assertRaises(Failure):
            self.run_builder()
        self.assertEqual(self.receipt()['status'], 'FAIL')
        self.assertFalse((self.builder.work / 'support/SharedSupport.zip').exists())
        if fault in ('xcode', 'cmake', 'sdk', 'sdkpath'):
            self.assertFalse(any('-S' in c or '--build' in c for c in self.calls))
    setattr(HostSupportTests, 'test_reject_' + fault, test)

for _fault in ('xcode', 'cmake', 'sdk', 'sdkpath', 'missing', 'empty',
               'nested', 'symlink', 'config', 'missingconfig'):
    add_failure_test(_fault)

if __name__ == '__main__':
    unittest.main(verbosity=2)
