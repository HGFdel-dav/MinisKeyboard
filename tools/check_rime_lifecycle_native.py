#!/usr/bin/env python3
"""Actual production Swift lifecycle policy; never a Rime/iOS success receipt."""
import argparse, hashlib, json, re, shutil, subprocess, tempfile
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument('--require-native', action='store_true', help='Missing Swift always fails')
p.add_argument('--evidence', type=Path, help='Persist receipts even when required tools are missing')
a = p.parse_args()
r = Path(__file__).resolve().parents[1]
sources = [r/'Packages/HamsterKeyboardKit/Sources/RimeContext/MinisRimeLifecycle.swift',
           r/'tools/RimeLifecycleHostTests.swift']
if not all(x.is_file() for x in sources):
    print(json.dumps({'status':'MISSING_SOURCE','native_tests_run':0})); raise SystemExit(2)
evidence = a.evidence or Path(tempfile.mkdtemp(prefix='minis-rime-lifecycle-'))
evidence.mkdir(parents=True, exist_ok=True)
hashes = {str(x.relative_to(r)): hashlib.sha256(x.read_bytes()).hexdigest() for x in sources}
(evidence/'SOURCE-SHA256.json').write_text(json.dumps(hashes, indent=2))
swift = shutil.which('swiftc')
if not swift:
    result = {'status':'NOT_RUN_MISSING_SWIFTC','native_tests_run':0,'swift_compiled':False,
              'ios_compiled':False,'rime_or_uikit_executed':False,'source_sha256':hashes}
    (evidence/'RESULT.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result)); raise SystemExit(2)
cmd = [swift, '-swift-version', '5', '-parse-as-library', *map(str,sources), '-o', str(evidence/'lifecycle-tests')]
(evidence/'SOURCE-SHA256.json').write_text(json.dumps(hashes, indent=2))
(evidence/'compile-command.json').write_text(json.dumps(cmd))
try:
    c = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    (evidence/'compile.log').write_text(c.stdout+c.stderr)
    if c.returncode:
        print(json.dumps({'status':'SWIFT_COMPILE_FAILED','native_tests_run':0,'evidence':str(evidence)})); raise SystemExit(1)
    v = subprocess.run([str(evidence/'lifecycle-tests')], capture_output=True, text=True, timeout=90)
    (evidence/'run.log').write_text(v.stdout+v.stderr)
except (OSError, subprocess.TimeoutExpired) as e:
    print(json.dumps({'status':'NATIVE_PROCESS_FAILED','native_tests_run':0,'error':type(e).__name__,'evidence':str(evidence)})); raise SystemExit(1)
match = re.fullmatch(r'.*MINIS_RIME_LIFECYCLE_TESTS=(12)\s*', v.stdout, re.S)
unchanged = hashes == {str(x.relative_to(r)): hashlib.sha256(x.read_bytes()).hexdigest() for x in sources}
passed = v.returncode == 0 and match is not None and unchanged
print(json.dumps({'status':'HOST_LIFECYCLE_POLICY_ONLY_PASSED' if passed else 'HOST_LIFECYCLE_FAILED',
                  'native_tests_run':12 if passed else 0, 'swift_compiled':True, 'ios_compiled':False,
                  'rime_or_uikit_executed':False, 'source_unchanged':unchanged, 'evidence':str(evidence)}))
raise SystemExit(0 if passed else 1)
