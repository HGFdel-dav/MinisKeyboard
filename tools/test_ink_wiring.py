#!/usr/bin/env python3
"""SOURCE CONTRACTS ONLY: not Swift compilation or SDK execution."""
import json,re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
paths={
 'core':'Packages/HamsterKeyboardKit/Sources/Features/MinisInkEngine.swift',
 'permit':'Packages/HamsterKeyboardKit/Sources/Features/MinisInkWorkPermit.swift',
 'ui':'Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatures.swift',
 'backend':'HamsterKeyboard/MinisGoogleDigitalInkEngine.swift',
 'host':'Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatureHost.swift',
 'primary':'HamsterKeyboard/HamsterKeyboardInputViewController.swift',
 'secondary':'SbxlmKeyboard/KeyboardViewController.swift',
 'project':'Hamster.xcodeproj/project.pbxproj','pods':'Podfile'}
s={k:(root/v).read_text() for k,v in paths.items()}

def contracts(d):
 c,u,b,p=d['core'],d['ui'],d['backend'],d['pods']; checks={}
 def check(name,condition): checks[name]=bool(condition)
 check('uses_vector_strokes_not_OCR','MinisInkInput(strokes: canvas.strokes' in u and 'MinisInkOCRService.shared.recognize' not in u)
 check('timed_stroke_mapping','Stroke(points:' in b and 'StrokePoint(x: $0.x, y: $0.y, t: $0.timeMilliseconds)' in b)
 check('no_text_context_sent','preContext: nil' in b)
 check('fixed_chinese_identifier','identifier.languageTag == "zh-Hani-CN"' in b)
 check('input_size_bounds',all(t in c for t in ['strokes.count <= 128','stroke.count <= 1024','count <= 8192','width <= 1200','height <= 600']))
 check('input_time_validation','p.timeMilliseconds >= previous' in c and 'p.timeMilliseconds - origin <= 300_000' in c)
 check('input_nonfinite_validation','p.x.isFinite, p.y.isFinite' in c)
 check('timestamps_rebased','timeMilliseconds: p.timeMilliseconds - origin' in c)
 check('consent_before_factory','guard preferences.bool(forKey: Self.consentKey), let factory = factory' in c)
 check('no_implicit_model_download','prepareInk(download: false)' in u and 'guard downloadIfMissing else' in b)
 check('full_access_before_download','guard fullAccessAvailable?() == true' in u)
 check('foreground_wifi_only','allowsCellularAccess: false, allowsBackgroundDownloading: false' in b)
 check('original_field_guard','session.consume(ticket' in d['host'] and 'documentIdentifier' in d['host'])
 check('late_UI_operation_guard',u.count('self.requestID == id')==2 and 'self.generation == id' in u)
 check('clear_cancel_inference','if operationIsRecognition' in u and 'requestID = nil' in u)
 check('single_physical_slot','guard activeID == nil else' in b)
 revoke=b.split('  private func revoke(',1)[1].split('  private func finish(',1)[0]
 check('cancel_does_not_free_slot','activeID = nil' not in revoke and 'progress?.cancel()' in revoke)
 check('pending_work_gate',b.count('guard permit?.claim() == true')==2 and 'workPermit?.cancel()' in b)
 check('atomic_start_gate','NSLock()' in d['permit'] and 'guard !closed, !claimed' in d['permit'])
 check('deadline_revokes_delivery','self?.revoke(id, failure: .timedOut)' in b)
 check('bounded_candidates','options.maxResultCount = 5' in b and 'text.utf8.count <= 1024' in b)
 check('no_sdk_in_shared_package','import MLKit' not in c and 'import MLKit' not in u)
 check('lazy_primary_and_secondary',all('registerFactory { MinisGoogleDigitalInkEngine() }' in d[k] for k in ['primary','secondary']))
 check('two_build_phase_entries',all(d['project'].count(i)==2 for i in ['4D494E4953494E4B00000002','4D494E4953494E4B00000003']))
 check('fixed_core_dependencies',all(f"pod '{name}', '= {v}'" in p for name,v in [('MLKitDigitalInkRecognition','2.0.0'),('MLKitCommon','6.0.0'),('MLKitMDD','4.0.0')]))
 check('extension_safety_not_waived',"['APPLICATION_EXTENSION_API_ONLY'] = 'YES'" in p and "['APPLICATION_EXTENSION_API_ONLY'] = 'NO'" not in p)
 check('privacy_disclosure','诊断数据' in u and '不发送笔迹或输入框文字' in u)
 return checks
checks=contracts(s)
assert all(checks.values()),[k for k,v in checks.items() if not v]
mutations=[('image-fallback','ui','MinisInkInput(strokes: canvas.strokes','MinisInkOCRService.shared.recognize'),
 ('unbounded-points','core','count <= 8192','count <= 9999999'),
 ('consent-bypass','core','guard preferences.bool(forKey: Self.consentKey), let factory = factory','guard let factory = factory'),
 ('cellular-download','backend','allowsCellularAccess: false','allowsCellularAccess: true'),
 ('parallel-inference','backend','guard activeID == nil else','guard true else'),
 ('cancel-frees-physical-slot','backend','    revoked = true\n','    revoked = true\n    activeID = nil\n')]
rejected=[]
for name,key,old,new in mutations:
 assert old in s[key],name
 d=dict(s);d[key]=s[key].replace(old,new)
 broken=[k for k,v in contracts(d).items() if not v]
 assert broken, name
 rejected.append({'name':name,'source_contract_rejected':True,'failed_checks':broken})
print(json.dumps({'status':'SOURCE_CONTRACTS_ONLY','checks_passed':len(checks),'mutants':rejected,'swift_compiled':False,'sdk_recognition_tested':False},ensure_ascii=False,indent=2))
