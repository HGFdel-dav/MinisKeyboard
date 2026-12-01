#!/usr/bin/env python3
"""Pinned Marisa iOS slices, reusing the dependency runner and ABI gates.

Uses upstream CMake install/export rules. No command-line tools or host-native
instruction selection are built. Input archives are read only from the cache.
"""
from pathlib import Path

from dependencies import (PROJECT, digest, extract_source, fetch_sources, require,
                          source_api_check, sources_by_id, write_json)
from ios_leaf import IOSLeafBuilder, EXPECTED_SLICES, cmake_arguments, require_gates

OPTIONS = ('BUILD_TESTING=OFF', 'ENABLE_TOOLS=OFF', 'ENABLE_NATIVE_CODE=OFF',
           'ENABLE_ASAN=OFF', 'ENABLE_UBSAN=OFF', 'ENABLE_GPERFTOOLS_PROFILER=OFF',
           'ENABLE_COVERAGE=OFF', 'ENABLE_STATIC_STDLIB=OFF')


class MarisaIOSBuilder(IOSLeafBuilder):
    def run(self, lock_sha, project=PROJECT):
        require_gates(self.toolchain, self.api, self.lock)
        verified = fetch_sources(self.lock, self.cache, offline=True)
        self.api = source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        slices = self.lock['slices']
        require(len(slices) == 3 and {
            (s['id'], s['sdk'], s['arch']) for s in slices} == EXPECTED_SLICES,
            'All three exact slices required')
        require(not self.work.exists(), 'Fresh non-existing workspace required')
        require(self.work != self.cache and self.cache not in self.work.parents
                and self.work not in self.cache.parents, 'Workspace/cache overlap')
        self.work.mkdir(parents=True)
        receipt = {'format': 1, 'status': 'RUNNING', 'scope': 'MARISA_IOS_ONLY',
                   'lock_sha256': lock_sha, 'complete_rime_build': False,
                   'frameworks_generated': 0, 'libraries': [],
                   'sources': {s['id']: s['sha256'] for s in verified}}
        path = self.work / 'RESULT.json'
        write_json(path, receipt)
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode changed after preflight')
            require(self.command(['cmake', '--version']).splitlines()[0] ==
                    'cmake version ' + tc['cmake_version'], 'Selected CMake changed')
            source = self.work / 'source'
            extract_source(self.cache, sources_by_id(self.lock)['marisa'], source)
            for s in slices:
                sdk = s['sdk']
                root = self.command(['xcrun', '--sdk', sdk, '--show-sdk-path'])
                require(Path(root).is_absolute() and Path(root).is_dir(), 'SDK root missing')
                require(self.command(['xcrun', '--sdk', sdk, '--show-sdk-version']) ==
                        tc[sdk + '_sdk'], 'SDK changed after preflight')
                cc = self.command(['xcrun', '--sdk', sdk, '--find', 'clang'])
                cxx = self.command(['xcrun', '--sdk', sdk, '--find', 'clang++'])
                require(all(Path(p).is_absolute() and Path(p).is_file() for p in (cc, cxx)),
                        'Compiler path missing')
                build = self.work / 'build' / s['id']
                prefix = self.work / 'install' / s['id']
                self.command(cmake_arguments(source, build, prefix, root, cc, cxx,
                    s, tc['deployment_target'], OPTIONS))
                self.command(['cmake', '--build', build, '--parallel', '1'])
                self.command(['cmake', '--install', build])
                lib = prefix / 'lib/libmarisa.a'
                require(lib.is_file() and not lib.is_symlink() and lib.stat().st_size > 8,
                        'Marisa static archive missing')
                with lib.open('rb') as stream:
                    require(stream.read(8) == b'!<arch>\n', 'Invalid Marisa static archive')
                require(self.command(['xcrun', 'lipo', '-archs', lib]).split() == [s['arch']],
                        'Marisa slice architecture mismatch')
                include = prefix / 'include'
                for header in ('marisa.h', 'marisa/base.h', 'marisa/trie.h'):
                    p = include / header
                    require(p.is_file() and not p.is_symlink() and p.stat().st_size > 0,
                            'Missing Marisa public header: ' + header)
                receipt['libraries'].append({'id': 'marisa', 'slice': s['id'],
                    'path': str(lib.relative_to(self.work)),
                    'headers': str(include.relative_to(self.work)),
                    'sha256': digest(lib), 'bytes': lib.stat().st_size, 'arch': s['arch']})
                write_json(path, receipt)
            receipt.update(status='MARISA_IOS_SLICES_BUILT',
                           final_macho_platform_validation='NOT_RUN')
            return receipt
        except BaseException as exc:
            receipt.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(path, receipt)
