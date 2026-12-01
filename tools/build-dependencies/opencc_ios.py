#!/usr/bin/env python3
"""Build only OpenCC's static target, never its cross-compiled data tools.

run(lock_sha, marisa_inputs, project=PROJECT): marisa_inputs maps each locked
slice id to {'library': Path, 'headers': Path}. Headers are installed roots.
The external Marisa target is explicitly imported; no host library fallback.
"""
from pathlib import Path
import re
import shutil

from dependencies import (PROJECT, digest, extract_source, fetch_sources, require,
                          source_api_check, sources_by_id, write_json)
from ios_leaf import IOSLeafBuilder, EXPECTED_SLICES, cmake_arguments, require_gates
from framework_assembly import safe_path

OPTIONS = ('OPENCC_ENABLE_INSTALL=OFF', 'BUILD_DOCUMENTATION=OFF',
           'BUILD_SHARED_LIBS=OFF', 'ENABLE_GTEST=OFF', 'ENABLE_BENCHMARK=OFF',
           'BUILD_PYTHON=OFF', 'BUILD_OPENCC_JIEBA_PLUGIN=OFF',
           'USE_SYSTEM_MARISA=ON', 'BUILD_TESTING=OFF')


def cmake_literal(value):
    value = str(value)
    require(not any(ord(c) < 32 for c in value), 'Control character in CMake path')
    eq = '='
    while ']' + eq + ']' in value:
        eq += '='
    return '[' + eq + '[' + value + ']' + eq + ']'


def public_headers(source):
    text = (source/'src/CMakeLists.txt').read_text()
    blocks = re.findall(r'set\(\s*LIBOPENCC_HEADERS\s+([^)]*)\)', text)
    require(len(blocks) == 1, 'Review changed upstream public header list')
    names = blocks[0].split()
    require(len(names) == len(set(names)) and {'opencc.h', 'SimpleConverter.hpp',
            'Export.hpp'} <= set(names), 'Incomplete public header declaration')
    for name in names:
        require(re.fullmatch(r'[A-Za-z0-9_]+\.(?:h|hpp)', name) is not None,
                'Nonliteral OpenCC public header')
        p = source/'src'/name
        require(p.is_file() and not p.is_symlink() and p.stat().st_size,
                'Missing public header: ' + name)
    return names


