#!/usr/bin/env python3
"""Offline three-slice assembly only; no compilation, staging or full-build receipt.

FrameworkAssembly(lock, work, toolchain, api, runner=None).run(inputs)
inputs: {slice_id: {framework_name: {'library': Path, 'headers': Path}}}.
All 36 archives and nonempty header directories are required. work must not exist.
runner follows subprocess.run's capture_output/text contract (test seam only).
"""
import os
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess

from artifacts import archive_name, check_framework, inspect_binary, inventory
from dependencies import LOCK, digest, load_lock, require, write_json

FRAMEWORKS = ('librime', 'librime-sbxlm', 'boost_atomic', 'boost_filesystem',
              'boost_regex', 'boost_system', 'boost_locale', 'libglog',
              'libleveldb', 'libmarisa', 'libopencc', 'libyaml-cpp')
SLICES = {'ios-arm64': ('iphoneos', 'arm64', 2),
          'ios-arm64-simulator': ('iphonesimulator', 'arm64', 7),
          'ios-x86_64-simulator': ('iphonesimulator', 'x86_64', 7)}
SIM = 'ios-arm64_x86_64-simulator'


def safe_path(value):
    """Reject traversal and symlinks, including symlinked existing ancestors."""
    p = Path(value)
    require('..' not in p.parts and '\\' not in str(p)
            and not any(ord(c) < 32 for c in str(p)), 'Unsafe path: ' + str(p))
    p = p.absolute()
    for q in (p, *p.parents):
        require(not q.is_symlink(), 'Symlink path: ' + str(q))
    return p


def tree(path):
    path = safe_path(path)
    require(path.is_dir(), 'Missing directory: ' + str(path))
    # inventory also rejects special files and case-colliding file paths.
    folded = set()
    for p in path.rglob('*'):
        safe_path(p)
        key = p.relative_to(path).as_posix().casefold()
        require(key not in folded, 'Case-colliding directory/file path')
        folded.add(key)
        require(p.is_file() or p.is_dir(), 'Special file: ' + str(p))
    result = inventory(path)
    require(result and not (path / 'artifact-manifest.json').exists(),
            'Empty headers or reserved manifest filename: ' + str(path))
    return result


def check_archive(path, arches, plat, lock, name, fat=False):
    path = safe_path(path)
    require(path.is_file(), 'Missing archive: ' + str(path))
    data = path.read_bytes()
    if fat:
        require(data[:4] in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'),
                'Expected universal simulator archive')
    else:
        require(data.startswith(b'!<arch>\n'), 'Expected thin static archive')
    objects = inspect_binary(data)
    if fat:
        # inspect_binary checked bounds first; universal members must themselves
        # be ar archives, not merely bare Mach-O objects with matching metadata.
        wide = data[:4] == b'\xca\xfe\xba\xbf'
        count = struct.unpack_from('>I', data, 4)[0]
        for i in range(count):
            offset = struct.unpack_from('>Q' if wide else '>I', data,
                                        16 + i * (32 if wide else 20))[0]
            require(data[offset:offset + 8] == b'!<arch>\n',
                    'Universal slice is not a static archive')
    require({o['arch'] for o in objects} == set(arches), 'Archive architecture mismatch')
    require(all(o['platform'] == plat and o['sdk'] == '15.5.0'
                and o['minimum'] == '15.0.0' for o in objects),
            'Archive platform/SDK/deployment mismatch')
    if name in lock['engines']:
        for arch in arches:
            symbols = set().union(*(o['symbols'] for o in objects if o['arch'] == arch))
            require({'_' + s for s in lock['abi_contract']['required_c_symbols']} <= symbols,
                    'Engine C exports missing: ' + name)
            require('_RimeReplaceInput' not in symbols, 'Application-owned symbol in engine')
            require(all(any(s in x for x in symbols)
                        for s in lock['abi_contract']['required_module_symbols']),
                    'Engine static module linkage missing: ' + name)


