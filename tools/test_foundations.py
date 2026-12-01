#!/usr/bin/env python3
"""Real sequential orchestration with synthetic stage outputs, not compilers."""
import contextlib, io, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent/'build-dependencies'))
import foundations as f
import build_macos as cli
from dependencies import Failure, digest, load_lock

GROUPS = {'leaves': ('glog','leveldb','yaml-cpp','spdlog'), 'marisa': ('marisa',),
          'opencc': ('opencc',), 'boost': ('boost_atomic','boost_filesystem','boost_regex','boost_locale','boost_system')}
STATUSES = {'leaves':'PARTIAL_IOS_LEAF_BUILD_PASS', 'marisa':'MARISA_IOS_SLICES_BUILT',
            'opencc':'OPENCC_IOS_SLICES_BUILT', 'boost':'BOOST_IOS_SLICES_BUILT'}
CLASSES = ('IOSLeafBuilder','MarisaIOSBuilder','OpenCCIOSBuilder','BoostIOSBuilder')

class FlowTests(unittest.TestCase):
    def invoke(self, root, fail=None, corrupt=False):
        calls=[]; lock=load_lock()
        def factory(lock, cache, work, tc, api, runner):
            class Stage:
                def run(self, sha, *args, project):
                    name=work.name; calls.append(name)
                    if name == fail: raise Failure('injected '+name)
                    if name == 'opencc':
                        assert args[0] == work.parent/'marisa'
                        assert args[1]['status'] == STATUSES['marisa']
                    work.mkdir(); libs=[]
                    for lib in GROUPS[name]:
                        for s in lock['slices']:
                            base=work/s['id']/lib; base.mkdir(parents=True)
                            archive=base/'lib.a'; archive.write_bytes(b'fixture')
                            headers=base/'include'; headers.mkdir(); (headers/'header.h').write_text('fixture')
                            libs.append(dict(id=lib,slice=s['id'],path=str(archive.relative_to(work)),
                                headers=str(headers.relative_to(work)),sha256=digest(archive)))
                    if corrupt and name=='boost': libs[-1]['sha256']='bad'
                    return dict(status=STATUSES[name],lock_sha256=sha,libraries=libs)
            return Stage()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(f,'require_gates'))
            for cls in CLASSES: stack.enter_context(patch.object(f,cls,side_effect=factory))
            builder=f.FoundationBuilder(lock,root/'cache',root/'work',{}, {})
            try: result=builder.run('lock')
            except Failure: result=json.loads((root/'work/RESULT.json').read_text())
        return result,calls

    def test_complete_partial_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            result,calls=self.invoke(Path(d))
            self.assertEqual(calls,list(GROUPS)); self.assertEqual(len(result['libraries']),33)
            self.assertEqual(result['status'],'IOS_FOUNDATIONS_BUILT')
            self.assertFalse(result['complete_rime_build']); self.assertEqual(result['frameworks_generated'],0)

    def test_failures_stop_remaining_steps(self):
        for name in GROUPS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                result,calls=self.invoke(Path(d),fail=name)
                self.assertEqual(result['status'],'FAIL')
                self.assertEqual(calls,list(GROUPS)[:list(GROUPS).index(name)+1])

    def test_changed_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            result,_=self.invoke(Path(d),corrupt=True)
            self.assertEqual(result['status'],'FAIL'); self.assertIn('archive changed',result['error'])

class EntryTests(unittest.TestCase):
    def invoke(self, action, work=True, gate='PASS', marisa=True):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); report=root/'report.json'; mr=root/'marisa'; mr.mkdir()
            (mr/'RESULT.json').write_text(json.dumps({'status':'MARISA_IOS_SLICES_BUILT'}))
            argv=['--cache',d,'--report',str(report),'--build-'+action]
            if work: argv+=['--work',str(root/'work')]
            if action=='opencc' and marisa: argv+=['--marisa-root',str(mr)]
            cls={'boost':'BoostIOSBuilder','opencc':'OpenCCIOSBuilder','foundations':'FoundationBuilder'}[action]
            status={'boost':'BOOST_IOS_SLICES_BUILT','opencc':'OPENCC_IOS_SLICES_BUILT',
                    'foundations':'IOS_FOUNDATIONS_BUILT'}[action]
            with patch.object(cli,'toolchain_preflight',return_value={'status':gate}), \
                 patch.object(cli,'source_api_check',return_value={'status':'PASS'}), \
                 patch.object(cli,'fetch_sources',return_value=[]), \
                 patch.object(cli,cls) as mock, contextlib.redirect_stdout(io.StringIO()):
                mock.return_value.run.return_value={'status':status,'scope':'PARTIAL'}
                rc=cli.main(argv)
                return rc,json.loads(report.read_text()),mock.call_count

    def test_three_actions(self):
        for action in ('boost','opencc','foundations'):
            with self.subTest(action=action):
                rc,r,calls=self.invoke(action)
                self.assertEqual((rc,calls),(0,1)); self.assertEqual(r['frameworks_generated'],0)
                self.assertEqual(r['ios_build'],'PARTIAL_STATIC_LIBRARIES_ONLY')

    def test_work_and_gate_required(self):
        for action in ('boost','opencc','foundations'):
            with self.subTest(action=action):
                rc,_,calls=self.invoke(action,work=False)
                self.assertEqual((rc,calls),(2,0))
                rc,r,calls=self.invoke(action,gate='FAIL')
                self.assertEqual((rc,calls),(2,0)); self.assertEqual(r['status'],'BLOCKED')

    def test_opencc_requires_explicit_marisa(self):
        rc,r,calls=self.invoke('opencc',marisa=False)
        self.assertEqual((rc,calls),(2,0)); self.assertIn('--marisa-root',r['error'])

if __name__=='__main__': unittest.main(verbosity=2)
