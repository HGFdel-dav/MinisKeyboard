"""Complete offline dependency pipeline; no implicit application-tree staging."""
import json, shutil, tarfile
from pathlib import Path
from dependencies import (PROJECT, LOCK, digest, recipe_digest, require, write_json,
                          fetch_sources, sources_by_id, cache_path, safe_name)
from ios_leaf import IOSLeafBuilder, require_gates
from framework_pipeline import FrameworkPipeline
from link_smoke import LinkSmokeBuilder
from host_support import HostSupportBuilder
from artifacts import inventory, verify_artifact
from framework_assembly import safe_path


def collect_licenses(lock,cache,root):
    root=Path(root);result={}
    for src in lock['sources']:
        require(src.get('license_paths'),'Source lacks license declaration: '+src['id'])
        result[src['id']]={}
        wanted={src['root']+'/'+str(safe_name(name)):name for name in src['license_paths']}
        with tarfile.open(cache_path(cache,src),'r|*') as tf:
            while wanted:
                member=tf.next()
                require(member is not None,'Missing source license: '+src['id'])
                name=wanted.get(member.name)
                if name is not None:
                    require(member.isfile() and 0<member.size<=3000000,'Unsafe license: '+src['id'])
                    rel='licenses/'+src['id']+'/'+name
                    out=root/rel;out.parent.mkdir(parents=True,exist_ok=True)
                    with tf.extractfile(member) as inp,out.open('wb') as stream:
                        shutil.copyfileobj(inp,stream,131072)
                    result[src['id']][rel]={'sha256':digest(out),'bytes':out.stat().st_size}
                    del wanted[member.name]
                # Avoid retaining thousands of irrelevant Boost TarInfo objects.
                tf.members.clear()
    return result


class CompleteDependencyBuilder(IOSLeafBuilder):
    def run(self,lock_sha,create_support,project=PROJECT):
        require_gates(self.toolchain,self.api,self.lock)
        self.work=safe_path(self.work);cache=safe_path(self.cache);project=safe_path(project)
        require(not self.work.exists(),'Fresh full-build workspace required')
        require(self.work!=cache and self.work not in cache.parents and cache not in self.work.parents,
                'Full build overlaps source cache')
        require(self.work!=project and self.work not in project.parents,
                'Full build may not overwrite application sources')
        require(lock_sha==digest(project/'resources/rime-dependency-lock.json'), 'Full build uses another lock')
        verified=fetch_sources(self.lock,cache,offline=True)
        initial_recipe=recipe_digest()
        self.work.mkdir(parents=True)
        result={'format':1,'status':'RUNNING','scope':'FULL_DEPENDENCY_BUILD',
                'lock_sha256':lock_sha,'recipe_sha256':initial_recipe,
                'complete_rime_build':False,'frameworks_generated':0,'steps':{}}
        artifact=self.work/'artifact'
        def save():write_json(self.work/'RESULT.json',result)
        save()
        try:
            frameworks_root=self.work/'frameworks'
            frameworks=FrameworkPipeline(self.lock,cache,frameworks_root,
                self.toolchain,self.api,self.runner).run(lock_sha,project)
            result['steps']['frameworks']=frameworks;save()
            require(frameworks['status']=='FRAMEWORK_PIPELINE_STATICALLY_VERIFIED_ONLY',
                    'Twelve-framework pipeline failed')
            inputs={sid:{name:{'library':Path(item['library']),'headers':Path(item['headers'])}
                for name,item in items.items()} for sid,items in frameworks['steps']['assembly']['inputs'].items()}
            links=LinkSmokeBuilder(self.lock,cache,self.work/'links',self.toolchain,
                self.api,self.runner).run(lock_sha,inputs,project)
            require(links['status']=='DUAL_ENGINE_LINK_SMOKES_PASS','Real link-smokes incomplete')
            result['steps']['links']=links;save()
            support=HostSupportBuilder(self.lock,cache,self.work/'host-support',
                self.toolchain,self.api,self.runner).run(lock_sha,create_support,project)
            require(support['status']=='HOST_SUPPORT_BUILT_AND_VERIFIED','SharedSupport build failed')
            result['steps']['support']=support;save()
            artifact.mkdir()
            shutil.copytree(frameworks_root/'assembly/Frameworks',artifact/'Frameworks')
            for name, entry in frameworks['steps']['assembly']['frameworks'].items():
                require(inventory(artifact/'Frameworks'/(name+'.xcframework'))==entry['files'],
                        'Framework changed after assembly/link: '+name)
            support_path=Path(support['archive']['path'])
            require(digest(support_path)==support['archive']['sha256'],'SharedSupport changed')
            target=artifact/'Resources/SharedSupport/SharedSupport.zip'
            target.parent.mkdir(parents=True);shutil.copyfile(support_path,target)
            licenses=collect_licenses(self.lock,cache,artifact)
            require(recipe_digest()==initial_recipe and
                digest(project/'resources/rime-dependency-lock.json')==lock_sha,
                'Source lock/recipe changed during complete build')
            receipt={'format':1,'status':'BUILT_AND_STATICALLY_VERIFIED',
                'lock_sha256':lock_sha,'recipe_sha256':initial_recipe,
                'toolchain':self.toolchain,'source_api':self.api,
                'sources':{s['id']:s['sha256'] for s in verified},
                'link_smoke':links['link_smoke'],'link_images':links['images'],
                'framework_headers':{name:{sid:entry['header_files'] for sid,items in
                    frameworks['steps']['assembly']['inputs'].items() for key,entry in items.items() if key==name}
                    for name in self.lock['frameworks']},
                'licenses':licenses,'device_acceptance':'NOT_RUN'}
            write_json(artifact/'build-receipt.json',receipt)
            write_json(artifact/'artifact-manifest.json',{'format':1,'files':inventory(artifact)})
            validation=verify_artifact(artifact,self.lock,lock_sha,project)
            require(validation['status']=='PASS','Complete artifact did not verify')
            result.update(status='BUILT_AND_STATICALLY_VERIFIED',complete_rime_build=True,
                frameworks_generated=12,artifact=str(artifact),validation=validation)
            return result
        except BaseException as exc:
            result.update(status='FAIL',error=type(exc).__name__+': '+str(exc))
            # A failed tentative finalization must never leave a stageable receipt.
            if (artifact/'build-receipt.json').is_file():
                failed=json.loads((artifact/'build-receipt.json').read_text())
                failed.update(status='FAIL',error=result['error'])
                write_json(artifact/'build-receipt.json',failed)
                write_json(artifact/'artifact-manifest.json',{'format':1,'files':inventory(artifact)})
            raise
        finally:save()
