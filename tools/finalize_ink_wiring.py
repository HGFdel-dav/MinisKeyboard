#!/usr/bin/env python3
"""Freeze local sources/evidence; never build, publish, install or contact accounts."""
import hashlib,json
from pathlib import Path
r=Path(__file__).resolve().parents[1];out=r.parent/'local-checks-ink-20261130';out.mkdir(exist_ok=True)
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(65536),b''):h.update(c)
 return h.hexdigest()
s=json.loads((out/'ink-source-contracts-final.json').read_text());assert s['checks_passed']==27 and len(s['mutants'])==6
assert all(x['source_contract_rejected'] for x in s['mutants'])
n=json.loads((out/'ink-native-required.log').read_text());assert n['status']=='NOT_RUN_MISSING_SWIFTC' and n['native_tests_run']==0
static=json.loads((r/'LOCAL-CHECK.json').read_text());assert not static['errors']
assert sum(x.startswith('PASS ') for x in (out/'voice-js.log').read_text().splitlines())==16
vm=json.loads((out/'voice-mutants.log').read_text());assert len(vm)==3 and all(x['rejected'] and x['exit']!=0 for x in vm)
previous=r.parent/'local-checks-20261130';old=json.loads((previous/'FINAL-READBACK.json').read_text())
assert sha(previous/'SOURCE-SHA256SUMS')==old['source_manifest_sha256']
allowed={'Hamster.xcodeproj/project.pbxproj','HamsterKeyboard/HamsterKeyboardInputViewController.swift','Packages/HamsterKeyboardKit/Sources/Features/MinisInkOCRService.swift','Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatureHost.swift','Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatures.swift','Packages/HamsteriOS/Sources/UILayer/Settings/MinisInputSetupViewController.swift','SbxlmKeyboard/KeyboardViewController.swift','tools/validate_local_candidate.py','tools/finalize_ink_wiring.py','docs/CHINESE-INK-LOCAL.md','STATUS.md','LOCAL-CHECK.json'}
changed=[]
for line in (previous/'SOURCE-SHA256SUMS').read_text().splitlines():
 h,p=line.split('  ',1);assert (r/p).is_file(),p
 if sha(r/p)!=h:changed.append(p)
assert set(changed)<=allowed,changed
files=sorted(p for p in r.rglob('*') if p.is_file() and '.git' not in p.parts and '__pycache__' not in p.parts)
rows=[(sha(p),str(p.relative_to(r))) for p in files]
m=out/'SOURCE-SHA256SUMS';m.write_text(''.join(f'{h}  {p}\n' for h,p in rows))
for h,p in rows:assert sha(r/p)==h,p
sdk=json.loads((r.parent/'reviews/ink-20261130/SDK-CONTAINER-CHECK.json').read_text())
assert sdk['archive_sha256']=='1abcaeff5ca07c111b9fd75db31d978a9c939661634c2da936a417017511dca8'
result={'status':'LOCAL_DIGITAL_INK_ADAPTER_WIRED_DEPENDENCIES_RESOLVED_NOT_SWIFT_COMPILED_NOT_RELEASE_READY','source_files_hashed_and_readback':len(rows),'source_manifest_sha256':sha(m),'previous_manifest_preserved':True,'previous_source_files_missing':0,'changed_previous_files':changed,'static_errors':[],'plist_valid':static['checks']['plist_valid_count'],'ink_production_source_contracts_passed':27,'ink_source_mutants_rejected':6,'voice_production_js_fake_media_tests_passed':16,'voice_js_mutants_rejected':3,'native_swift_tests_run':0,'native_required_exit':2,'native_fixture_present':True,'digital_ink_source_adapter_wired':True,'handwriting_active_path_uses_image_OCR':False,'pods_resolved':bool(static['checks'].get('handwriting_sdk_dependency_resolution_verified')),'resolved_pod_count':static['checks'].get('resolved_pod_count',0),'podfile_lock_present':(r/'Podfile.lock').exists(),'pods_manifest_matches_lock':(r/'Podfile.lock').exists() and (r/'Pods/Manifest.lock').exists() and (r/'Podfile.lock').read_bytes()==(r/'Pods/Manifest.lock').read_bytes(),'handwriting_sdk_runtime_verified':False,'speech_in_place_on_ios155_verified':False,'handwriting_accuracy_verified':False,'sdk_extension_compatibility_verified':False,'linked_IPA_size_known':False,'runtime_memory_known':False,'chinese_model_downloaded':False,'swift_compiled':False,'ci':False,'pushed':False,'installed':False,'device_operations':False,'real_recording_or_recognition_requests':0,'audio_ink_or_dictionary_upload':False,'independent_dependency_agent_deliverable':False}
(out/'FINAL-READBACK.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
assert json.loads((out/'FINAL-READBACK.json').read_text())==result
print(json.dumps(result,ensure_ascii=False))
