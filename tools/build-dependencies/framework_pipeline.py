"""Sequential offline build through static XCFramework verification.

This is not the release artifact finalizer: link-smoke and complete artifact
verification remain separate and no ready-to-stage receipt is fabricated.
"""
from pathlib import Path
from dependencies import PROJECT, digest, require, write_json
from foundations import FoundationBuilder
from rime_ios import RimeIOSBuilder
from framework_assembly import FrameworkAssembly
from ios_leaf import require_gates

class FrameworkPipeline:
    def __init__(self, lock, cache, work, toolchain, api, runner=None):
        self.lock,self.cache,self.work=lock,Path(cache),Path(work).resolve()
        self.toolchain,self.api,self.runner=toolchain,api,runner

    def run(self,lock_sha,project=PROJECT):
        require_gates(self.toolchain,self.api,self.lock)
        require(not self.work.exists(),'Refusing existing pipeline work directory')
        self.work.mkdir(parents=True)
        result={'format':1,'status':'RUNNING','scope':'FRAMEWORK_PIPELINE_ONLY',
                'lock_sha256':lock_sha,'complete_rime_build':False,
                'link_smoke':'NOT_RUN','frameworks_generated':0,'steps':{}}
        def save():write_json(self.work/'RESULT.json',result)
        save()
        try:
            base=FoundationBuilder(self.lock,self.cache,self.work/'foundations',
                    self.toolchain,self.api,self.runner).run(lock_sha,project)
            result['steps']['foundations']=base;save()
            require(base['status']=='IOS_FOUNDATIONS_BUILT','Foundation pipeline failed')
            base_root=self.work/'foundations'
            deps={s['id']:{} for s in self.lock['slices']}
            names={'glog':'libglog','leveldb':'libleveldb','yaml-cpp':'libyaml-cpp',
                   'marisa':'libmarisa','opencc':'libopencc'}
            for item in base['libraries']:
                lib=(base_root/item['path']).resolve()
                headers=(base_root/item['headers']).resolve()
                require(base_root in lib.parents and base_root in headers.parents,
                        'Foundation path escaped workspace')
                require(digest(lib)==item['sha256'],'Foundation archive changed')
                name=names.get(item['id'],item['id'])
                require(name not in deps[item['slice']],'Duplicate dependency')
                deps[item['slice']][name]={'library':lib,'headers':headers}
            engines_root=self.work/'engines'
            engines=RimeIOSBuilder(self.lock,self.cache,engines_root,
                    self.toolchain,self.api,self.runner).run(lock_sha,deps,project)
            result['steps']['engines']=engines;save()
            require(engines['status']=='RIME_IOS_ENGINES_BUILT','Engine pipeline failed')
            for item in engines['libraries']:
                lib=engines_root/item['path'];headers=engines_root/item['headers']
                require(digest(lib)==item['sha256'],'Engine archive changed')
                deps[item['slice']][item['id']]={'library':lib,'headers':headers}
            # spdlog is merged into the engines and is not a 13th framework.
            inputs={sid:{name:item for name,item in items.items() if name!='spdlog'}
                    for sid,items in deps.items()}
            assembled=FrameworkAssembly(self.lock,self.work/'assembly',
                    self.toolchain,self.api,self.runner).run(inputs)
            result['steps']['assembly']=assembled;save()
            require(assembled['status']=='XCFRAMEWORKS_STATICALLY_VERIFIED_ONLY',
                    'Framework assembly did not verify')
            result.update(status='FRAMEWORK_PIPELINE_STATICALLY_VERIFIED_ONLY',
                          frameworks_generated=12)
        except Exception as exc:
            result.update(status='FAIL',error=str(exc));save();raise
        save();return result
