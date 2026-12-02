#!/usr/bin/env python3
"""Required native Foundation gate: execute actual Swift, never a Python model.

Missing swiftc/source, compile error, failed/zero tests, missing real process-exit
checkpoints or source drift are NONZERO. Does not build iOS or execute Rime.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

p = argparse.ArgumentParser()
p.add_argument('--require-native', action='store_true', help='always required; retained for explicit callers')
p.add_argument('--evidence', type=Path, help='retained directory for commands, hashes, errors and result')
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
evidence = a.evidence or Path(tempfile.mkdtemp(prefix='minis-word-transaction-native-'))
evidence.mkdir(parents=True, exist_ok=True)
base = root / 'Packages/HamsterKit/Sources/Extensions'
production = [base / 'RimeUserDatabaseFiles.swift', base / 'RimeDataTransaction.swift']
tests = root / 'Packages/HamsterKit/Tests/Extensions/RimeUserDataProtectionTests.swift'
main = root / 'tools/word-transaction-tests/WordNativeMain.swift'
worker = root / 'tools/word-transaction-tests/WordTransactionCrashWorker.swift'
sources = [*production, tests, main, worker]
expected, expected_crashes = 41, 23
report = {'status': 'NOT_RUN', 'native_tests_run': 0, 'expected_tests': expected,
          'real_process_exit_checkpoints': 0, 'expected_process_exit_checkpoints': expected_crashes,
          'swift_compiled': False, 'evidence': str(evidence), 'ios_build': False,
          'rime_or_leveldb_running': False, 'device_verified': False,
          'zipfoundation_streaming_extractor_executed': False,
          'native_scope': 'production Foundation transaction, database tree helpers and ZIP preflight; not full iOS/ZIPFoundation extraction',
          'compiled_sources': [str(x.relative_to(root)) for x in production]}

def finish(status: str, code: int, **extra: object) -> None:
    report.update(status=status, **extra)
    (evidence / 'RESULT.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(code)

missing = [str(x.relative_to(root)) for x in sources if not x.is_file()]
if missing:
    finish('NOT_RUN_MISSING_SOURCE', 2, missing=missing)
binding = {str(x.relative_to(root)): hashlib.sha256(x.read_bytes()).hexdigest() for x in sources}
(evidence / 'SOURCE-SHA256.json').write_text(json.dumps(binding, indent=2) + '\n')
# A deleted test or a stale XCTestMain cannot turn the required gate green.
names = [n for n in re.findall(r'^  func (test\w+)\(\) throws', tests.read_text(), re.M)
         if not n.startswith('testActualExtractor')]
registered = re.findall(r'\("(test\w+)", RimeUserDataProtectionTests\.\1\)', main.read_text())
if len(names) != expected or len(set(names)) != expected or registered != names:
    finish('NATIVE_TEST_REGISTRATION_MISMATCH', 1, registered=len(registered), declared=len(names))
compiler = shutil.which('swiftc')
if not compiler:
    (evidence / 'tool-error.log').write_text('swiftc not found; no Swift was compiled or executed. Required gate fails closed.\n')
    finish('NOT_RUN_MISSING_SWIFTC', 2)
selected = subprocess.run(['xcode-select', '-p'], capture_output=True, text=True)
xctest_dir = Path(selected.stdout.strip()) / 'Platforms/MacOSX.platform/Developer/Library/Frameworks'
# The fixture imports XCTest; the framework is outside swiftc's default search path.
search = ['-F', str(xctest_dir), '-Xlinker', '-rpath', '-Xlinker', str(xctest_dir)] if xctest_dir.is_dir() else []
common = [compiler, '-swift-version', '5', '-parse-as-library', '-D', 'MINIS_WORD_HOST_FIXTURE', *search]
commands = {
    'worker': [*common, *map(str, production), str(worker), '-o', str(evidence / 'crash-worker')],
    'tests': [*common, *map(str, production), str(tests), str(main), '-o', str(evidence / 'word-tests')]
}
(evidence / 'compile-commands.json').write_text(json.dumps(commands, indent=2) + '\n')
for name, command in commands.items():
    try:
        compiled = subprocess.run(command, capture_output=True, text=True, timeout=240)
    except (OSError, subprocess.TimeoutExpired) as error:
        (evidence / (name + '-compile.log')).write_text(str(error) + '\n')
        finish('HOST_COMPILE_FAILED', 1, phase=name, error=type(error).__name__)
    (evidence / (name + '-compile.log')).write_text(compiled.stdout + compiled.stderr)
    if compiled.returncode:
        import sys
        sys.stderr.write('--- %s compile output ---\n' % name)
        sys.stderr.write((compiled.stdout or '')[-4000:])
        sys.stderr.write((compiled.stderr or '')[-4000:])
        sys.stderr.write('\n--- end %s compile output ---\n' % name)
        finish('HOST_COMPILE_FAILED', 1, phase=name, exit=compiled.returncode)
report['swift_compiled'] = True
environment = os.environ.copy()
environment['MINIS_WORD_CRASH_WORKER'] = str((evidence / 'crash-worker').resolve())
run_command = [str((evidence / 'word-tests').resolve())]
(evidence / 'run-command.json').write_text(json.dumps(run_command) + '\n')
try:
    run = subprocess.run(run_command, capture_output=True, text=True, timeout=240, env=environment)
except (OSError, subprocess.TimeoutExpired) as error:
    (evidence / 'run-error.log').write_text(str(error) + '\n')
    finish('HOST_EXECUTION_FAILED', 1, error=type(error).__name__)
output = run.stdout + run.stderr
(evidence / 'run.log').write_text(output)
counts = [(int(n), int(f)) for n, f in re.findall(r'Executed (\d+) tests?, with (\d+) failures?', output)]
verified = max((n for n, f in counts if f == 0), default=0)
crashes = len(re.findall(r'^MINIS_WORD_CRASH_REACHED ', output, re.M))
readback = {str(x.relative_to(root)): hashlib.sha256(x.read_bytes()).hexdigest() for x in sources}
passed = run.returncode == 0 and verified == expected and crashes == expected_crashes and readback == binding
finish('HOST_TRANSACTION_NATIVE_PASSED' if passed else 'HOST_TRANSACTION_NATIVE_FAILED',
       0 if passed else 1, native_tests_run=verified, real_process_exit_checkpoints=crashes,
       sources_unchanged_during_execution=readback == binding, execution_exit=run.returncode)
