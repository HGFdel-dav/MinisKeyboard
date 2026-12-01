#!/usr/bin/env python3
"""Full CLI routing with builder doubles, no Apple compilation."""
import contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent/'build-dependencies'))
import build_macos as cli
class FullEntry(unittest.TestCase):
    def invoke(self,tc='PASS',api='PASS',fail=False,work=True):
        with tempfile.TemporaryDirectory() as d:
            report=Path(d)/'report.json'
            argv=['--cache',d,'--report',str(report),'--build']
            if work:argv+=['--work',str(Path(d)/'new')]
            with patch.object(cli,'toolchain_preflight',return_value={'status':tc}), \
                 patch.object(cli,'source_api_check',return_value={'status':api}), \
                 patch.object(cli,'fetch_sources',return_value=[]), \
                 patch.object(cli,'CompleteDependencyBuilder') as b,contextlib.redirect_stdout(io.StringIO()):
                b.return_value.run.return_value={'status':'BUILT_AND_STATICALLY_VERIFIED',
                    'scope':'FULL_DEPENDENCY_BUILD','frameworks_generated':12}
                if fail:b.return_value.run.side_effect=RuntimeError('link failed')
                rc=cli.main(argv);return rc,json.loads(report.read_text()),b.call_count
    def test_connected_finalizer(self):
        rc,r,n=self.invoke();self.assertEqual((rc,n),(0,1))
        self.assertEqual(r['frameworks_generated'],12);self.assertTrue(r['builder_implemented'])
    def test_preflight_and_work_protect_actual_build(self):
        for kwargs in ({'tc':'FAIL'},{'api':'BLOCKED'},{'work':False}):
            with self.subTest(kwargs=kwargs):
                rc,r,n=self.invoke(**kwargs);self.assertEqual((rc,n),(2,0))
    def test_downstream_failure_not_success(self):
        rc,r,n=self.invoke(fail=True);self.assertEqual((rc,n),(2,1))
        self.assertEqual(r['status'],'FAIL');self.assertEqual(r['frameworks_generated'],0)
    def test_toolchain_only_never_opens_cache_or_sources(self):
        for status, expected in [('PASS',0),('FAIL',2)]:
            with self.subTest(status=status), tempfile.TemporaryDirectory() as d:
                report=Path(d)/'report.json'
                with patch.object(cli,'toolchain_preflight',return_value={'status':status}), \
                     patch.object(cli,'fetch_sources',side_effect=AssertionError('source access')), \
                     patch.object(cli,'source_api_check',side_effect=AssertionError('API access')), \
                     contextlib.redirect_stdout(io.StringIO()):
                    rc=cli.main(['--toolchain-only','--cache',str(Path(d)/'cache'),
                                 '--report',str(report)])
                self.assertEqual(rc,expected)
                self.assertFalse((Path(d)/'cache').exists())
                self.assertEqual(json.loads(report.read_text())['frameworks_generated'],0)

if __name__=='__main__':unittest.main(verbosity=2)
