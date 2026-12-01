#!/usr/bin/env python3
"""Production portable C checks plus REQUIRED Swift/ObjC/Xcode acceptance.

No iOS machine code is produced by --host-only. Missing native tools is exit 2,
never a skip/pass. Default is --require-native. No network or device commands.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'Packages/RimeKit'
SOURCE = KIT / 'Sources/ObjC/rime_input_compat.c'
TEST = ROOT / 'tools/rime-input-tests/input_host_test.c'
UPSTREAM_SHA = '92deb0176e1e9625876184ff740c74694b9b216b14e64d8702ebe1b247514814'
NATIVE_NAMES = {
    'testSwiftRejectsInvalidSignedAndOverflowRanges', 'testSwiftRejectsEmbeddedNUL',
    'testObjCBridgeRejectsInvalidSignedAndInactiveSession',
    'testInactiveSwiftReplacementDoesNotCreateSession',
    'testRequiredRealEngineInputReplacement',
}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def native_log_ok(text, code):
    counts = [(int(n), int(f)) for n, f in re.findall(
        r'Executed (\d+) tests?, with (\d+) failures?', text)]
    passed = set()
    for line in text.splitlines():
        if 'Test Case ' in line and " passed (" in line:
            passed.update(name for name in NATIVE_NAMES if name in line)
    return (code == 0 and bool(counts) and max(n for n, _ in counts) == 5 and
            all(f == 0 for _, f in counts) and passed == NATIVE_NAMES and
            not re.search(r'\b[1-9]\d* skipped\b|XCTSkip|TEST FAILED', text))

def run(command, log, cwd=None, timeout=180):
    try:
        done = subprocess.run(command, capture_output=True, text=True,
                              cwd=cwd, timeout=timeout)
        text = done.stdout + done.stderr
        code = done.returncode
    except (OSError, subprocess.TimeoutExpired, MemoryError) as error:
        text = f'{type(error).__name__}: {error}'
        code = 125
    log.with_suffix('.command.json').write_text(json.dumps([str(x) for x in command], indent=2) + '\n')
    log.write_text(text)
    return code, text

def body(header):
    text = re.sub(r'RIME_FLAVORED\((\w+)\)', r'\1', header.read_text())
    match = re.search(r'typedef struct rime_api_t\s*\{(.*?)\}\s*RimeApi;', text, re.S)
    if not match:
        raise ValueError('missing RimeApi definition')
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', match[1], flags=re.S)
    return text, re.findall(r'[A-Za-z_]\w*|[^\s]', text)

def abi_check(compiler, upstream, evidence):
    if not upstream.is_file() or digest(upstream) != UPSTREAM_SHA:
        return {'status': 'FAIL_PINNED_UPSTREAM_HEADER_REQUIRED'}
    local = KIT / 'Sources/C/rime_api.h'
    lhs, local_tokens = body(local)
    rhs, upstream_tokens = body(upstream)
    if local_tokens != upstream_tokens:
        return {'status': 'FAIL_HEADER_SIGNATURES', 'same_tokens': False}
    names = re.findall(r'\(\s*\*(\w+)\)', rhs)
    probe = '#include <stdio.h>\n#include <stddef.h>\n#include "PROBE_HEADER"\nint main(void){\n'
    for typ in ('RimeApi', 'RimeStringSlice', 'RimeComposition', 'RimeContext', 'RimeCandidatePreview'):
        probe += f'printf("{typ}=%zu\\n", sizeof({typ}));\n'
    for name in ['data_size'] + names:
        probe += f'printf("{name}=%zu\\n", offsetof(RimeApi, {name}));\n'
    probe += 'return 0;}\n'
    values = []
    for tag, header in [('local', local), ('official', upstream)]:
        path = evidence / f'abi-{tag}.c'
        path.write_text(probe.replace('PROBE_HEADER', str(header)))
        exe = evidence / f'abi-{tag}'
        code, _ = run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', str(path), '-o', str(exe)], evidence / f'abi-{tag}-compile.log')
        if code:
            return {'status': 'FAIL_ABI_PROBE_COMPILE'}
        code, out = run([str(exe)], evidence / f'abi-{tag}-run.log')
        if code:
            return {'status': 'FAIL_ABI_PROBE_RUN'}
        values.append(out)
    return {'status': 'PASS' if values[0] == values[1] else 'FAIL_OFFSETS',
            'function_slots': len(names), 'signatures_equal': True,
            'host_layout_only': True, 'upstream_sha256': digest(upstream)}

def host_check(evidence, upstream):
    compiler = shutil.which('clang')
    if not compiler:
        return {'status': 'FAIL_MISSING_CLANG', 'tests_run': 0}
    abi = abi_check(compiler, upstream, evidence)
    variants = []
    base = ['-D_POSIX_C_SOURCE=200809L', '-Wall', '-Wextra', '-Werror',
            '-I', str(KIT / 'Sources/C')]
    specs = [('c-default-O0', compiler, ['-std=c11', '-O0'], None, 71),
             ('c-default-O2', compiler, ['-std=c11', '-O2'], None, 71),
             ('explicit-disabled', compiler, ['-std=c11', '-O2'], 0, 1)]
    cxx = shutil.which('clang++')
    if cxx:
        specs.append(('cxx-default-O2', cxx, ['-x', 'c++', '-std=c++17', '-O2'], None, 71))
    for tag, cc, language, contract, expected in specs:
        exe = evidence / tag
        flags = []
        if contract is not None:
            flags += [f'-DMINIS_RIME_REPLACE_CONTRACT={contract}']
        wrapped = sys.platform.startswith('linux')
        if wrapped:
            flags += ['-DMINIS_RIME_TEST_WRAP_MALLOC=1', '-Wl,--wrap=malloc']
        elif contract != 0:
            expected -= 1
        cmd = [cc] + language + base + flags + [str(SOURCE), str(TEST), '-o', str(exe)]
        code, _ = run(cmd, evidence / f'{tag}-compile.log')
        if code:
            variants.append({'variant': tag, 'status': 'FAIL_COMPILE', 'tests_run': 0})
            continue
        code, text = run([str(exe)], evidence / f'{tag}-run.log')
        try:
            data = json.loads(text.strip())
        except ValueError:
            data = {}
        okay = code == 0 and data.get('status') == 'PASS' and data.get('tests') == expected and data.get('assertions', 0) > expected
        variants.append({'variant': tag, 'status': 'PASS' if okay else 'FAIL_EXECUTION',
                         'tests_run': data.get('tests', 0), 'assertions': data.get('assertions', 0),
                         'contract': 1 if contract is None else contract, 'used_production_default': contract is None, 'expected_tests': expected})
    obj = evidence / 'production-input.o'
    code, _ = run([compiler, '-std=c11', '-O2', '-c', str(SOURCE), '-o', str(obj)], evidence / 'symbols-compile.log')
    nm = shutil.which('llvm-nm') or shutil.which('nm')
    symbol_ok = False
    if code == 0 and nm:
        code, text = run([nm, str(obj)], evidence / 'symbols.log')
        symbol_ok = code == 0 and bool(re.search(r'\bT RimeReplaceInput\b', text)) and not re.search(r'\bU (RimeReplaceInput|RimeSetInput)\b', text)
    return {'status': 'PASS' if abi['status'] == 'PASS' and variants and all(v['status'] == 'PASS' for v in variants) and symbol_ok else 'FAIL',
            'abi': abi, 'variants': variants, 'local_export_no_missing_deprecated_input_symbol': symbol_ok,
            'real_rime': 'NOT_RUN', 'sanitizers': 'NOT_RUN_NOT_PART_OF_DEFAULT_GATE'}

def native_check(evidence, scheme, destination):
    missing = [name for name in ('swiftc', 'xcodebuild', 'xcrun') if not shutil.which(name)]
    if missing:
        return {'status': 'NOT_RUN_MISSING_REQUIRED_TOOLS', 'missing': missing,
                'tests_run': 0, 'swift_compiled': False, 'objc_compiled': False,
                'real_rime': 'NOT_RUN'}, 2
    code, sdk = run(['xcrun', '--sdk', 'iphonesimulator15.5', '--show-sdk-path'], evidence / 'sdk.log')
    if code or not sdk.strip():
        return {'status': 'NOT_RUN_REQUIRED_SDK_15_5_MISSING', 'tests_run': 0, 'real_rime': 'NOT_RUN'}, 2
    # An iOS SIMULATOR only. Never use generic/platform=iOS or a device UDID.
    if not destination.startswith('platform=iOS Simulator,') or 'OS=15.5' not in destination:
        return {'status': 'FAIL_DESTINATION_MUST_BE_IOS_15_5_SIMULATOR', 'tests_run': 0, 'real_rime': 'NOT_RUN'}, 1
    command = ['xcodebuild', 'test', '-scheme', scheme, '-sdk', 'iphonesimulator15.5',
               '-destination', destination, '-parallel-testing-enabled', 'NO',
               '-derivedDataPath', str(evidence / 'DerivedData'),
               '-resultBundlePath', str(evidence / 'InputReplacement.xcresult'),
               'CODE_SIGNING_ALLOWED=NO']
    code, text = run(command, evidence / 'xcode-test.log', cwd=KIT, timeout=1800)
    passed = native_log_ok(text, code)
    return {'status': 'APPLICATION_V1_NATIVE_PASS' if passed else 'FAIL_NATIVE_COMPILE_OR_TESTS',
            'tests_run': 5 if passed else 0, 'exit': code,
            'swift_compiled': passed, 'objc_compiled': passed,
            'real_rime': 'PASS_APPLICATION_V1' if passed else 'NOT_VERIFIED',
            'historical_semantics': 'NOT_CLAIMED_EXPLICIT_NEW_CONTRACT', 'release_ready': False}, 0 if passed else 1

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--host-only', action='store_true', help='explicitly NOT a native/engine pass')
    mode.add_argument('--require-native', action='store_true', help='default: native tools/tests are mandatory')
    parser.add_argument('--evidence-dir', type=Path)
    parser.add_argument('--upstream-header', type=Path, default=ROOT.parent / 'upstream-librime-current/src/rime_api.h')
    parser.add_argument('--scheme', default='RimeKit-Package')
    parser.add_argument('--destination', default='platform=iOS Simulator,name=iPhone 13,OS=15.5')
    args = parser.parse_args()
    evidence = args.evidence_dir or ROOT.parent / 'reviews/rime-input-implementation-20261201/checks'
    evidence.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in KIT.rglob('*') if p.is_file() and '.build' not in p.parts)
    files += sorted((ROOT / 'tools/rime-input-tests').glob('*'))
    files = [p for p in files if p.is_file()] + [Path(__file__).resolve()]
    binding = {str(p.relative_to(ROOT)): digest(p) for p in files}
    report = {'status': 'FAIL', 'production_contract': 'UTF8_RANGE_END_CARET_V1_ENABLED_DEFAULT_1',
              'sdk_hard_constraint': '15.5', 'native_required': not args.host_only,
              'source_sha256': binding, 'ios_device_build': 'NOT_RUN',
              'ios_install_or_device_operation': False, 'release_ready': False}
    exit_code = 1
    try:
        report['host'] = host_check(evidence, args.upstream_header)
        if report['host']['status'] == 'PASS':
            if args.host_only:
                report['native'] = {'status': 'NOT_RUN_EXPLICIT_HOST_ONLY', 'tests_run': 0, 'real_rime': 'NOT_RUN'}
                report['status'] = 'HOST_ONLY_PASS_NOT_NATIVE'
                exit_code = 0
            else:
                report['native'], exit_code = native_check(evidence, args.scheme, args.destination)
                report['status'] = 'APPLICATION_V1_NATIVE_PASS_NOT_DEVICE_VERIFIED' if exit_code == 0 else 'REQUIRED_NATIVE_NOT_PASSED'
        else:
            report['native'] = {'status': 'NOT_RUN_HOST_FAILED', 'tests_run': 0, 'real_rime': 'NOT_RUN'}
    except (OSError, ValueError, KeyError, MemoryError) as error:
        report['error'] = f'{type(error).__name__}: {error}'
    readback = {str(p.relative_to(ROOT)): digest(p) for p in files if p.is_file()}
    report['sources_unchanged_during_execution'] = readback == binding
    if readback != binding:
        report['status'] = 'FAIL_SOURCES_CHANGED_DURING_EXECUTION'
        exit_code = 1
    report['exit'] = exit_code
    report['evidence'] = str(evidence)
    (evidence / 'RESULT.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(report, ensure_ascii=False))
    return exit_code

if __name__ == '__main__':
    raise SystemExit(main())
