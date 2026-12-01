#!/usr/bin/env python3
"""Offline Boost.Build recipe adapted from the locked boost-iosx Darwin recipe.

Do not run upstream's downloading/Pods wrapper. Boost.System is header-only in
this release: its compatibility archive contains a real compiled translation
unit including its public header, not a fabricated archive or an old System ABI.
"""
import shutil
from pathlib import Path
from dependencies import (PROJECT, digest, extract_source, fetch_sources, require,
                          source_api_check, sources_by_id, write_json)
from ios_leaf import IOSLeafBuilder, EXPECTED_SLICES, require_gates

LIBRARIES = ('atomic', 'filesystem', 'regex', 'locale', 'system')


def jam_quote(value):
    value = str(value)
    require(not any(c in value for c in '\n\r\x00'), 'Unsafe Boost.Build path')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


class BoostIOSBuilder(IOSLeafBuilder):
    def run(self, lock_sha, project=PROJECT):
        require_gates(self.toolchain, self.api, self.lock)
        verified = fetch_sources(self.lock, self.cache, offline=True)
        self.api = source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        slices = self.lock['slices']
        require(len(slices) == 1 and {(s['id'], s['sdk'], s['arch']) for s in slices}
                == EXPECTED_SLICES, 'Exact device slice required')
        require(not self.work.exists(), 'Fresh non-existing workspace required')
        require(self.work != self.cache and self.cache not in self.work.parents
                and self.work not in self.cache.parents, 'Workspace/cache overlap')
        self.work.mkdir(parents=True)
        receipt = dict(format=1, status='RUNNING', scope='BOOST_IOS_ONLY',
            lock_sha256=lock_sha, complete_rime_build=False, frameworks_generated=0,
            libraries=[], sources={s['id']: s['sha256'] for s in verified},
            system_implementation='HEADER_ONLY_WITH_COMPILED_COMPATIBILITY_TU')
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode ' + tc['xcode_version'], 'Build version ' + tc['xcode_build']],
                    'Selected Xcode changed')
            source = self.work/'source'
            extract_source(self.cache, sources_by_id(self.lock)['boost'], source)
            require((source/'bootstrap.sh').is_file(), 'Boost bootstrap missing')
            self.command(['sh', source/'bootstrap.sh', '--with-toolset=clang',
                '--with-libraries=atomic,filesystem,regex,locale'], cwd=source)
            require((source/'b2').is_file(), 'Host Boost.Build engine missing')
            headers = self.work/'headers'
            headers.mkdir()
            shutil.copytree(source/'boost', headers/'boost', symlinks=False)
            require((headers/'boost/system/error_code.hpp').is_file(), 'Boost headers missing')
            # Modern Boost.System has no compiled library. Keep the consumer's
            # fixed XCFramework name using a genuine Apple-compiled header TU.
            compat = self.work/'boost_system_compat.cpp'
            compat.write_text('#include <boost/system/error_code.hpp>\n'
                'static_assert(sizeof(boost::system::error_code) > 0, "Boost.System");\n')
            for s in slices:
                sdk, arch = s['sdk'], s['arch']
                root = self.command(['xcrun', '--sdk', sdk, '--show-sdk-path'])
                require(Path(root).is_absolute() and Path(root).is_dir(), 'SDK root missing')
                require(self.command(['xcrun', '--sdk', sdk, '--show-sdk-version']) ==
                        tc[sdk + '_sdk'], 'SDK changed')
                cxx = self.command(['xcrun', '--sdk', sdk, '--find', 'clang++'])
                require(Path(cxx).is_absolute() and Path(cxx).is_file(), 'Compiler missing')
                target = arch + '-apple-ios' + tc['deployment_target']
                if sdk == 'iphonesimulator': target += '-simulator'
                config = self.work/(s['id'] + '.jam')
                config.write_text('using darwin : minis : ' + jam_quote(cxx) + ' :\n'
                    ' <compileflags>' + jam_quote('-target ' + target) + '\n'
                    ' <compileflags>' + jam_quote('-isysroot ' + jam_quote(root)) + '\n'
                    # Link-time target/sysroot are required: Boost.Locale probes
                    # iconv with a link test, and without these it reports "no
                    # iconv" even though the pinned SDK ships iconv.h/libiconv.
                    ' <linkflags>' + jam_quote('-target ' + target) + '\n'
                    ' <linkflags>' + jam_quote('-isysroot ' + jam_quote(root)) + '\n'
                    ' ;\n')
                stage = self.work/'install'/s['id']
                stage.mkdir(parents=True)
                self.command([source/'b2', '--ignore-site-config', '--user-config=' + str(config),
                    '--build-dir=' + str(self.work/'build'/s['id']),
                    '--stagedir=' + str(stage), 'toolset=darwin-minis', '-j1',
                    'variant=release', 'link=static', 'runtime-link=shared',
                    'threading=multi', 'address-model=64',
                    'architecture=' + ('arm' if arch == 'arm64' else 'x86'),
                    'abi=' + ('aapcs' if arch == 'arm64' else 'sysv'),
                    'target-os=iphone', 'cxxstd=17', '--layout=system',
                    'boost.locale.icu=off', 'boost.locale.iconv=on',
                    'boost.locale.posix=on', 'boost.locale.std=on',
                    '--with-atomic', '--with-filesystem', '--with-regex',
                    '--with-locale', 'stage'], cwd=source)
                libdir = stage/'lib'
                require(libdir.is_dir(), 'Boost stage libraries missing')
                obj = stage/'boost_system_compat.o'
                self.command([cxx, '-target', target, '-isysroot', root, '-std=c++17',
                    '-O2', '-fvisibility=hidden', '-I', headers, '-c', compat, '-o', obj])
                self.command(['xcrun', '--sdk', sdk, 'libtool', '-static', '-o',
                              libdir/'libboost_system.a', obj])
                for name in LIBRARIES:
                    lib = libdir/('libboost_' + name + '.a')
                    require(lib.is_file() and not lib.is_symlink() and lib.stat().st_size > 8,
                            'Boost static archive missing: ' + name)
                    with lib.open('rb') as f:
                        require(f.read(8) == b'!<arch>\n', 'Invalid Boost archive: ' + name)
                    require(self.command(['xcrun', 'lipo', '-archs', lib]).split() == [arch],
                            'Boost slice architecture mismatch: ' + name)
                    receipt['libraries'].append(dict(id='boost_' + name, slice=s['id'],
                        path=str(lib.relative_to(self.work)), headers=str(headers.relative_to(self.work)),
                        sha256=digest(lib), bytes=lib.stat().st_size, arch=arch))
                write_json(self.work/'RESULT.json', receipt)
            receipt.update(status='BOOST_IOS_SLICES_BUILT', final_macho_platform_validation='NOT_RUN')
            return receipt
        except BaseException as exc:
            receipt.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(self.work/'RESULT.json', receipt)
