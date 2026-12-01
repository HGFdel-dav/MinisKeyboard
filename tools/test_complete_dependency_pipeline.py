#!/usr/bin/env python3
"""Finalization integration with real validators and synthetic dependency bytes."""
import contextlib,copy,json,shutil,sys,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE/'build-dependencies')]
import test_framework_assembly as f
import complete_pipeline as c
import build_macos as cli
from artifacts import inventory,verify_artifact
from dependencies import digest,write_json,Failure

class CompleteTests(unittest.TestCase):
    def setUp(self):
        f.AssemblyTests.setUp(self)
        for engine, record in self.lock['engines'].items():
            if 'adaptation' in record:
                self.api['engines'][engine]['adaptation_manifest_sha256'] = record['adaptation']['manifest_sha256']
        # Produce genuine validator-compatible synthetic XCFrameworks once.
        with patch('framework_assembly.platform.system',return_value='Darwin'):
            self.assembly=f.FrameworkAssembly(self.lock,self.root/'assembly',self.tc,self.api,
                lambda a,**k:f.AssemblyTests.runner(self,a,**k)).run(self.inputs)
        self.order=[];self.failure=None;outer=self
        class Frameworks:
            def __init__(self,lock,cache,work,*args):self.work=work
            def run(self,sha,project):
                outer.order.append('frameworks')
                if outer.failure=='frameworks':raise Failure('frameworks failure')
                (self.work/'assembly').mkdir(parents=True)
                shutil.copytree(outer.root/'assembly/Frameworks',self.work/'assembly/Frameworks')
                return {'status':'FRAMEWORK_PIPELINE_STATICALLY_VERIFIED_ONLY',
                        'steps':{'assembly':outer.assembly}}
        class Links:
            def __init__(self,*args):pass
            def run(self,sha,inputs,project):
                outer.order.append('links')
                if outer.failure=='links':raise Failure('link failure')
                links={e+'/'+s['id']:'PASS' for e in outer.lock['engines'] for s in outer.lock['slices']}
                return {'status':'DUAL_ENGINE_LINK_SMOKES_PASS','link_smoke':links,
                        'images':{n:{'sha256':'0'*64,'bytes':100} for n in links}}
        class Support:
            def __init__(self,lock,cache,work,*args):self.work=work
            def run(self,sha,create,project):
                outer.order.append('support')
                if outer.failure=='support':raise Failure('support failure')
                src=self.work/'sources'
                for folder in ('prelude','essay','emoji','opencc-data'):(src/folder).mkdir(parents=True)
                for name in ('default.yaml','key_bindings.yaml','punctuation.yaml','symbols.yaml'):
                    (src/'prelude'/name).write_text('schema_list: []\n')
                (src/'essay/essay.txt').write_text('synthetic resource')
                for n in ('emoji.json','emoji_word.txt','emoji_category.txt'):
                    (src/'emoji'/n).write_text('{}' if n.endswith('json') else 'synthetic')
                (src/'opencc-data/t2s.json').write_text('{}')
                for n in outer.lock['shared_support']['expected_opencc_ocd2']:
                    (src/'opencc-data'/n).write_bytes(b'SYNTHETIC_DATA_NOT_COMPILED')
                archive=create(outer.lock,src,self.work/'out',sha,project)
                return {'status':'HOST_SUPPORT_BUILT_AND_VERIFIED','archive':{
                        'path':str(archive),'sha256':digest(archive)}}
        def licenses(lock,cache,root):
            result={}
            for src in lock['sources']:
                result[src['id']]={}
                for name in src['license_paths']:
                    rel='licenses/'+src['id']+'/'+name;p=root/rel
                    p.parent.mkdir(parents=True,exist_ok=True);p.write_text('synthetic license')
                    result[src['id']][rel]={'sha256':digest(p),'bytes':p.stat().st_size}
            return result
        for name,value in [('FrameworkPipeline',Frameworks),('LinkSmokeBuilder',Links),
            ('HostSupportBuilder',Support),('collect_licenses',licenses)]:
            q=patch.object(c,name,value);q.start();self.addCleanup(q.stop)
        q=patch.object(c,'fetch_sources',return_value=[{'id':s['id'],'sha256':s['sha256']} for s in self.lock['sources']])
        q.start();self.addCleanup(q.stop)

    def run_complete(self):
        b=c.CompleteDependencyBuilder(self.lock,self.root/'cache',self.root/'complete',self.tc,self.api)
        with patch('ios_leaf.platform.system',return_value='Darwin'):
            return b.run(digest(c.LOCK),cli.create_shared_support)

    def test_whole_finalizer_real_validation(self):
        r=self.run_complete()
        self.assertEqual(r['status'],'BUILT_AND_STATICALLY_VERIFIED')
        self.assertTrue(r['complete_rime_build']);self.assertEqual(r['frameworks_generated'],12)
        self.assertEqual(self.order,['frameworks','links','support'])
        self.assertEqual(r['validation']['status'],'PASS')
        artifact=Path(r['artifact'])
        self.assertEqual(set(p.name for p in artifact.iterdir()),
            {'Frameworks','Resources','licenses','build-receipt.json','artifact-manifest.json'})

    def test_finalizer_refuses_failed_links_before_resources(self):
        self.failure='links'
        with self.assertRaises(Failure):self.run_complete()
        self.assertEqual(self.order,['frameworks','links'])
        self.assertFalse((self.root/'complete/artifact').exists())

    def test_final_validation_failure_revokes_stageable_receipt(self):
        with patch.object(c,'verify_artifact',side_effect=Failure('injected validator rejection')):
            with self.assertRaises(Failure):self.run_complete()
        p=self.root/'complete/artifact'
        self.assertEqual(json.loads((p/'build-receipt.json').read_text())['status'],'FAIL')
        with self.assertRaises(Failure):verify_artifact(p,self.lock,digest(c.LOCK),c.PROJECT)

    def test_changed_headers_licenses_and_links_are_rejected(self):
        original=Path(self.run_complete()['artifact'])
        for mutation in ('headers','licenses','links'):
            with self.subTest(mutation=mutation):
                root=self.root/('mutant-'+mutation);shutil.copytree(original,root)
                receipt=json.loads((root/'build-receipt.json').read_text())
                if mutation=='headers':
                    (root/'Frameworks/librime.xcframework/ios-arm64/Headers/public.h').write_text('changed')
                elif mutation=='licenses':receipt['licenses'].pop('lua')
                else:receipt['link_smoke'].pop(next(iter(receipt['link_smoke'])))
                write_json(root/'build-receipt.json',receipt)
                write_json(root/'artifact-manifest.json',{'format':1,'files':inventory(root)})
                with self.assertRaises(Failure):verify_artifact(root,self.lock,digest(c.LOCK),c.PROJECT)

if __name__=='__main__':unittest.main(verbosity=2)
