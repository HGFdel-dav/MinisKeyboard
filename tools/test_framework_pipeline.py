#!/usr/bin/env python3
"""Framework orchestration tests with fake builders, not native compilation."""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent/'build-dependencies'))
import framework_pipeline as p
from dependencies import digest

class Flow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.steps=[];self.failure=None
        outer=self
        class Base:
            def __init__(self,lock,cache,work,*args):self.work=work
            def run(self,sha,project):
                outer.steps.append('base')
                if outer.failure=='base':raise RuntimeError('base failure')
                rows=[]
                for name in ('glog','leveldb','yaml-cpp','marisa','opencc','spdlog',
                             'boost_atomic','boost_filesystem','boost_regex','boost_system','boost_locale'):
                    d=self.work/name;d.mkdir(parents=True);(d/'headers').mkdir()
                    lib=d/'lib.a';lib.write_bytes(b'!<arch>\nfake')
                    rows.append(dict(id=name,slice='slice',path=name+'/lib.a',headers=name+'/headers',sha256=digest(lib)))
                return dict(status='IOS_FOUNDATIONS_BUILT',libraries=rows)
        class Engine:
            def __init__(self,lock,cache,work,*args):self.work=work
            def run(self,sha,deps,project):
                outer.steps.append('engine')
                outer.assertEqual(len(deps['slice']),11)
                if outer.failure=='engine':raise RuntimeError('engine failure')
                self.work.mkdir();rows=[]
                for n in ('librime','librime-sbxlm'):
                    lib=self.work/(n+'.a');lib.write_bytes(b'!<arch>\nfake')
                    h=self.work/n;h.mkdir()
                    rows.append(dict(id=n,slice='slice',path=lib.name,headers=n,sha256=digest(lib)))
                return dict(status='RIME_IOS_ENGINES_BUILT',libraries=rows)
        class Assembly:
            def __init__(self,*args):pass
            def run(self,inputs):
                outer.steps.append('assembly');outer.assertEqual(len(inputs['slice']),12)
                outer.assertNotIn('spdlog',inputs['slice'])
                if outer.failure=='assembly':raise RuntimeError('assembly failure')
                return dict(status='XCFRAMEWORKS_STATICALLY_VERIFIED_ONLY')
        for name,replacement in [('FoundationBuilder',Base),('RimeIOSBuilder',Engine),('FrameworkAssembly',Assembly)]:
            patcher=patch.object(p,name,replacement);patcher.start();self.addCleanup(patcher.stop)
        q=patch.object(p,'require_gates');q.start();self.addCleanup(q.stop)
    def run_flow(self):
        return p.FrameworkPipeline({'slices':[{'id':'slice'}]},self.root/'cache',
            self.root/'work',{},{}).run('sha')
    def test_order_and_exact_framework_inputs(self):
        result=self.run_flow();self.assertEqual(self.steps,['base','engine','assembly'])
        self.assertEqual(result['frameworks_generated'],12);self.assertFalse(result['complete_rime_build'])
        self.assertEqual(result['link_smoke'],'NOT_RUN')
    def test_failure_stops_and_preserves_evidence(self):
        self.failure='engine'
        with self.assertRaises(RuntimeError):self.run_flow()
        self.assertEqual(self.steps,['base','engine'])
        self.assertEqual(json.loads((self.root/'work/RESULT.json').read_text())['status'],'FAIL')
    def test_existing_work_untouched(self):
        (self.root/'work').mkdir()
        with self.assertRaises(Exception):self.run_flow()
        self.assertEqual(self.steps,[])

if __name__=='__main__':unittest.main(verbosity=2)
