#!/usr/bin/env python3
"""Offline host OpenCC -> BASE SharedSupport subpipeline (not engine artifacts).

Upstream data/CMakeLists.txt owns dictionary generation (including regional
phrase generation); never run an iOS executable as a dictionary generator.
No upstream bootstrap/download/install-plugins script is invoked.
"""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

from dependencies import (Failure, digest, extract_source, fetch_sources,
                          require, source_api_check, sources_by_id, write_json)
from artifacts import check_support


def require_gates(toolchain, api, lock=None):
    # Recheck the actual host even when the caller passes stale PASS receipts.
    require(platform.system() == 'Darwin', 'Darwin required before any build command')
    require(toolchain.get('status') == 'PASS', 'macOS toolchain gate failed')
    require(api.get('status') == 'PASS', 'Both engine source API contracts must pass')
    require(set(api.get('engines', {})) == {'librime', 'librime-sbxlm'} and
            all(x.get('status') == 'PASS' for x in api['engines'].values()),
            'Both individual engine source API contracts must pass')
    if lock is not None:
        for key in ('xcode_version', 'xcode_build', 'cmake_version',
                    'iphoneos_sdk', 'macosx_sdk'):
            require(toolchain.get(key) == lock['toolchain'][key],
                    'Toolchain receipt differs from lock: ' + key)


