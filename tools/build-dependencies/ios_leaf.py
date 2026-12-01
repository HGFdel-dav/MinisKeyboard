#!/usr/bin/env python3
"""Offline iOS static leaf-library subpipeline, not the full Rime artifact build.

Recipes are based on each pinned upstream CMakeLists.txt. They intentionally
exclude Boost, Marisa, OpenCC and both engines; no complete-artifact receipt is
produced. SDK paths and compilers are obtained from the selected Xcode.
"""
import os
from pathlib import Path
import platform
import subprocess

from dependencies import (PROJECT, extract_source, fetch_sources, require,
                          source_api_check, sources_by_id, write_json, digest)

# These are actual options present in the pinned upstream CMake sources.
RECIPES = {
    'glog': ('libglog.a', ['BUILD_TESTING=OFF', 'WITH_GFLAGS=OFF',
                          'WITH_GTEST=OFF', 'WITH_UNWIND=OFF']),
    'leveldb': ('libleveldb.a', ['LEVELDB_BUILD_TESTS=OFF',
                               'LEVELDB_BUILD_BENCHMARKS=OFF', 'LEVELDB_INSTALL=ON',
                               # Cross-compilation try_compile cannot link, so
                               # check_library_exists() reports false positives
                               # (crc32c lacks headers and the build dies). Pin
                               # the bundled implementations explicitly.
                               'HAVE_CRC32C=OFF', 'HAVE_SNAPPY=OFF',
                               'HAVE_ZSTD=OFF', 'HAVE_TCMALLOC=OFF']),
    'yaml-cpp': ('libyaml-cpp.a', ['YAML_CPP_BUILD_TESTS=OFF',
        'YAML_CPP_BUILD_TOOLS=OFF', 'YAML_BUILD_SHARED_LIBS=OFF',
        'YAML_CPP_INSTALL=ON', 'YAML_CPP_FORMAT_SOURCE=OFF']),
    'spdlog': ('libspdlog.a', ['SPDLOG_BUILD_SHARED=OFF',
        'SPDLOG_BUILD_EXAMPLE=OFF', 'SPDLOG_BUILD_TESTS=OFF',
        'SPDLOG_BUILD_BENCH=OFF', 'SPDLOG_INSTALL=ON']),
}
EXPECTED_SLICES = {
    ('ios-arm64', 'iphoneos', 'arm64'),
}


def require_gates(toolchain, api, lock=None):
    require(platform.system() == 'Darwin', 'Darwin required for iOS leaf compilation')
    require(toolchain.get('status') == 'PASS', 'Exact Xcode/SDK preflight required')
    require(api.get('status') == 'PASS'
            and set(api.get('engines', {})) == {'librime', 'librime-sbxlm'}
            and all(x.get('status') == 'PASS' for x in api['engines'].values()),
            'Both engine ABI contracts must pass')
    if lock is not None:
        for key in ('xcode_version', 'xcode_build', 'cmake_version',
                    'iphoneos_sdk', 'macosx_sdk'):
            require(toolchain.get(key) == lock['toolchain'][key],
                    'Toolchain receipt differs from lock: ' + key)


def cmake_arguments(source, build, prefix, sdkroot, cc, cxx, slice_, deployment, recipe):
    require((slice_['id'], slice_['sdk'], slice_['arch']) in EXPECTED_SLICES,
            'Unsupported iOS slice')
    options = ['cmake', '-S', str(source), '-B', str(build), '-G', 'Unix Makefiles',
        '-DCMAKE_SYSTEM_NAME=iOS', '-DCMAKE_BUILD_TYPE=Release',
        '-DCMAKE_OSX_SYSROOT=' + str(sdkroot),
        '-DCMAKE_OSX_ARCHITECTURES=' + slice_['arch'],
        '-DCMAKE_OSX_DEPLOYMENT_TARGET=' + deployment,
        '-DCMAKE_C_COMPILER=' + str(cc), '-DCMAKE_CXX_COMPILER=' + str(cxx),
        '-DCMAKE_INSTALL_PREFIX=' + str(prefix), '-DCMAKE_INSTALL_LIBDIR=lib',
        '-DCMAKE_CXX_STANDARD=17', '-DCMAKE_POSITION_INDEPENDENT_CODE=ON',
        '-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY', '-DBUILD_SHARED_LIBS=OFF',
        '-DFETCHCONTENT_FULLY_DISCONNECTED=ON', '-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF',
        '-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF',
        '-DCMAKE_FIND_ROOT_PATH_MODE_LIBRARY=ONLY',
        '-DCMAKE_FIND_ROOT_PATH_MODE_INCLUDE=ONLY',
        '-DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=ONLY',
        '-DCMAKE_FIND_ROOT_PATH_MODE_PROGRAM=NEVER']
    return options + ['-D' + x for x in recipe]


