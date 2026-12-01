"""Validate and apply a hashed, explicit custom-source delta to official 1.18.

This never relabels the old fork as official. Both source archives, the complete
migration manifest and every changed file are checked before a source is used.
"""
from pathlib import Path
import hashlib, json, re, shutil, tarfile
from dependencies import (Failure, require, digest, safe_name, sources_by_id,
                          verify_archive, cache_path, OFFICIAL_COMMIT)


def checked_path(path):
    p=Path(path).absolute()
    require('..' not in p.parts, 'Traversal in migration path')
    for q in (p,*p.parents):require(not q.is_symlink(),'Symlink in migration path')
    return p


def engine_source(lock, engine, cache, project):
    record=lock['engines'][engine];byid=sources_by_id(lock)
    adaptation=record.get('adaptation')
    if adaptation is None:return byid[record['source']],None
    require(engine=='librime-sbxlm' and record['source']=='rime-sbxlm',
            'Only the named custom fork can use the reviewed source delta')
    require(set(adaptation)=={'base_source','root','manifest_sha256'},
            'Unknown/missing source adaptation fields')
    require(adaptation['base_source']=='rime','Adaptation base must be pinned official Rime')
    base,fork=byid['rime'],byid['rime-sbxlm']
    require(base['repository']=='https://github.com/rime/librime' and
            base['ref']==OFFICIAL_COMMIT,'Migration base is not accepted official commit')
    verify_archive(cache_path(cache,base),base)
    verify_archive(cache_path(cache,fork),fork)
    rel=safe_name(adaptation['root'])
    require(str(rel)==adaptation['root'] and rel.parts[0]=='vendor','Migration must be explicit vendored source')
    project=checked_path(project);root=checked_path(project/rel)
    require(project in root.parents and root.is_dir(),'Missing/escaped migration root')
    manifest=checked_path(root/'MIGRATION.json')
    require(manifest.is_file() and manifest.stat().st_size<=1048576 and
            digest(manifest)==adaptation['manifest_sha256'],'Migration manifest changed')
    meta=json.loads(manifest.read_text())
    require(meta.get('format')==1 and meta.get('status')=='SOURCE_MIGRATED_NOT_COMPILED'
            and meta.get('conflicts_remaining')==0,'Migration has unresolved conflicts')
    require(meta.get('base_commit')==base['ref'] and meta.get('fork_commit')==fork['ref'],
            'Migration source provenance mismatch')
    files=meta.get('files',{})
    require(isinstance(files,dict) and 1<=len(files)<=100,'Incomplete migration file inventory')
    allowed=set(files)|{'MIGRATION.json','sbxlm-on-1.18.patch'}
    actual=set()
    for p in root.rglob('*'):
        checked_path(p)
        require(p.is_dir() or p.is_file(),'Special migration file')
        if p.is_file():actual.add(p.relative_to(root).as_posix())
    require(actual==allowed,'Untracked/missing migration file')
    with tarfile.open(cache_path(cache,base),'r:*') as tf:
        for name,entry in files.items():
            n=safe_name(name)
            require(str(n)==name and name.startswith('src/') and n.suffix in ('.h','.cc'),
                    'Migration may change only explicit C++ source/header files')
            require(name not in ('src/rime_api.h','src/rime_api_stdbool.h','src/rime_levers_api.h'),
                    'Public API headers must remain exact official bytes')
            p=checked_path(root/n)
            require(p.is_file() and 0<p.stat().st_size<=2000000 and
                    p.stat().st_size==entry['bytes'] and digest(p)==entry['sha256'],
                    'Changed migration payload: '+name)
            require(not re.search(r'(?m)^(<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)',p.read_text()),
                    'Conflict marker in migrated source: '+name)
            try:
                member=tf.getmember(base['root']+'/'+name)
                require(member.isfile() and member.size<=2000000,'Unsafe migration base member')
                raw=tf.extractfile(member).read()
            except KeyError:raw=b''
            require(hashlib.sha256(raw).hexdigest()==entry['base_sha256'],
                    'Migration was derived from another base: '+name)
    return base,{'root':root,'manifest_sha256':adaptation['manifest_sha256'],'meta':meta}


def apply_overlay(overlay, destination):
    if overlay is None:return
    destination=checked_path(destination)
    for name,entry in overlay['meta']['files'].items():
        source=checked_path(overlay['root']/name)
        require(digest(source)==entry['sha256'],'Migration changed after preflight')
        target=checked_path(destination/name)
        require(destination in target.parents,'Escaped source overlay')
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,target)


def migrated_read(overlay,name,fallback):
    if overlay and name in overlay['meta']['files']:
        p=checked_path(overlay['root']/name)
        require(digest(p)==overlay['meta']['files'][name]['sha256'],'Migration changed during API check')
        return p.read_bytes()
    return fallback(name)


def local_migration_pins(lock, project):
    """Recheck consumed vendor bytes when finalizing/staging without a cache."""
    result={}
    for engine,record in lock['engines'].items():
        spec=record.get('adaptation')
        if spec is None:continue
        root=checked_path(checked_path(project)/safe_name(spec['root']))
        manifest=checked_path(root/'MIGRATION.json')
        require(digest(manifest)==spec['manifest_sha256'],'Migration manifest changed since build')
        meta=json.loads(manifest.read_text())
        files=meta['files']
        actual=set()
        for p in root.rglob('*'):
            checked_path(p)
            require(p.is_dir() or p.is_file(), 'Special migration payload since build')
            if p.is_file():actual.add(p.relative_to(root).as_posix())
        require(actual==set(files)|{'MIGRATION.json','sbxlm-on-1.18.patch'},'Migration inventory changed since build')
        for name,item in files.items():
            p=checked_path(root/safe_name(name))
            require(root in p.parents and digest(p)==item['sha256'] and p.stat().st_size==item['bytes'],
                    'Migration payload changed since build: '+name)
        result[engine]=spec['manifest_sha256']
    return result