class HostSupportBuilder:
    """One fresh, non-resumable workspace. All subprocesses pass both gates.

    The runner is injectable for unit tests only; the CLI has no bypass flag.
    A success here is a resource receipt, NEVER a 12-framework build receipt.
    """
    def __init__(self, lock, cache, work, toolchain, api, runner=None):
        self.lock = lock
        self.cache = Path(cache).resolve()
        self.work = Path(work).resolve()
        self.toolchain = toolchain
        self.api = api
        self.runner = runner or subprocess.run
        self.commands = []
        self.env = {k: v for k, v in os.environ.items()
                    if k in ('PATH', 'HOME', 'TMPDIR', 'DEVELOPER_DIR', 'SYSTEMROOT')}
        self.env.update(LC_ALL='C', LANG='C', TZ='UTC',
                        SOURCE_DATE_EPOCH=str(lock['source_date_epoch']),
                        CMAKE_BUILD_PARALLEL_LEVEL='1', GIT_TERMINAL_PROMPT='0')
        self.env['CMAKE_GENERATOR'] = 'Unix Makefiles'
        self.sources = self.work / 'sources'
        self.build = self.work / 'host-build'
        self.install = self.work / 'host-install'

    def command(self, argv, cwd=None):
        require_gates(self.toolchain, self.api, self.lock)
        argv = [str(x) for x in argv]
        entry = {'argv': argv, 'cwd': str(cwd or self.work), 'status': 'RUNNING'}
        self.commands.append(entry)
        write_json(self.work / 'commands.json', self.commands)
        index = len(self.commands)
        try:
            proc = self.runner(argv, cwd=str(cwd or self.work), env=self.env,
                               text=True, capture_output=True)
            (self.work / ('command-%03d.stdout.log' % index)).write_text(
                proc.stdout or '', encoding='utf-8')
            (self.work / ('command-%03d.stderr.log' % index)).write_text(
                proc.stderr or '', encoding='utf-8')
            entry['returncode'] = proc.returncode
            entry['status'] = 'PASS' if proc.returncode == 0 else 'FAIL'
            require(proc.returncode == 0, 'Host command failed; see command-%03d logs' % index)
            return (proc.stdout or '').strip()
        except BaseException:
            entry['status'] = 'FAIL'
            raise
        finally:
            write_json(self.work / 'commands.json', self.commands)

    def run(self, lock_sha, create_support, project):
        require_gates(self.toolchain, self.api, self.lock)
        # Never trust caller-provided source/API receipts to authorize compilation.
        verified = fetch_sources(self.lock, self.cache, offline=True)
        self.api = source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        require(not self.work.exists(), 'Build workspace must not already exist')
        require(self.work != self.cache and self.cache not in self.work.parents
                and self.work not in self.cache.parents, 'Workspace/cache must not overlap')
        self.work.mkdir(parents=True)
        receipt = {'format': 1, 'status': 'RUNNING', 'scope': 'HOST_OPENCC_BASE_SUPPORT_ONLY',
                   'ios_build': 'NOT_RUN', 'frameworks_generated': 0,
                   'lock_sha256': lock_sha, 'toolchain': self.toolchain,
                   'source_api': self.api,
                   'sources': {x['id']: x['sha256'] for x in verified}}
        try:
            needed = ('opencc', 'prelude', 'essay', 'emoji')
            by_id = sources_by_id(self.lock)
            for name in needed:
                extract_source(self.cache, by_id[name], self.sources / name)
            root = self.sources / 'opencc'
            require((root / 'deps/marisa-0.3.1/CMakeLists.txt').is_file(),
                    'Pinned OpenCC archive lacks bundled marisa; no fetch fallback')
            # A PASS receipt is not proof that PATH/Xcode still selects that version.
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode version/build differs from lock')
            require(self.command(['cmake', '--version']).splitlines()[0] ==
                    'cmake version ' + tc['cmake_version'], 'Selected CMake differs from lock')
            for sdk_name, key in (('iphoneos', 'iphoneos_sdk'),
                                  ('macosx', 'macosx_sdk')):
                require(self.command(['xcrun', '--sdk', sdk_name, '--show-sdk-version']) == tc[key],
                        'Selected SDK differs from lock: ' + sdk_name)
            sdk = self.command(['xcrun', '--sdk', 'macosx', '--show-sdk-path'])
            require(Path(sdk).is_absolute() and Path(sdk).is_dir(), 'Invalid macOS SDK path')
            cc = self.command(['xcrun', '--sdk', 'macosx', '--find', 'clang'])
            cxx = self.command(['xcrun', '--sdk', 'macosx', '--find', 'clang++'])
            for compiler in (cc, cxx):
                require(Path(compiler).is_absolute() and Path(compiler).is_file(),
                        'Invalid host compiler path')
            args = ['cmake', '-S', root, '-B', self.build, '-G', 'Unix Makefiles',
                    '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_SYSTEM_NAME=Darwin',
                    '-DCMAKE_OSX_SYSROOT=' + sdk,
                    '-DCMAKE_C_COMPILER=' + cc, '-DCMAKE_CXX_COMPILER=' + cxx,
                    '-DCMAKE_OSX_ARCHITECTURES=' + platform.machine(),
                    '-DCMAKE_INSTALL_PREFIX=' + str(self.install),
                    '-DCMAKE_INSTALL_LIBDIR=lib', '-DCMAKE_INSTALL_DATAROOTDIR=share',
                    '-DCMAKE_CXX_STANDARD=17',
                    '-DBUILD_SHARED_LIBS=OFF', '-DBUILD_TESTING=OFF',
                    '-DOPENCC_ENABLE_INSTALL=ON', '-DBUILD_DOCUMENTATION=OFF',
                    '-DENABLE_GTEST=OFF', '-DENABLE_BENCHMARK=OFF',
                    '-DBUILD_OPENCC_JIEBA_PLUGIN=OFF', '-DBUILD_PYTHON=OFF',
                    '-DUSE_SYSTEM_MARISA=OFF', '-DOPENCC_DICT_FORMAT=ocd2',
                    '-DPython3_EXECUTABLE=' + sys.executable,
                    '-DFETCHCONTENT_FULLY_DISCONNECTED=ON',
                    '-DFETCHCONTENT_UPDATES_DISCONNECTED=ON',
                    '-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF',
                    '-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF']
            self.command(args)
            # Build ALL: upstream's Dictionaries target generates all 22 ocd2s.
            # Its data rules call a bare `opencc_dict`, so build that tool first
            # and expose its directory on PATH for the dictionary generation.
            self.command(['cmake', '--build', self.build, '--target', 'opencc_dict',
                          '--config', 'Release', '--parallel', '1'])
            tool = next((p for p in self.build.rglob('opencc_dict') if p.is_file()), None)
            require(tool is not None, 'opencc_dict tool was not produced')
            original_path = self.env.get('PATH', '')
            self.env['PATH'] = str(tool.parent) + os.pathsep + original_path
            try:
                self.command(['cmake', '--build', self.build, '--config', 'Release', '--parallel', '1'])
            finally:
                self.env['PATH'] = original_path
            self.command(['cmake', '--install', self.build, '--config', 'Release'])
            data = self.install / 'share/opencc'
            require(data.is_dir() and not data.is_symlink(),
                    'OpenCC install did not produce a real share/opencc directory')
            for p in data.rglob('*'):
                require(not p.is_symlink(), 'Symlink in installed OpenCC data')
                require(p.is_file() and p.parent == data,
                        'Non-flat/special installed OpenCC data: ' + str(p))
                require(p.suffix in ('.ocd2', '.json') and p.stat().st_size > 0,
                        'Unexpected/empty installed OpenCC resource: ' + str(p))
            expected = set(self.lock['shared_support']['expected_opencc_ocd2'])
            actual = {p.name for p in data.glob('*.ocd2')}
            require(actual == expected, 'Installed OpenCC dictionary set differs from lock')
            # These are the config names installed by the pinned data/CMakeLists.txt.
            configs = {n + '.json' for n in (
                'hk2s', 'hk2sp', 'hk2t', 'jp2t', 's2hk', 's2hkp', 's2t', 's2tw',
                's2twp', 't2hk', 't2jp', 't2s', 't2tw', 'tw2s', 'tw2sp', 'tw2t')}
            require({p.name for p in data.glob('*.json')} == configs,
                    'Installed OpenCC config set differs from pinned CMake')
            for name in sorted(configs):
                config = json.loads((data / name).read_text(encoding='utf-8'))
                require(config == json.loads((root / 'data/config' / name).read_text(encoding='utf-8')),
                        'Installed OpenCC config differs from pinned source: ' + name)
            # Only generated configs and dictionaries are part of the BASE package.
            out_data = self.sources / 'opencc-data'
            out_data.mkdir()
            for p in sorted(data.iterdir()):
                if p.is_file() and p.suffix in ('.ocd2', '.json'):
                    require(p.stat().st_size > 0, 'Empty OpenCC installed resource')
                    shutil.copyfile(p, out_data / p.name)
            output = self.work / 'support'
            archive = create_support(self.lock, self.sources, output, lock_sha, project=project)
            receipt['validation'] = check_support(archive, self.lock, lock_sha)
            receipt['archive'] = {'path': str(archive), 'sha256': digest(archive),
                                  'bytes': archive.stat().st_size}
            receipt['status'] = 'HOST_SUPPORT_BUILT_AND_VERIFIED'
            return receipt
        except BaseException as exc:
            receipt['status'] = 'FAIL'
            receipt['error'] = str(exc)
            raise
        finally:
            receipt['commands'] = self.commands
            write_json(self.work / 'host-support-receipt.json', receipt)
