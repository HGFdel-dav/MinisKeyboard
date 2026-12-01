#!/usr/bin/env python3
"""Host-only mutation checks; never modifies the production source.

Each mutant must compile, then fail the real C harness. Compile failure is NOT
counted as a killed mutant. Evidence is outside the project source tree.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'Packages/RimeKit/Sources/ObjC/rime_input_compat.c'
HEADERS = ROOT / 'Packages/RimeKit/Sources/C'
TEST = Path(__file__).with_name('input_host_test.c')
MUTANTS = [
    ('range-count-not-remaining', 'count > length - pos', 'count > length', 1),
    ('utf8-boundary-bypass', 'return pos == length ||', 'return pos <= length ||', 1),
    ('embedded-nul-accepted', '!valid_utf8(replacement.str, replacement.length)',
     '(replacement.length == SIZE_MAX && !valid_utf8(replacement.str, replacement.length))', 1),
    ('drop-suffix', 'length - pos - count);', '0);', 1),
    ('extra-caret-update', 'free(next);', 'api->set_caret_pos(session, caret);\n  free(next);', 1),
    ('engine-rejection-reported-success', 'accepted ? MinisRimeInputOK : MinisRimeInputEngineRejected',
     'accepted ? MinisRimeInputOK : MinisRimeInputOK', 1),
    ('legacy-version-slot-accepted', 'strcmp(version, MINIS_RIME_INPUT_VERSION) != 0',
     '(strcmp(version, MINIS_RIME_INPUT_VERSION) != 0 && api->data_size < 0)', 1),
    ('explicit-disable-bypassed', 'return MINIS_RIME_REPLACE_CONTRACT == 1;',
     'return MINIS_RIME_REPLACE_CONTRACT >= 0;', 0),
]

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence-dir', type=Path, default=ROOT.parent / 'reviews/rime-input-implementation-20261201/mutants')
    a = p.parse_args()
    a.evidence_dir.mkdir(parents=True, exist_ok=True)
    original = SOURCE.read_bytes()
    compiler = shutil.which('clang')
    results = []
    for name, before, after, contract in MUTANTS:
        directory = a.evidence_dir / name
        (directory / 'Sources/ObjC').mkdir(parents=True, exist_ok=True)
        shutil.copytree(HEADERS, directory / 'Sources/C', dirs_exist_ok=True)
        code = original.decode()
        if code.count(before) != 1:
            raise SystemExit(f'mutation anchor not unique: {name}')
        mutant = directory / 'Sources/ObjC/rime_input_compat.c'
        mutant.write_text(code.replace(before, after))
        exe = directory / 'test'
        command = [compiler, '-std=c11', '-O0', '-D_POSIX_C_SOURCE=200809L', '-Wall', '-Wextra', '-Werror',
                   '-I', str(HEADERS), f'-DMINIS_RIME_REPLACE_CONTRACT={contract}', str(mutant), str(TEST), '-o', str(exe)]
        (directory / 'compile-command.json').write_text(json.dumps(command, indent=2) + '\n')
        build = subprocess.run(command, capture_output=True, text=True, timeout=180)
        (directory / 'compile.log').write_text(build.stdout + build.stderr)
        item = {'name': name, 'compiled': build.returncode == 0, 'killed_by_test': False}
        if not build.returncode:
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            (directory / 'run.log').write_text(run.stdout + run.stderr)
            item.update(killed_by_test=run.returncode != 0, exit=run.returncode)
        results.append(item)
    unchanged = SOURCE.read_bytes() == original
    passed = unchanged and len(results) == 8 and all(x['compiled'] and x['killed_by_test'] for x in results)
    report = {'status': 'PASS' if passed else 'FAIL', 'mutants': results, 'production_unchanged': unchanged,
              'production_sha256': hashlib.sha256(original).hexdigest(), 'real_rime': 'NOT_RUN'}
    (a.evidence_dir / 'RESULT.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return 0 if passed else 1

if __name__ == '__main__':
    raise SystemExit(main())