class IOSLeafBuilder:
    def __init__(self, lock, cache, work, toolchain, api, runner=None):
        self.lock, self.cache, self.work = lock, Path(cache).resolve(), Path(work).resolve()
        self.toolchain, self.api = toolchain, api
        self.runner = runner or subprocess.run
        self.commands = []
        # Never propagate credential variables or compiler/cache injection flags.
        self.env = {k: v for k, v in os.environ.items()
                    if k in ('PATH', 'HOME', 'TMPDIR', 'DEVELOPER_DIR')}
        self.env.update(LC_ALL='C', LANG='C', TZ='UTC', GIT_TERMINAL_PROMPT='0',
                        CMAKE_BUILD_PARALLEL_LEVEL='1',
                        SOURCE_DATE_EPOCH=str(lock['source_date_epoch']))

    def command(self, argv, cwd=None):
        require_gates(self.toolchain, self.api, self.lock)
        argv = [str(x) for x in argv]
        entry = {'argv': argv, 'status': 'RUNNING'}
        self.commands.append(entry)
        write_json(self.work / 'commands.json', self.commands)
        n = len(self.commands)
        try:
            p = self.runner(argv, cwd=str(cwd or self.work), env=self.env,
                            text=True, capture_output=True)
            (self.work / ('command-%03d.stdout.log' % n)).write_text(p.stdout or '')
            (self.work / ('command-%03d.stderr.log' % n)).write_text(p.stderr or '')
            entry['returncode'] = p.returncode
            require(p.returncode == 0, 'Leaf build command failed; see command-%03d logs' % n)
            entry['status'] = 'PASS'
            return (p.stdout or '').strip()
        except BaseException:
            entry['status'] = 'FAIL'
            raise
        finally:
            write_json(self.work / 'commands.json', self.commands)

    def run(self, lock_sha, project=PROJECT):
        require_gates(self.toolchain, self.api, self.lock)
        verified = fetch_sources(self.lock, self.cache, offline=True)
        self.api = source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        slices = self.lock['slices']
        require(len(slices) == 1 and {
            (x['id'], x['sdk'], x['arch']) for x in slices} == EXPECTED_SLICES,
            'Exact device slice required')
        require(not self.work.exists(), 'Fresh non-existing workspace required')
        require(self.work != self.cache and self.cache not in self.work.parents
                and self.work not in self.cache.parents, 'Workspace/cache overlap')
        self.work.mkdir(parents=True)
        receipt = {'format': 1, 'status': 'RUNNING', 'scope': 'FOUR_IOS_LEAVES_ONLY',
                   'complete_rime_build': False, 'frameworks_generated': 0,
                   'lock_sha256': lock_sha, 'toolchain': self.toolchain,
                   'source_api': self.api, 'libraries': [],
                   'sources': {x['id']: x['sha256'] for x in verified}}
        path = self.work / 'RESULT.json'
        write_json(path, receipt)
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode changed after preflight')
            require(self.command(['cmake', '--version']).splitlines()[0] ==
                    'cmake version ' + tc['cmake_version'],
                    'Selected CMake changed after preflight')
            sources = sources_by_id(self.lock)
            trees = {}
            for sid in RECIPES:
                tree = self.work / 'sources' / sid
                extract_source(self.cache, sources[sid], tree)
                trees[sid] = tree
            for slice_ in slices:
                sdk = slice_['sdk']
                root = self.command(['xcrun', '--sdk', sdk, '--show-sdk-path'])
                version = self.command(['xcrun', '--sdk', sdk, '--show-sdk-version'])
                require(version == self.lock['toolchain'][sdk + '_sdk'], 'SDK changed after preflight')
                require(Path(root).is_dir(), 'SDK root missing')
                cc = self.command(['xcrun', '--sdk', sdk, '--find', 'clang'])
                cxx = self.command(['xcrun', '--sdk', sdk, '--find', 'clang++'])
                require(Path(cc).is_file() and Path(cxx).is_file(), 'Compiler path missing')
                for sid, (library, options) in RECIPES.items():
                    build = self.work / 'build' / slice_['id'] / sid
                    prefix = self.work / 'install' / slice_['id'] / sid
                    self.command(cmake_arguments(trees[sid], build, prefix, root, cc, cxx,
                        slice_, self.lock['toolchain']['deployment_target'], options))
                    self.command(['cmake', '--build', build, '--parallel', '1'])
                    self.command(['cmake', '--install', build])
                    lib = prefix / 'lib' / library
                    require(lib.is_file() and lib.stat().st_size > 8, 'Static archive missing: ' + sid)
                    with lib.open('rb') as f:
                        require(f.read(8) == b'!<arch>\n', 'Not a static archive: ' + sid)
                    archs = self.command(['xcrun', 'lipo', '-archs', lib]).split()
                    require(archs == [slice_['arch']], 'Wrong architecture: ' + sid)
                    require((prefix / 'include').is_dir(), 'Installed headers missing: ' + sid)
                    receipt['libraries'].append({'id': sid, 'slice': slice_['id'],
                        'path': str(lib.relative_to(self.work)),
                        'headers': str((prefix / 'include').relative_to(self.work)), 'sha256': digest(lib),
                        'bytes': lib.stat().st_size, 'arch': archs[0]})
                    write_json(path, receipt)
            require(len(receipt['libraries']) == len(slices) * len(RECIPES), 'Partial static-library build')
            # Platform/minimum OS/member inspection belongs to final artifact verification.
            receipt.update(status='PARTIAL_IOS_LEAF_BUILD_PASS',
                           final_macho_platform_validation='NOT_RUN',
                           xcframeworks='NOT_CREATED', engines='NOT_BUILT')
            return receipt
        except BaseException as exc:
            receipt.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(path, receipt)
