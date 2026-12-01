#!/usr/bin/env python3
"""Host Swift core tests only, never an iOS build or device invocation."""
import argparse,json,shutil,subprocess,tempfile
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--require-native',action='store_true');a=p.parse_args()
r=Path(__file__).resolve().parents[1]; swift=shutil.which('swiftc')
if not swift:
 print(json.dumps({'status':'NOT_RUN_MISSING_SWIFTC','native_tests_run':0,'swift_compiled':False,'sdk_recognition_tested':False}))
 raise SystemExit(2 if a.require_native else 0)
# Retain generated test directory and commands as evidence; do not delete files.
t=Path(tempfile.mkdtemp(prefix='minis-ink-core-'))
shutil.copyfile(r/'tools/InkInputHostTests.swift',t/'main.swift')
sources=[r/'Packages/HamsterKeyboardKit/Sources/Features'/f for f in ['MinisInkEngine.swift','MinisInkWorkPermit.swift']]
cmd=[swift,'-swift-version','5',*map(str,sources),str(t/'main.swift'),'-o',str(t/'ink-core-tests')]
(t/'compile-command.json').write_text(json.dumps(cmd))
c=subprocess.run(cmd,capture_output=True,text=True);(t/'compile.log').write_text(c.stdout+c.stderr)
if c.returncode: print(json.dumps({'status':'HOST_SWIFT_COMPILE_FAILED','evidence':str(t),'native_tests_run':0}));raise SystemExit(c.returncode)
v=subprocess.run([str(t/'ink-core-tests')],capture_output=True,text=True);(t/'run.log').write_text(v.stdout+v.stderr)
print(v.stdout,end='');print(json.dumps({'status':'HOST_CORE_ONLY','exit':v.returncode,'evidence':str(t),'sdk_recognition_tested':False,'ios_build':False}))
raise SystemExit(v.returncode)
