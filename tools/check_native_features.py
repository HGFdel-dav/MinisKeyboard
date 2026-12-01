#!/usr/bin/env python3
"""Native host fixture. Missing Swift is NOT a passing feature test."""
import argparse,json,shutil,subprocess,tempfile
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--require-native',action='store_true');a=p.parse_args()
root=Path(__file__).resolve().parents[1]
compiler=shutil.which('swiftc')
if not compiler:
    print(json.dumps({'status':'NOT_RUN_MISSING_SWIFTC','swift_compiled':False,'tests_run':0}))
    raise SystemExit(2 if a.require_native else 77)
with tempfile.TemporaryDirectory(prefix='minis-feature-host-') as tmp:
    executable=Path(tmp)/'feature-tests'
    subprocess.run([compiler,'-parse-as-library',str(root/'Packages/HamsterKeyboardKit/Sources/Features/MinisFeatureSession.swift'),str(root/'tools/FeatureSessionHostTests.swift'),'-o',str(executable)],check=True)
    subprocess.run([str(executable)],check=True)
print(json.dumps({'status':'HOST_POLICY_ONLY_PASSED','ios_uikit_compiled':False}))
