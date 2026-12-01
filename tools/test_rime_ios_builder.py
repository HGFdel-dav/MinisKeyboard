#!/usr/bin/env python3
"""Production engine recipe with fake compiler; not Apple execution."""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
P=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(P/'tools/build-dependencies'))
import rime_ios as r
import test_ios_leaf_builder as fixture

class Engines(unittest.TestCase):
    def runner(self,argv,**kwargs):
        a=list(map(str,argv))
        c=fixture.LeafTests.runner(self,a,**kwargs)
        if c.returncode:return c
        if a[:2]==['cmake','--build']:
            b=Path(a[2]); (b/'rime/lib').mkdir(parents=True,exist_ok=True)
            (b/'rime/lib/librime.a').write_bytes(b'!<arch>\nFAKE_ONLY')
        elif 'libtool' in a:
            out=Path(a[a.index('-o')+1]);out.write_bytes(b'!<arch>\nFAKE_ONLY')
        elif 'nm' in a:
            c.stdout='_rime_get_api\n'+'\n'.join('__Z'+str(len(s))+s+'v' for s in self.modules)
        return c

    def setUp(self):
        fixture.LeafTests.setUp(self)
        self.lock['engines']={e:{'source':s} for e,s in [('librime','rime'),('librime-sbxlm','rime-sbxlm')]}
        self.lock['abi_contract']={'required_module_symbols':['rime_require_module_lua']}
        self.lock['sources'] += [{'id':s} for s in ('rime','rime-sbxlm','lua-plugin','lua')]
        self.inputs={}
        for sid in r.SLICES:
            self.inputs[sid]={}
            for name in r.NEEDED:
                d=self.root/sid/name;d.mkdir(parents=True);h=d/'headers';h.mkdir();(h/'test.h').write_text('fake')
                lib=d/'test.a';lib.write_bytes(b'!<arch>\nFAKE_ONLY')
                self.inputs[sid][name]={'library':lib,'headers':h}
    def extract(self,cache,src,dest):
        dest.mkdir(parents=True)
        if src['id'].startswith('rime'):
            (dest/'plugins').mkdir();(dest/'src').mkdir()
            for n in ('rime_api.h','rime_api_deprecated.h','rime_api_stdbool.h','rime_levers_api.h'):
                (dest/'src'/n).write_text('fake public header')
        if src['id']=='lua':
            (dest/'src').mkdir();(dest/'src/lua.h').write_text('fake');(dest/'src/lapi.c').write_text('fake')
    def run_recipe(self,fail_at=None,bad_arch=False,modules=True):
        self.fail_at=fail_at; self.wrong_arch=bad_arch
        self.modules=self.lock['abi_contract']['required_module_symbols'] if modules else []
        b=r.RimeIOSBuilder(self.lock,self.cache,self.root/'work',self.tc,self.api,self.runner)
        with patch('ios_leaf.platform.system',return_value='Darwin'), patch('rime_ios.fetch_sources',return_value={'status':'PASS'}), patch('rime_ios.source_api_check',return_value=self.api),patch('rime_ios.extract_source',side_effect=self.extract):
            return b.run('lock',self.inputs)
    def test_six_engines_and_explicit_inputs(self):
        result=self.run_recipe();self.assertEqual(result['status'],'RIME_IOS_ENGINES_BUILT');self.assertEqual(len(result['libraries']),6)
        commands=json.loads((self.root/'work/commands.json').read_text())
        self.assertIn('rime-static',str(commands));self.assertNotIn('install-plugins',str(commands))
        for wrapper in (self.root/'work/source').glob('*/*/CMakeLists.txt'):
            self.assertIn('set(YamlCpp_NEW_API ', wrapper.read_text())
    def test_missing_module_fails(self):
        with self.assertRaises(Exception):self.run_recipe(modules=False)
        self.assertEqual(json.loads((self.root/'work/RESULT.json').read_text())['status'],'FAIL')
    def test_command_failure_preserved(self):
        with self.assertRaises(Exception):self.run_recipe(fail_at=1)
        self.assertTrue((self.root/'work/RESULT.json').is_file())
    def test_missing_dependency_has_no_side_effect(self):
        del self.inputs['ios-arm64']['spdlog']
        with self.assertRaises(Exception):self.run_recipe()
        self.assertFalse((self.root/'work').exists())

if __name__=='__main__':unittest.main(verbosity=2)