class OpenCCIOSBuilder(IOSLeafBuilder):
    def run(self, lock_sha, marisa_root, marisa_receipt, project=PROJECT):
        require(marisa_receipt.get('status') == 'MARISA_IOS_SLICES_BUILT'
                and marisa_receipt.get('lock_sha256') == lock_sha,
                'Marisa successful receipt for current lock required')
        root = safe_path(marisa_root)
        marisa_inputs = {}
        for item in marisa_receipt.get('libraries', []):
            require(item.get('id') == 'marisa' and item['slice'] not in marisa_inputs,
                    'Duplicate or unexpected Marisa library')
            lib, hdr = safe_path(root/item['path']), safe_path(root/item['headers'])
            require(root in lib.parents and root in hdr.parents,
                    'Marisa receipt escapes input root')
            require(lib.is_file() and digest(lib) == item['sha256'],
                    'Marisa archive changed since build')
            marisa_inputs[item['slice']] = {'library': lib, 'headers': hdr}
        require_gates(self.toolchain, self.api, self.lock)
        verified = fetch_sources(self.lock, self.cache, offline=True)
        self.api = source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        slices = self.lock['slices']
        require(len(slices) == 3 and {(s['id'], s['sdk'], s['arch']) for s in slices}
                == EXPECTED_SLICES, 'All exact three slices required')
        require(set(marisa_inputs) == {s['id'] for s in slices},
                'All three Marisa slice inputs required')
        inputs = {}
        for s in slices:
            item = marisa_inputs[s['id']]
            require(set(item) == {'library', 'headers'}, 'Marisa library/headers mapping required')
            lib, headers = safe_path(item['library']), safe_path(item['headers'])
            require(lib.is_file() and headers.is_dir(), 'Missing Marisa input')
            with lib.open('rb') as stream:
                require(stream.read(8) == b'!<arch>\n', 'Invalid Marisa archive')
            files = {}
            for p in headers.rglob('*'):
                safe_path(p)
                require(p.is_dir() or p.is_file(), 'Special Marisa header input')
                if p.is_file(): files[p.relative_to(headers).as_posix()] = digest(p)
            require({'marisa.h', 'marisa/base.h', 'marisa/trie.h'} <= set(files),
                    'Incomplete Marisa headers')
            inputs[s['id']] = (lib, headers, digest(lib), files)
        safe_path(self.work)
        require(not self.work.exists(), 'Fresh non-existing workspace required')
        for p in [self.cache] + [p for v in inputs.values() for p in v[:2]]:
            require(p != self.work and p not in self.work.parents and self.work not in p.parents,
                    'Workspace overlaps dependency input')
        self.work.mkdir(parents=True)
        receipt = {'format': 1, 'status': 'RUNNING', 'scope': 'OPENCC_IOS_ONLY',
                   'lock_sha256': lock_sha, 'complete_rime_build': False,
                   'frameworks_generated': 0, 'libraries': [],
                   'sources': {s['id']: s['sha256'] for s in verified}}
        path = self.work/'RESULT.json'
        write_json(path, receipt)
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode changed')
            require(self.command(['cmake', '--version']).splitlines()[0] ==
                    'cmake version ' + tc['cmake_version'], 'Selected CMake changed')
            source = self.work/'source'
            extract_source(self.cache, sources_by_id(self.lock)['opencc'], source)
            names = public_headers(source)
            for s in slices:
                lib, headers, sha, files = inputs[s['id']]
                require(digest(lib) == sha and all(digest(headers/n) == h
                        for n, h in files.items()), 'Marisa inputs changed')
                require(self.command(['xcrun', 'lipo', '-archs', lib]).split() == [s['arch']],
                        'Marisa input architecture mismatch')
                sdk = s['sdk']
                root = self.command(['xcrun', '--sdk', sdk, '--show-sdk-path'])
                require(Path(root).is_absolute() and Path(root).is_dir(), 'SDK root missing')
                require(self.command(['xcrun', '--sdk', sdk, '--show-sdk-version']) ==
                        tc[sdk + '_sdk'], 'SDK changed')
                cc = self.command(['xcrun', '--sdk', sdk, '--find', 'clang'])
                cxx = self.command(['xcrun', '--sdk', sdk, '--find', 'clang++'])
                require(all(Path(p).is_absolute() and Path(p).is_file() for p in (cc, cxx)),
                        'Compiler path missing')
                wrapper = self.work/'wrappers'/s['id']
                wrapper.mkdir(parents=True)
                # Upstream finds LIBMARISA but links the bare target name marisa.
                # Importing it here binds both its archive and transitive includes.
                (wrapper/'CMakeLists.txt').write_text(
                    'cmake_minimum_required(VERSION 3.22)\n'
                    'project(MinisOpenCC LANGUAGES C CXX)\n'
                    'add_library(marisa STATIC IMPORTED GLOBAL)\n'
                    'set_target_properties(marisa PROPERTIES IMPORTED_LOCATION ' +
                    cmake_literal(lib) + ' INTERFACE_INCLUDE_DIRECTORIES ' +
                    cmake_literal(headers) + ')\n'
                    'add_subdirectory(' + cmake_literal(source) + ' opencc)\n')
                build = self.work/'build'/s['id']
                prefix = self.work/'install'/s['id']
                opts = OPTIONS + ('LIBMARISA=' + str(lib),)
                self.command(cmake_arguments(wrapper, build, prefix, root, cc, cxx,
                                            s, tc['deployment_target'], opts))
                self.command(['cmake', '--build', build, '--target', 'libopencc', '--parallel', '1'])
                built = build/'opencc/src/libopencc.a'
                require(built.is_file() and not built.is_symlink(), 'OpenCC static archive missing')
                with built.open('rb') as stream:
                    require(stream.read(8) == b'!<arch>\n', 'Invalid OpenCC archive')
                require(self.command(['xcrun', 'lipo', '-archs', built]).split() == [s['arch']],
                        'OpenCC output architecture mismatch')
                include = prefix/'include/opencc'
                include.mkdir(parents=True)
                for name in names:
                    shutil.copyfile(source/'src'/name, include/name)
                shutil.copyfile(source/'src/plugin/OpenCCPlugin.h', include/'OpenCCPlugin.h')
                (include/'plugin').mkdir()
                shutil.copyfile(include/'OpenCCPlugin.h', include/'plugin/OpenCCPlugin.h')
                exported = build/'opencc/src/Opencc_Export.h'
                require(exported.is_file() and not exported.is_symlink() and exported.stat().st_size,
                        'Generated export header missing')
                shutil.copyfile(exported, include/'Opencc_Export.h')
                (prefix/'lib').mkdir()
                output = prefix/'lib/libopencc.a'
                shutil.copyfile(built, output)
                receipt['libraries'].append({'id': 'opencc', 'slice': s['id'],
                    'path': str(output.relative_to(self.work)),
                    'headers': str(include.parent.relative_to(self.work)),
                    'sha256': digest(output), 'bytes': output.stat().st_size,
                    'arch': s['arch'], 'marisa_sha256': sha})
                write_json(path, receipt)
            receipt.update(status='OPENCC_IOS_SLICES_BUILT',
                           final_macho_platform_validation='NOT_RUN')
            return receipt
        except BaseException as exc:
            receipt.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(path, receipt)
