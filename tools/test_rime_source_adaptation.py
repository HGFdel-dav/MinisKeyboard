#!/usr/bin/env python3
"""Pinned source/provenance and mutation tests, not Swift/real Rime execution."""
import copy, hashlib, json, shutil, sys, tempfile, unittest
from pathlib import Path
P=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P/'tools/build-dependencies'))
from dependencies import load_lock, source_api_check, digest, Failure
from source_adaptation import engine_source, apply_overlay
CACHE=P.parent/'reviews/dependency-implementation-20261201/cache'

class Migration(unittest.TestCase):
    def setUp(self):
        self.lock=load_lock()
        self.root=P/self.lock['engines']['librime-sbxlm']['adaptation']['root']

    def test_both_actual_sources_pass_all_slots(self):
        r=source_api_check(self.lock,CACHE)
        self.assertEqual(r['status'],'PASS')
        self.assertEqual(r['engines']['librime-sbxlm']['source_field_count'],101)
        self.assertTrue(r['engines']['librime-sbxlm']['adaptation_manifest_sha256'])
        for item in r['engines'].values():
            self.assertEqual(item['missing_api_slots'],[])
            self.assertEqual(item['missing_c_symbols'],[])

    def test_legacy_fork_is_still_blocked_without_migration(self):
        lock=copy.deepcopy(self.lock);del lock['engines']['librime-sbxlm']['adaptation']
        r=source_api_check(lock,CACHE,engines=['librime-sbxlm'])
        self.assertEqual(r['status'],'BLOCKED')
        self.assertIn('set_input',r['engines']['librime-sbxlm']['missing_api_slots'])

    def test_applied_payload_exact(self):
        _,overlay=engine_source(self.lock,'librime-sbxlm',CACHE,P)
        with tempfile.TemporaryDirectory() as d:
            apply_overlay(overlay,Path(d))
            for rel,entry in overlay['meta']['files'].items():
                self.assertEqual(digest(Path(d)/rel),entry['sha256'])

    def test_modified_payload_manifest_or_extra_file_rejected(self):
        for mutation in ('payload','manifest','extra','symlink','conflict'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory() as d:
                project=Path(d);r=project/'vendor/rime-sbxlm-1.18'
                shutil.copytree(self.root,r)
                lock=copy.deepcopy(self.lock)
                rel='src/rime/gear/key_binder.cc'
                if mutation=='payload':(r/rel).write_text('tampered')
                elif mutation=='manifest':(r/'MIGRATION.json').write_text('{}')
                elif mutation=='extra':(r/'extra.cc').write_text('extra')
                elif mutation=='symlink':(r/'unexpected').symlink_to(r/rel)
                else:
                    (r/rel).write_text('<<<<<<< residue\n')
                    m=json.loads((r/'MIGRATION.json').read_text())
                    m['files'][rel]['sha256']=digest(r/rel)
                    m['files'][rel]['bytes']=(r/rel).stat().st_size
                    (r/'MIGRATION.json').write_text(json.dumps(m))
                    lock['engines']['librime-sbxlm']['adaptation']['manifest_sha256']=digest(r/'MIGRATION.json')
                with self.assertRaises(Failure):engine_source(lock,'librime-sbxlm',CACHE,project)

    def test_custom_and_current_behavior_both_present(self):
        # Contracts on the real migrated source, not claims of native execution.
        def src(name):return (self.root/'src'/name).read_text()
        ud=src('rime/dict/user_dictionary.cc');uh=src('rime/dict/user_dictionary.h')
        self.assertIn('cache_state_(GetCacheState(db))',ud)
        self.assertIn(': UserDictionary(name, db, schema)',ud)
        self.assertIn('size_t predict_word_from_depth',ud)
        self.assertIn('return UpdateEntry(*entry, -1);',ud)
        self.assertIn('sbxlm_fixed_entry',ud)
        self.assertIn('std::array<string, 7> words_',uh)
        self.assertNotIn('static char words[',ud)
        self.assertNotIn('std::strcpy(words[',ud)
        self.assertIn('while (i < 7 && !words[i].empty())',ud)
        self.assertIn('kWhenPredicting',src('rime/gear/key_binder.cc'))
        self.assertIn('kWhenOkFourth',src('rime/gear/key_binder.cc'))
        self.assertIn('last_paging_key_',src('rime/gear/key_binder.cc'))
        self.assertIn('ProcessSegmentOnCommit(commit_entry, seg)',src('rime/gear/memory.cc'))
        self.assertIn('if (!custom_commit)',src('rime/gear/memory.cc'))
        self.assertNotIn('comment = text.empty()',src('rime/gear/memory.cc'))
        self.assertIn('RIME_FLAVORED(RimeContext)',src('rime_api_impl.cc'))
        self.assertIn('_hide_candidate',src('rime_api_impl.cc'))
        self.assertIn('std::memcpy(dest->text, visible.c_str()',src('rime_api_impl.cc'))

if __name__=='__main__':unittest.main(verbosity=2)
