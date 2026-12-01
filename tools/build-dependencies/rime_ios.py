"""Offline dual-engine iOS recipe. Both strict source API gates remain mandatory.

The lock must describe API-compatible sources; this recipe does not substitute
ordinary librime for the custom engine and never consumes an unsealed overlay.
"""
import shutil
from pathlib import Path
from dependencies import (PROJECT, digest, extract_source, fetch_sources, require,
                          source_api_check, sources_by_id, write_json)
from source_adaptation import engine_source, apply_overlay
from ios_leaf import IOSLeafBuilder, EXPECTED_SLICES, require_gates, cmake_arguments
SLICES = {sid: (sdk, arch) for sid, sdk, arch in sorted(EXPECTED_SLICES)}

NEEDED = ('boost_atomic', 'boost_filesystem', 'boost_regex', 'boost_system',
          'boost_locale', 'libleveldb', 'libmarisa', 'libopencc', 'libyaml-cpp', 'spdlog')

def archive_magic(path):
    with Path(path).open('rb') as stream:
        return stream.read(8) == b'!<arch>\n'


def quote(path):
    text = str(path)
    require(not any(c in text for c in (';', '\n', '\r', '"', '$', '\\')),
            'Unsafe CMake path')
    return '"' + text + '"'

class RimeIOSBuilder(IOSLeafBuilder):
    def wrapper(self, root, inputs):
        """Inject only explicitly built dependencies, never a host search fallback."""
        config = root/'boost'; config.mkdir(parents=True)
        boost_headers = inputs['boost_atomic']['headers']
        boost = ['set(Boost_FOUND TRUE)', 'set(Boost_VERSION 109100)',
                 'set(Boost_VERSION_STRING 1.91.0)',
                 'set(Boost_INCLUDE_DIRS ' + quote(boost_headers) + ')']
        names = []
        for name in ('atomic', 'filesystem', 'regex', 'system', 'locale'):
            target = 'Boost::'+name; names.append(target)
            item = inputs['boost_'+name]
            boost += ['add_library('+target+' STATIC IMPORTED)',
                'set_target_properties('+target+' PROPERTIES IMPORTED_LOCATION '+
                quote(item['library'])+' INTERFACE_INCLUDE_DIRECTORIES '+quote(item['headers'])+')']
        boost += ['add_library(Boost::headers INTERFACE IMPORTED)',
                  'set_target_properties(Boost::headers PROPERTIES INTERFACE_INCLUDE_DIRECTORIES '+quote(boost_headers)+')',
                  'set(Boost_LIBRARIES '+ ' '.join(names)+')']
        (config/'BoostConfig.cmake').write_text('\n'.join(boost)+'\n')
        (config/'BoostConfigVersion.cmake').write_text(
            'set(PACKAGE_VERSION 1.91.0)\n'
            'if(PACKAGE_FIND_VERSION VERSION_GREATER PACKAGE_VERSION)\n'
            'set(PACKAGE_VERSION_COMPATIBLE FALSE)\nelse()\n'
            'set(PACKAGE_VERSION_COMPATIBLE TRUE)\nendif()\n')
        lines = ['cmake_minimum_required(VERSION 3.25)', 'project(MinisRime LANGUAGES C CXX)',
                 'set(Boost_DIR '+quote(config)+' CACHE PATH "" FORCE)',
                 'add_library(spdlog::spdlog STATIC IMPORTED)',
                 'set_target_properties(spdlog::spdlog PROPERTIES IMPORTED_LOCATION '+
                 quote(inputs['spdlog']['library'])+' INTERFACE_INCLUDE_DIRECTORIES '+
                 quote(inputs['spdlog']['headers'])+' INTERFACE_COMPILE_DEFINITIONS SPDLOG_COMPILED_LIB)']
        for prefix, name in (('YamlCpp','libyaml-cpp'), ('LevelDb','libleveldb'),
                             ('Marisa','libmarisa'), ('Opencc','libopencc')):
            item=inputs[name]
            lines += ['set('+prefix+'_INCLUDE_PATH '+quote(item['headers'])+' CACHE PATH "" FORCE)',
                      'set('+prefix+'_LIBRARY '+quote(item['library'])+' CACHE FILEPATH "" FORCE)']
        lines += ['set(YamlCpp_NEW_API '+quote(inputs['libyaml-cpp']['headers'])+' CACHE PATH "" FORCE)',
                  'add_subdirectory(rime)',
                  'target_compile_definitions(rime-static PRIVATE BOOST_ALL_NO_LIB)']
        (root/'CMakeLists.txt').write_text('\n'.join(lines)+'\n')

    def run(self, lock_sha, dependencies, project=PROJECT):
        require_gates(self.toolchain, self.api, self.lock)
        verified=fetch_sources(self.lock, self.cache, offline=True)
        self.api=source_api_check(self.lock, self.cache, project=project)
        require_gates(self.toolchain, self.api, self.lock)
        require(set(dependencies)==set(SLICES), 'Exact dependency slices required')
        # Validate all 30 inputs before making a directory or invoking a compiler.
        pinned={}
        for sid, values in dependencies.items():
            require(set(NEEDED)<=set(values), 'Missing engine dependencies: '+sid)
            for name in NEEDED:
                item=values[name]; lib=Path(item['library']); headers=Path(item['headers'])
                require(lib.is_file() and not lib.is_symlink() and
                        headers.is_dir() and not headers.is_symlink(), 'Invalid engine dependency: '+name)
                require(not any(p.is_symlink() for p in headers.rglob('*')), 'Symlinked dependency header')
                require(any(p.is_file() for p in headers.rglob('*')), 'Empty dependency headers')
                require(archive_magic(lib), 'Engine input is not an archive')
                pinned[(sid,name)]=digest(lib)
        require(not self.work.exists(), 'Refusing existing work directory')
        self.work.mkdir(parents=True)
        receipt={'format':1,'status':'BUILDING','scope':'RIME_ENGINES_ONLY',
            'lock_sha256':lock_sha,'complete_rime_build':False,'frameworks_generated':0,
            'libraries':[], 'sources':verified, 'link_smoke':'NOT_RUN'}
        write_json(self.work/'RESULT.json',receipt)
        try:
            tc = self.lock['toolchain']
            require(self.command(['xcodebuild', '-version']).splitlines() ==
                    ['Xcode '+tc['xcode_version'], 'Build version '+tc['xcode_build']], 'Xcode changed')
            require(self.command(['cmake', '--version']).splitlines()[0] ==
                    'cmake version '+tc['cmake_version'], 'CMake changed')
            sources=sources_by_id(self.lock)
            for engine in ('librime','librime-sbxlm'):
                record=self.lock['engines'][engine]
                require(record['source']==('rime' if engine=='librime' else 'rime-sbxlm'),
                        'Engine source substitution prohibited')
                effective_source, overlay = engine_source(self.lock, engine, self.cache, project)
                for sid,(sdk,arch) in SLICES.items():
                    values=dependencies[sid]
                    for name in NEEDED:
                        require(digest(Path(values[name]['library']))==pinned[(sid,name)],
                                'Dependency changed while building: '+name)
                    root=self.work/'source'/engine/sid; root.mkdir(parents=True)
                    src=root/'rime'; extract_source(self.cache,effective_source,src)
                    apply_overlay(overlay, src)
                    plugin=src/'plugins'/'lua'
                    extract_source(self.cache,sources['lua-plugin'],plugin)
                    lua=root/'lua-source'; extract_source(self.cache,sources['lua'],lua)
                    lua_dest=plugin/'thirdparty'/'lua5.4'; lua_dest.mkdir(parents=True,exist_ok=True)
                    lua_src=lua/'src'
                    require((lua_src/'lua.h').is_file(), 'Locked Lua layout changed')
                    for p in lua_src.iterdir():
                        if p.is_file() and p.suffix in ('.c','.h') and p.name not in ('lua.c','luac.c'):
                            text=p.read_text(encoding='utf-8')
                            if p.name=='loslib.c':
                                # iOS marks system() unavailable; Lua 5.4.4 calls it
                                # unconditionally in os.execute. Disable that call
                                # explicitly instead of letting the build fail.
                                marker='stat = system(cmd);'
                                require(text.count(marker)==1,
                                        'Locked Lua loslib.c changed; iOS adaptation cannot be applied')
                                text=text.replace(marker,
                                    'stat = -1; /* system() is unavailable on iOS: os.execute disabled */')
                            (lua_dest/p.name).write_text(text,encoding='utf-8')
                    self.wrapper(root,values)
                    build=self.work/'build'/engine/sid
                    sdk_root=self.command(['xcrun','--sdk',sdk,'--show-sdk-path'])
                    require(Path(sdk_root).is_dir(), 'SDK root missing')
                    require(self.command(['xcrun','--sdk',sdk,'--show-sdk-version'])==tc[sdk+'_sdk'], 'SDK changed')
                    cc=self.command(['xcrun','--sdk',sdk,'--find','clang'])
                    cxx=self.command(['xcrun','--sdk',sdk,'--find','clang++'])
                    require(all(Path(p).is_file() for p in (cc,cxx)), 'Compiler missing')
                    args=cmake_arguments(root,build,self.work/'install'/engine/sid,
                        sdk_root,cc,cxx,{'id':sid,'sdk':sdk,'arch':arch},tc['deployment_target'],[])
                    args += ['-DBUILD_STATIC=ON','-DBUILD_SHARED_LIBS=OFF','-DBUILD_TEST=OFF',
                        '-DBUILD_DATA=OFF','-DBUILD_SAMPLE=OFF','-DBUILD_SEPARATE_LIBS=OFF',
                        '-DBUILD_MERGED_PLUGINS=ON','-DENABLE_EXTERNAL_PLUGINS=OFF',
                        '-DENABLE_LOGGING=ON','-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF',
                        '-DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF',
                        '-DCMAKE_FIND_ROOT_PATH_MODE_LIBRARY=ONLY',
                        '-DCMAKE_FIND_ROOT_PATH_MODE_INCLUDE=ONLY']
                    self.command(args)
                    self.command(['cmake','--build',build,'--target','rime-static','--parallel','1'])
                    raw=build/'rime/lib/librime.a'
                    require(raw.is_file(), 'Rime archive missing')
                    prefix=self.work/'install'/engine/sid
                    (prefix/'lib').mkdir(parents=True,exist_ok=True)
                    lib=prefix/'lib'/(engine+'.a')
                    # spdlog is private and has no separately shipped XCFramework.
                    self.command(['xcrun','--sdk',sdk,'libtool','-static','-o',lib,
                                  raw,values['spdlog']['library']])
                    require(lib.is_file() and archive_magic(lib), 'Invalid engine archive')
                    require(self.command(['xcrun','lipo','-archs',lib]).strip()==arch, 'Wrong engine architecture')
                    symbols=self.command(['xcrun','nm','-gU',lib]).split()
                    require('_rime_get_api' in symbols and '_RimeReplaceInput' not in symbols,
                            'Invalid engine public API symbols')
                    for module in self.lock['abi_contract']['required_module_symbols']:
                        # Darwin nm emits the C++ Itanium mangled definition.
                        mangled = '__Z' + str(len(module)) + module + 'v'
                        require('_'+module in symbols or mangled in symbols,
                                'Missing static Rime module: '+module)
                    headers=prefix/'include'; headers.mkdir(parents=True)
                    for name in ('rime_api.h','rime_api_deprecated.h','rime_api_stdbool.h','rime_levers_api.h'):
                        require((src/'src'/name).is_file(), 'Missing public Rime header: '+name)
                        shutil.copyfile(src/'src'/name,headers/name)
                    receipt['libraries'].append({'id':engine,'slice':sid,
                        'path':str(lib.relative_to(self.work)), 'headers':str(headers.relative_to(self.work)),
                        'sha256':digest(lib),'arch':arch})
            receipt['status']='RIME_IOS_ENGINES_BUILT'
        except Exception as exc:
            receipt.update(status='FAIL',error=str(exc)); write_json(self.work/'RESULT.json',receipt); raise
        write_json(self.work/'RESULT.json',receipt)
        return receipt
