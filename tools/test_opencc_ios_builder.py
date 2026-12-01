#!/usr/bin/env python3
"""OpenCC orchestration tests with fake compiler files, not Apple builds."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE/'build-dependencies'))
import test_ios_leaf_builder as fixture
from dependencies import Failure, digest
from opencc_ios import OpenCCIOSBuilder


class OpenCCTests(unittest.TestCase):
    def setUp(self):
        fixture.LeafTests.setUp(self)
        self.lock['sources'].append({'id': 'opencc', 'sha256': '0'*64})
        self.marisa_root = self.root/'marisa'
        libs = []
        for s in self.lock['slices']:
            p = self.marisa_root/s['id']; (p/'include/marisa').mkdir(parents=True)
            for h in ('marisa.h', 'marisa/base.h', 'marisa/trie.h'):
                (p/'include'/h).write_text('/* fake Marisa */')
            lib = p/'libmarisa.a'; lib.write_bytes(b'!<arch>\nFAKE_TEST_ONLY')
            libs.append({'id': 'marisa', 'slice': s['id'], 'arch': s['arch'],
                         'path': str(lib.relative_to(self.marisa_root)),
                         'headers': str((p/'include').relative_to(self.marisa_root)),
                         'sha256': digest(lib)})
        self.marisa = {'status': 'MARISA_IOS_SLICES_BUILT', 'lock_sha256': 'lock',
                       'libraries': libs}
        self.missing_header = False
        self.crash = False

    def builder(self, name='work'):
        return OpenCCIOSBuilder(self.lock, self.cache, self.root/name,
                                self.tc, self.api, self.runner)

    def extract(self, cache, src, dest):
        (dest/'src/plugin').mkdir(parents=True)
        (dest/'src/CMakeLists.txt').write_text('set(\n LIBOPENCC_HEADERS\n opencc.h\n SimpleConverter.hpp\n Export.hpp\n)\n')
        for h in ('opencc.h', 'SimpleConverter.hpp', 'Export.hpp', 'plugin/OpenCCPlugin.h'):
            (dest/'src'/h).write_text('/* fake OpenCC header */')
        return dest

    def runner(self, argv, **kwargs):
        if self.crash: raise OSError('fake interruption')
        if '-archs' in argv:
            self.current_arch = next((s['arch'] for s in self.lock['slices']
                              if s['id'] in Path(argv[-1]).parts), 'arm64')
        p = fixture.LeafTests.runner(self, argv, **kwargs)
        if p.returncode == 0 and argv[:2] == ['cmake', '--build']:
            dest = Path(argv[2])/'opencc/src'; dest.mkdir(parents=True, exist_ok=True)
            (dest/'libopencc.a').write_bytes(b'!<arch>\nFAKE_TEST_ONLY')
            if not self.missing_header:
                (dest/'Opencc_Export.h').write_text('/* fake generated export */')
        return p

    def run_fake(self, b):
        with patch('ios_leaf.platform.system', return_value='Darwin'), \
             patch('opencc_ios.fetch_sources', return_value=[]), \
             patch('opencc_ios.source_api_check', return_value=self.api), \
             patch('opencc_ios.extract_source', side_effect=self.extract):
            return b.run('lock', self.marisa_root, self.marisa)

    def test_normal_only_library_target_no_install_or_data_execution(self):
        b = self.builder(); result = self.run_fake(b)
        self.assertEqual(result['status'], 'OPENCC_IOS_SLICES_BUILT')
        self.assertEqual(len(result['libraries']), 1)
        self.assertEqual(len(self.calls), 10)
        for c in self.calls:
            self.assertNotIn('--install', c)
            if '--build' in c: self.assertEqual(c[c.index('--target')+1], 'libopencc')
        for item in result['libraries']:
            self.assertTrue((b.work/item['headers']/'opencc/opencc.h').is_file())
            self.assertTrue((b.work/item['headers']/'opencc/plugin/OpenCCPlugin.h').is_file())
        self.assertFalse(result['complete_rime_build'])

    def test_each_command_failure_is_recorded(self):
        for n in range(1, 11):
            with self.subTest(command=n):
                self.calls = []; self.fail_at = n
                b = self.builder('fail-%d' % n)
                with self.assertRaises(Failure): self.run_fake(b)
                self.assertEqual(len(self.calls), n)
                self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['status'], 'FAIL')

    def test_bad_marisa_receipt_or_changed_archive_never_runs_tools(self):
        original = copy.deepcopy(self.marisa)
        for key, value in [('status', 'FAIL'), ('lock_sha256', 'old'), ('libraries', [])]:
            self.marisa = dict(original, **{key: value})
            with self.assertRaises(Failure): self.run_fake(self.builder())
        self.marisa = original
        (self.marisa_root/self.marisa['libraries'][0]['path']).write_bytes(b'changed')
        with self.assertRaises(Failure): self.run_fake(self.builder())
        self.assertEqual(self.calls, [])

    def test_missing_generated_header_and_wrong_arch_fail(self):
        self.missing_header = True; b = self.builder('missing')
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['libraries'], [])
        self.missing_header = False; self.wrong_arch = True
        with self.assertRaises(Failure): self.run_fake(self.builder('arch'))

    def test_exception_and_existing_directory_preserve_evidence(self):
        self.crash = True; b = self.builder('crash')
        with self.assertRaises(OSError): self.run_fake(b)
        self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['status'], 'FAIL')
        b = self.builder('existing'); b.work.mkdir(); keep = b.work/'keep'; keep.write_text('keep')
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual(keep.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main(verbosity=2)
