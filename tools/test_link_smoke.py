#!/usr/bin/env python3
"""Real production link orchestration with synthetic Apple executables only."""
import json,struct,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE/'build-dependencies')]
import test_framework_assembly as fixture
from link_smoke import LinkSmokeBuilder,check_link_image
from dependencies import Failure

class LinkTests(unittest.TestCase):
    setUp=fixture.AssemblyTests.setUp
    def runner(self,argv,**kwargs):
        self.calls.append(argv)
        if self.fail_at==len(self.calls):return subprocess.CompletedProcess(argv,3,'','injected')
        out=''
        if argv==['xcodebuild','-version']:out='Xcode 16.4\nBuild version 16F6'
        elif '--show-sdk-path' in argv:
            p=self.root/'sdk';p.mkdir(exist_ok=True);out=str(p)
        elif '--show-sdk-version' in argv:out='15.5'
        elif '--find' in argv:
            p=self.root/'clang++';p.touch();out=str(p)
        elif '-target' in argv:
            target=argv[argv.index('-target')+1];plat=7 if target.endswith('-simulator') else 2
            arch='x86_64' if target.startswith('x86_64') else 'arm64'
            image=Path(argv[argv.index('-o')+1])
            if self.damage=='image':image.write_bytes(b'not MachO');return subprocess.CompletedProcess(argv,0,'','')
            image.write_bytes(struct.pack('<8I',0xfeedfacf,0x100000c if arch=='arm64' else 0x1000007,
                0,2,1,24,0,0)+struct.pack('<6I',0x32,24,plat,0xf0000,0xf0500,0))
            self.assertEqual(argv.count('-force_load'),1)
            self.assertIn('-liconv',argv);self.assertIn('-lc++',argv)
            other='librime-sbxlm.a' if '/librime/' in str(image) else '/librime.a'
            self.assertNotIn(other,str(argv))
        else:self.fail('Unexpected link command '+str(argv))
        return subprocess.CompletedProcess(argv,0,out,'')
    def run_fake(self,name='links'):
        builder=LinkSmokeBuilder(self.lock,self.root/'cache',self.root/name,self.tc,self.api,self.runner)
        with patch('ios_leaf.platform.system',return_value='Darwin'):
            return builder.run('lock',self.inputs)
    def test_six_real_command_shapes_and_images(self):
        r=self.run_fake();self.assertEqual(len(r['link_smoke']),2)
        self.assertEqual(r['status'],'DUAL_ENGINE_LINK_SMOKES_PASS');self.assertEqual(len(self.calls),9)
    def test_every_command_failure_stops(self):
        for n in range(1,10):
            with self.subTest(command=n):
                self.calls=[];self.fail_at=n
                with self.assertRaises(Failure):self.run_fake('failure-'+str(n))
                self.assertEqual(len(self.calls),n)
                r=json.loads((self.root/('failure-'+str(n))/'RESULT.json').read_text())
                self.assertEqual(r['status'],'FAIL')
    def test_wrong_link_image_rejected(self):
        self.damage='image'
        with self.assertRaises(Failure):self.run_fake()
    def test_missing_archive_never_launches_linker(self):
        self.inputs['ios-arm64']['librime']['library']=self.root/'missing'
        with self.assertRaises(Failure):self.run_fake()
        self.assertEqual(self.calls,[])

if __name__=='__main__':unittest.main(verbosity=2)