class FrameworkAssembly:
    def __init__(self, lock, work, toolchain, api, runner=None):
        self.lock, self.work = lock, safe_path(work)
        self.toolchain, self.api = toolchain, api
        self.runner = runner or subprocess.run
        self.commands = []
        self.env = {k: v for k, v in os.environ.items()
                    if k in ('PATH', 'HOME', 'TMPDIR', 'DEVELOPER_DIR')}
        self.env.update(LC_ALL='C', LANG='C', TZ='UTC')

    def gates(self):
        require(platform.system() == 'Darwin', 'Darwin required for XCFramework assembly')
        require(self.lock == load_lock(), 'Assembly requires the unchanged project lock')
        tc = self.lock['toolchain']
        require(tc['iphoneos_sdk'] == tc['iphonesimulator_sdk'] == '15.5'
                and tc['deployment_target'] == '15.0', 'Only locked SDK 15.5/minimum 15.0')
        require(tuple(self.lock['frameworks']) == FRAMEWORKS, 'Exact twelve frameworks required')
        require(len(self.lock['slices']) == 3 and
                {s['id']: (s['sdk'], s['arch'], s['platform'])
                 for s in self.lock['slices']} == SLICES, 'Exact three slices required')
        require(self.toolchain.get('status') == 'PASS', 'Toolchain preflight required')
        for k, v in tc.items():
            if k != 'python_minimum':
                require(self.toolchain.get(k) == v, 'Toolchain differs from lock: ' + k)
        require(self.api.get('status') == 'PASS'
                and set(self.api.get('engines', {})) == set(self.lock['engines'])
                and all(e.get('status') == 'PASS' for e in self.api['engines'].values()),
                'Both engine source ABI gates must pass')

    def command(self, argv):
        self.gates()
        argv = list(map(str, argv))
        entry = {'argv': argv, 'status': 'RUNNING'}
        self.commands.append(entry)
        write_json(self.work / 'commands.json', self.commands)
        stem = self.work / ('command-%03d' % len(self.commands))
        try:
            p = self.runner(argv, cwd=str(self.work), env=self.env,
                            text=True, capture_output=True)
            stem.with_suffix('.stdout.log').write_text(p.stdout or '', encoding='utf-8')
            stem.with_suffix('.stderr.log').write_text(p.stderr or '', encoding='utf-8')
            entry['returncode'] = p.returncode
            require(p.returncode == 0, 'Assembly command failed: ' + str(stem))
            entry['status'] = 'PASS'
            return (p.stdout or '').strip()
        except BaseException as exc:
            entry.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            if not stem.with_suffix('.stderr.log').exists():
                stem.with_suffix('.stderr.log').write_text(str(exc), encoding='utf-8')
                stem.with_suffix('.stdout.log').write_text('', encoding='utf-8')
            raise
        finally:
            write_json(self.work / 'commands.json', self.commands)

    def run(self, inputs):
        self.gates()
        require(not self.work.exists(), 'Refusing existing assembly output')
        require(set(inputs) == set(SLICES), 'All three input slices required')
        checked, provenance = {}, {}
        # Validate everything before the first command or output directory creation.
        for sid, (_, arch, plat) in SLICES.items():
            require(set(inputs[sid]) == set(FRAMEWORKS), 'Exact twelve libraries per slice required')
            checked[sid], provenance[sid] = {}, {}
            for name in FRAMEWORKS:
                item = inputs[sid][name]
                require(set(item) == {'library', 'headers'}, 'Expected library/headers mapping')
                lib, headers = safe_path(item['library']), safe_path(item['headers'])
                for p in (lib, headers):
                    require(p != self.work and self.work not in p.parents
                            and p not in self.work.parents, 'Input/output overlap')
                check_archive(lib, {arch}, plat, self.lock, name)
                hdr = tree(headers)
                checked[sid][name] = (lib, headers, hdr)
                provenance[sid][name] = {'library': str(lib), 'sha256': digest(lib),
                                         'headers': str(headers), 'header_files': hdr}
        for name in FRAMEWORKS:
            require(checked['ios-arm64-simulator'][name][2] ==
                    checked['ios-x86_64-simulator'][name][2],
                    'Simulator headers differ between architectures: ' + name)
        self.work.mkdir(parents=True, exist_ok=False)
        report = {'format': 1, 'status': 'RUNNING', 'scope': 'XCFRAMEWORK_ASSEMBLY_ONLY',
                  'complete_rime_build': False, 'link_smoke': 'NOT_RUN',
                  'device_acceptance': 'NOT_RUN', 'lock_sha256': digest(LOCK),
                  'source_api': self.api, 'toolchain': self.toolchain,
                  'inputs': provenance, 'frameworks': {}}
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode changed')
            for sdk in ('iphoneos', 'iphonesimulator'):
                require(self.command(['xcrun', '--sdk', sdk, '--show-sdk-version']) == '15.5',
                        'Selected SDK changed')
            for name in FRAMEWORKS:
                staged = {}
                for sid in ('ios-arm64', 'ios-arm64-simulator', 'ios-x86_64-simulator'):
                    lib, headers, hdr = checked[sid][name]
                    require(digest(lib) == provenance[sid][name]['sha256'] and tree(headers) == hdr,
                            'Inputs changed after validation')
                    dst = self.work / 'staged' / name / sid
                    dst.mkdir(parents=True)
                    shutil.copyfile(lib, dst / archive_name(name))
                    shutil.copytree(headers, dst / 'Headers')
                    staged[sid] = dst
                merged = self.work / 'merged' / name / archive_name(name)
                merged.parent.mkdir(parents=True)
                self.command(['xcrun', 'lipo', '-create',
                    staged['ios-arm64-simulator'] / archive_name(name),
                    staged['ios-x86_64-simulator'] / archive_name(name), '-output', merged])
                check_archive(merged, {'arm64', 'x86_64'}, 7, self.lock, name, fat=True)
                xc = self.work / 'Frameworks' / (name + '.xcframework')
                require(not xc.exists() and not xc.is_symlink(), 'Refusing existing framework')
                self.command(['xcodebuild', '-create-xcframework',
                    '-library', staged['ios-arm64'] / archive_name(name),
                    '-headers', staged['ios-arm64'] / 'Headers',
                    '-library', merged, '-headers', staged['ios-arm64-simulator'] / 'Headers',
                    '-output', xc])
                tree(xc)  # Reject symlinks/special files before any output reads.
                expected_files = {'Info.plist'}
                with (xc / 'Info.plist').open('rb') as stream:
                    info = plistlib.load(stream)
                require(all(s.get('HeadersPath') == 'Headers'
                            for s in info.get('AvailableLibraries', [])),
                        'Unexpected Info.plist HeadersPath')
                # Verify the real framework including headers, not a projection.
                for ident, sid in (('ios-arm64', 'ios-arm64'),
                                   (SIM, 'ios-arm64-simulator')):
                    expected = checked[sid][name][2]
                    require(tree(xc / ident / 'Headers') == expected, 'Output headers changed')
                    expected_files.update(ident + '/Headers/' + f for f in expected)
                    expected_files.add(ident + '/' + archive_name(name))
                    source_lib = (staged['ios-arm64'] / archive_name(name)
                                  if ident == 'ios-arm64' else merged)
                    require(digest(xc / ident / archive_name(name)) == digest(source_lib),
                            'XCFramework archive differs from assembly input')
                require(set(inventory(xc)) == expected_files, 'Unexpected framework output files')
                result = check_framework(self.work, name, self.lock, require_headers=True)
                report['frameworks'][name] = {'status': 'STATICALLY_VERIFIED',
                                              'slices': result, 'files': inventory(xc)}
                write_json(self.work / 'assembly-manifest.json', report)
            require(len(report['frameworks']) == 12, 'Incomplete assembly')
            report['status'] = 'XCFRAMEWORKS_STATICALLY_VERIFIED_ONLY'
            return report
        except BaseException as exc:
            report.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(self.work / 'assembly-manifest.json', report)
