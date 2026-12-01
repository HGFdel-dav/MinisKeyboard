#!/usr/bin/env python3
"""Run the production Boost recipe with fake Apple compiler outputs only."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/'build-dependencies')]
import test_ios_leaf_builder as fixture
from dependencies import Failure
from boost_ios import BoostIOSBuilder, LIBRARIES, jam_quote

class BoostTests(unittest.TestCase):
    setUp = fixture.LeafTests.setUp

    def extract(self, cache, source, dest):
        dest.mkdir(parents=True)
        (dest/'bootstrap.sh').write_text('# fake bootstrap')
        (dest/'boost/system').mkdir(parents=True)
        (dest/'boost/system/error_code.hpp').write_text('// fake header')

    def runner(self, argv, **kwargs):
        if '-target' in argv:
            self.current_arch = argv[argv.index('-target')+1].split('-')[0]
        if argv[0].endswith('/b2'):
            config = Path(next(x.split('=',1)[1] for x in argv if x.startswith('--user-config=')))
            self.current_arch = 'x86_64' if 'x86_64-apple' in config.read_text() else 'arm64'
        result = fixture.LeafTests.runner(self, argv, **kwargs)
        if result.returncode: return result
        if argv[0] == 'sh':
            self.assertEqual(kwargs['cwd'], str(Path(argv[1]).parent))
            (Path(kwargs['cwd'])/'b2').touch()
        if argv[0].endswith('/b2'):
            self.assertEqual(kwargs['cwd'], str(Path(argv[0]).parent))
            stage = Path(next(x.split('=',1)[1] for x in argv if x.startswith('--stagedir=')))
            (stage/'lib').mkdir()
            for name in LIBRARIES[:-1]:
                (stage/'lib'/('libboost_'+name+'.a')).write_bytes(b'!<arch>\nFAKE_COMPILER')
        if '-c' in argv:
            Path(argv[argv.index('-o')+1]).write_bytes(b'FAKE_OBJECT')
        if 'libtool' in argv:
            Path(argv[argv.index('-o')+1]).write_bytes(b'!<arch>\nFAKE_COMPILER')
        return result

    def builder(self, name='work'):
        self.lock['sources'] = [{'id':'boost','sha256':'0'*64}]
        return BoostIOSBuilder(self.lock,self.cache,self.root/name,self.tc,self.api,self.runner)

    def run_fake(self, b):
        with patch('ios_leaf.platform.system', return_value='Darwin'), \
             patch('boost_ios.fetch_sources', return_value=[]), \
             patch('boost_ios.source_api_check', return_value=self.api), \
             patch('boost_ios.extract_source', side_effect=self.extract):
            return b.run('fake-lock')

    def test_all_slices_and_real_compatibility_compile_command(self):
        b=self.builder(); r=self.run_fake(b)
        self.assertEqual(r['status'],'BOOST_IOS_SLICES_BUILT')
        self.assertEqual(len(r['libraries']),15)
        self.assertFalse(r['complete_rime_build'])
        self.assertEqual(len(self.calls),35)
        for cmd in (c for c in self.calls if c[0].endswith('/b2')):
            self.assertIn('--ignore-site-config',cmd)
            self.assertIn('boost.locale.icu=off',cmd)
            self.assertIn('--layout=system',cmd)
            self.assertNotIn('--with-system',cmd)
        targets=[c[c.index('-target')+1] for c in self.calls if '-c' in c]
        self.assertEqual(set(targets),{'arm64-apple-ios15.0','arm64-apple-ios15.0-simulator',
                                     'x86_64-apple-ios15.0-simulator'})

    def test_each_command_failure_records_and_stops(self):
        for n in range(1,36):
            with self.subTest(command=n):
                self.calls=[]; self.fail_at=n
                b=self.builder('failure-'+str(n))
                with self.assertRaises(Failure): self.run_fake(b)
                self.assertEqual(len(self.calls),n)
                self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['status'],'FAIL')

    def test_wrong_arch_and_existing_work_never_succeed(self):
        self.wrong_arch=True
        b=self.builder()
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual(json.loads((b.work/'RESULT.json').read_text())['libraries'],[])
        self.calls=[]
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual(self.calls,[])

    def test_linux_and_bad_api_launch_nothing(self):
        b=self.builder()
        with self.assertRaises(Failure): b.run('fake-lock')
        self.assertEqual(self.calls,[])
        self.api['status']='BLOCKED'
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertFalse(b.work.exists())

    def test_jam_quoting(self):
        self.assertEqual(jam_quote('a b"c'), '"a b\\"c"')
        with self.assertRaises(Failure): jam_quote('a\nb')

if __name__=='__main__': unittest.main(verbosity=2)
