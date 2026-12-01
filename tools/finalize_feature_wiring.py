#!/usr/bin/env python3
"""Freeze/read back this LOCAL candidate and existing receipts, without publishing."""
import hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root.parent/'local-checks-20261130'
static=json.loads((root/'LOCAL-CHECK.json').read_text())
assert static['errors']==[]
assert static['checks']['status']=='LOCAL_FEATURE_WIRING_STATIC_CHECKED_NOT_SWIFT_COMPILED'
log=(out/'capture-js-final-02.log').read_text()
assert sum(x.startswith('PASS ') for x in log.splitlines())==16
mutants=json.loads((out/'capture-mutants-final-02.log').read_text())
assert len(mutants)==3 and all(x['rejected'] and x['exit']!=0 for x in mutants)
native=json.loads((out/'native-required.log').read_text())
assert native['tests_run']==0 and native['status']=='NOT_RUN_MISSING_SWIFTC'

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for c in iter(lambda:f.read(65536),b''):h.update(c)
    return h.hexdigest()
paths=sorted(p for p in root.rglob('*') if p.is_file() and '.git' not in p.parts and '__pycache__' not in p.parts)
rows=[(str(p.relative_to(root)),digest(p)) for p in paths]
manifest=out/'SOURCE-SHA256SUMS'
manifest.write_text(''.join(f'{sha}  {name}\n' for name,sha in rows))
for name,sha in rows: assert digest(root/name)==sha
result={
 'status':'LOCAL_FEATURE_WIRING_CHECKED_NOT_SWIFT_COMPILED_NOT_RELEASE_READY',
 'source_files_hashed_and_readback':len(rows),'source_manifest_sha256':digest(manifest),
 'static_errors':static['errors'],'plist_valid':static['checks']['plist_valid_count'],
 'production_js_fake_media_tests_passed':16,'broken_js_variants_rejected':3,
 'native_swift_tests_run':0,'native_required_exit':2,
 'speech_in_place_on_ios155_verified':False,'chinese_digital_ink_integrated':False,
 'handwriting_current_engine':'explicitly_labeled_Vision_accurate_OCR_experiment',
 'swift_compiled':False,'ci':False,'pushed':False,'installed':False,
 'real_recording_or_speech_requests':0,'audio_or_dictionary_upload':False,
 'notes':['JS runs actual production resource, not WKWebView or microphone',
          'Original identity receipt and failed test histories retained',
          'No IPA or finished input method produced']}
(out/'FINAL-READBACK.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
assert json.loads((out/'FINAL-READBACK.json').read_text())==result
print(json.dumps(result,ensure_ascii=False))
