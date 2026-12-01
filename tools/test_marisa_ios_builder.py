#!/usr/bin/env python3
"""Exercise production Marisa orchestration with fake compiler outputs."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE/'build-dependencies'))
import test_ios_leaf_builder as leaf_fixture
from dependencies import Failure
from marisa_ios import MarisaIOSBuilder


class MarisaTests(unittest.TestCase):
    setUp = leaf_fixture.LeafTests.setUp
    extract = leaf_fixture.LeafTests.extract

    def runner(self, argv, **kwargs):
        result = leaf_fixture.LeafTests.runner(self, argv, **kwargs)
        if result.returncode == 0 and argv[:2] == ['cmake', '--install']:
            prefix = next(Path(x.split('=', 1)[1]) for c in self.calls
                          if '-S' in c and c[c.index('-B')+1] == argv[2]
                          for x in c if x.startswith('-DCMAKE_INSTALL_PREFIX='))
            (prefix/'lib/libmarisa.a').write_bytes(b'!<arch>\nFAKE_TEST_ONLY')
            for header in ('marisa.h', 'marisa/base.h', 'marisa/trie.h'):
                p = prefix/'include'/header
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('/* fake compiler header */')
        return result

    def builder(self, name='work'):
        self.lock['sources'].append({'id': 'marisa', 'sha256': '0'*64})
        return MarisaIOSBuilder(self.lock, self.cache, self.root/name,
                                self.tc, self.api, self.runner)

    def run_fake(self, b):
        with patch('ios_leaf.platform.system', return_value='Darwin'), \
             patch('marisa_ios.fetch_sources', return_value=[]), \
             patch('marisa_ios.source_api_check', return_value=self.api), \
             patch('marisa_ios.extract_source', side_effect=self.extract):
            return b.run('fake-lock')

    def test_device_slice_installs_headers_without_native_flags(self):
        b = self.builder()
        receipt = self.run_fake(b)
        self.assertEqual(receipt['status'], 'MARISA_IOS_SLICES_BUILT')
        self.assertEqual(len(receipt['libraries']), 1)
        self.assertEqual(len(self.calls), 10)
        for command in [c for c in self.calls if '-S' in c]:
            self.assertIn('-DENABLE_TOOLS=OFF', command)
            self.assertIn('-DENABLE_NATIVE_CODE=OFF', command)
            self.assertIn('-DBUILD_TESTING=OFF', command)
        self.assertFalse(receipt['complete_rime_build'])

    def test_each_command_failure_stops_and_preserves_receipt(self):
        for n in range(1, 11):
            with self.subTest(command=n):
                self.calls = []; self.fail_at = n
                b = self.builder('failure-%d' % n)
                with self.assertRaises(Failure): self.run_fake(b)
                self.assertEqual(len(self.calls), n)
                self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['status'], 'FAIL')

    def test_wrong_arch_rejected(self):
        self.wrong_arch = True
        b = self.builder()
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual(len(self.calls), 10)
        self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['libraries'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
