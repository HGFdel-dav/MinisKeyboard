"""Six real Apple link-smokes, never execution of target programs.

All objects in each engine are force-loaded, so hidden unresolved dependencies
cannot be masked by the short probe. Each engine uses its own executable to
avoid duplicate official/custom Rime symbol definitions.
"""
from pathlib import Path
import struct
from dependencies import PROJECT, require, digest, write_json
from ios_leaf import IOSLeafBuilder, require_gates
from framework_assembly import SLICES, safe_path, check_archive, tree

DEPS=('boost_atomic','boost_filesystem','boost_regex','boost_system','boost_locale',
      'libglog','libleveldb','libmarisa','libopencc','libyaml-cpp')


def check_link_image(path,arch,platform,lock):
    path=safe_path(path)
    require(path.is_file() and 32<path.stat().st_size<=1000000000,'Missing/oversized linked probe')
    with path.open('rb') as stream:
        head=stream.read(32)
        magic,cpu,subtype,kind,count,length,flags,reserved=struct.unpack('<8I',head)
        require(magic==0xfeedfacf and kind==2,'Probe is not a linked Mach-O executable')
        require(cpu=={'arm64':0x100000c,'x86_64':0x1000007}[arch] and
                (arch!='arm64' or (subtype&0xffffff)==0),'Probe has wrong CPU')
        require(length<=1048576 and 0<count<=500,'Invalid linked load commands')
        commands=stream.read(length)
    offset=0; builds=[]
    for i in range(count):
        require(offset+8<=len(commands),'Truncated linked command')
        cmd,size=struct.unpack_from('<II',commands,offset)
        require(size>=8 and offset+size<=len(commands),'Invalid linked command')
        if cmd==0x32:
            require(size>=24,'Truncated linked build version')
            builds.append(struct.unpack_from('<III',commands,offset+8))
        offset+=size
    version=lambda text:sum(int(v)<<shift for v,shift in zip(text.split('.'),(16,8,0)))
    require(offset==len(commands) and builds==[(platform,
        version(lock['toolchain']['deployment_target']),version('15.5'))],
        'Linked probe has wrong SDK/minimum/platform')
    return {'sha256':digest(path),'bytes':path.stat().st_size}


class LinkSmokeBuilder(IOSLeafBuilder):
    def run(self,lock_sha,inputs,project=PROJECT):
        require_gates(self.toolchain,self.api,self.lock)
        require(set(inputs)==set(SLICES),'All link-smoke input slices required')
        self.work=safe_path(self.work)
        require(not self.work.exists(),'Fresh link-smoke workspace required')
        pins={}
        for sid,(_,arch,platform) in SLICES.items():
            for name in self.lock['frameworks']:
                item=inputs[sid][name];lib=safe_path(item['library']);headers=safe_path(item['headers'])
                for p in (lib,headers):
                    require(p!=self.work and p not in self.work.parents and self.work not in p.parents,
                            'Link-smoke input/output overlap')
                check_archive(lib,{arch},platform,self.lock,name)
                pins[(sid,name)]=(digest(lib),tree(headers))
        self.work.mkdir(parents=True)
        report={'format':1,'status':'RUNNING','lock_sha256':lock_sha,'link_smoke':{},
                'scope':'REAL_LINK_ONLY_NOT_TARGET_EXECUTION','images':{}}
        write_json(self.work/'RESULT.json',report)
        try:
            tc=self.lock['toolchain']
            require(self.command(['xcodebuild','-version']).splitlines()==[
                'Xcode '+tc['xcode_version'],'Build version '+tc['xcode_build']], 'Xcode changed before linking')
            for engine in self.lock['engines']:
                for sid,(sdk,arch,platform) in SLICES.items():
                    items=inputs[sid]
                    for name in (*DEPS,engine):
                        sha,headers=pins[(sid,name)]
                        require(digest(items[name]['library'])==sha and tree(items[name]['headers'])==headers,
                                'Library/headers changed before link')
                    root=self.command(['xcrun','--sdk',sdk,'--show-sdk-path'])
                    require(Path(root).is_absolute() and Path(root).is_dir(),'SDK root missing')
                    require(self.command(['xcrun','--sdk',sdk,'--show-sdk-version'])==tc[sdk+'_sdk'], 'Link SDK changed')
                    compiler=self.command(['xcrun','--sdk',sdk,'--find','clang++'])
                    require(Path(compiler).is_file(),'Link compiler missing')
                    stem=self.work/engine/sid;stem.mkdir(parents=True)
                    probe=stem/'probe.cpp';image=stem/'probe'
                    probe.write_text('#include "rime_api.h"\n#include "rime_levers_api.h"\n'
                        'int main() { RimeApi* api = rime_get_api();\n'
                        'return !api || !api->set_input || !api->find_module; }\n')
                    target=arch+'-apple-ios'+tc['deployment_target']+('-simulator' if platform==7 else '')
                    args=[compiler,'-target',target,'-isysroot',root,'-std=c++17','-O0',
                        '-I',items[engine]['headers'],probe,
                        '-Xlinker','-force_load','-Xlinker',items[engine]['library']]
                    args += [items[name]['library'] for name in DEPS]
                    args += ['-lc++','-liconv','-o',image]
                    self.command(args)
                    report['images'][engine+'/'+sid]=check_link_image(image,arch,platform,self.lock)
                    report['link_smoke'][engine+'/'+sid]='PASS'
                    write_json(self.work/'RESULT.json',report)
            require(len(report['link_smoke'])==2,'Incomplete dual-engine link-smokes')
            report['status']='DUAL_ENGINE_LINK_SMOKES_PASS'
            return report
        except BaseException as exc:
            report.update(status='FAIL',error=type(exc).__name__+': '+str(exc));raise
        finally:
            write_json(self.work/'RESULT.json',report)
