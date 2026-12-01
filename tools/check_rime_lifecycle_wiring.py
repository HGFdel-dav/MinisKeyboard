#!/usr/bin/env python3
"""Source wiring checks only; no claim of Swift/Rime/UIKit execution."""
import hashlib, json, re, argparse
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('--evidence',type=Path,required=True); a=p.parse_args()
r=Path(__file__).resolve().parents[1]
paths={
'context':'Packages/HamsterKeyboardKit/Sources/RimeContext/RimeContext.swift',
'controller':'Packages/HamsterKeyboardKit/Sources/Controller/KeyboardInputViewController.swift',
'bridge':'Packages/HamsterKeyboardKit/Sources/RimeContext/MinisRimeNotificationBridge.swift',
'rime':'Packages/RimeKit/Sources/Swift/Rime.swift',
'lifecycle':'Packages/HamsterKeyboardKit/Sources/RimeContext/MinisRimeLifecycle.swift'}
s={k:(r/v).read_text() for k,v in paths.items()}; checks={}
c=s['context']; u=s['controller']
for name in ('deployment','syncRime','restRime'):
    m=re.search(r'  func '+name+r'\([^\n]*',c)
    if not m: checks[name+'_present']=False; continue
    end=c.find('\n  func ',m.end()); body=c[m.start():end if end>=0 else len(c)]
    markers=['rimeLifecycleLock.lock()','closeOwnedEngine()','RimeDataLease(shared: false','Rime.shared.shutdown()','try FileManager.recoverRimeDataTransactions()']
    positions=[body.find(x) for x in markers]
    checks[name+'_order']=all(x>=0 for x in positions) and positions==sorted(positions)
    checks[name+'_deferred_finalize']='defer { Rime.shared.shutdown() }' in body
    checks[name+'_deferred_unlock']='defer { rimeLifecycleLock.unlock() }' in body
checks['reset_transaction']='try FileManager.resetSandboxRimeDataPreservingDictionaries()' in c
checks['no_destructive_reset']='initSandboxSharedSupportDirectory(override: true)' not in c
checks['inverse_failure_preserves_selection']='if handled { rimeContext.selectCandidatePinyin = nil }' in u
checks['commit_no_force_unwrap']='return rimeAPI.getCommit(session)!' not in s['rime']
checks['commit_empty_safe']='return rimeAPI.getCommit(session) ?? ""' in s['rime']
checks['commit_session_guard']='guard session != 0 else { return "" }' in s['rime']
checks['notification_main_actor']='Task { @MainActor [weak context]' in s['bridge']
checks['notification_generation']='identifier: identifier' in s['bridge']
start=c[c.find('private func startOwnedEngine'):c.find('private func publishRimeStartup')]
checks['exclusive_start_lease']=re.search(r'RimeDataLease\(\s*shared: false, timeout: 1\.0,',start) is not None
checks['cancel_pending_start']='rimeLifecycle.invalidate(matching: startupIdentifier)' in c
checks['start_recovery']='try FileManager.recoverRimeDataTransactions()' in start
checks['cancel_lease_wait']='cancelled: { !self.rimeLifecycle.isCurrent(identifier) }' in start
checks['input_nonblocking']='guard rimeLifecycleLock.try() else { return false }' in c
checks['nested_input_recursive']='private let rimeLifecycleLock = NSRecursiveLock()' in c
result={'status':'SOURCE_WIRING_ONLY_PASS' if all(checks.values()) else 'SOURCE_WIRING_FAILED','checks':checks,'swift_compiled':False,'native_tests_run':0,'real_rime':False,'uikit':False,'source_sha256':{v:hashlib.sha256((r/v).read_bytes()).hexdigest() for v in paths.values()}}
a.evidence.mkdir(parents=True,exist_ok=True); (a.evidence/'RESULT.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result)); raise SystemExit(0 if all(checks.values()) else 1)
