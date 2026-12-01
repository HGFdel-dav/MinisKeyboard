#!/usr/bin/env python3
"""Pinned, credential-free source acquisition and pre-compilation ABI gate."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
LOCK = PROJECT / 'resources/rime-dependency-lock.json'

class Failure(RuntimeError):
    pass

def require(ok, message):
    if not ok:
        raise Failure(message)

def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(131072), b''):
            h.update(chunk)
    return h.hexdigest()

def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.partial')
    tmp.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)

def load_lock(path=LOCK):
    obj = json.loads(Path(path).read_text(encoding='utf-8'))
    require(obj['format'] == 1, 'Unsupported dependency lock format')
    ids = set()
    for src in obj['sources']:
        require(re.fullmatch(r'[a-z0-9-]+', src['id']) and src['id'] not in ids, 'Duplicate/unsafe source id')
        ids.add(src['id'])
        require(re.fullmatch('[0-9a-f]{64}', src['sha256']), 'Unpinned SHA-256: ' + src['id'])
        require(re.fullmatch(r'[0-9a-f]{40}|[0-9]+\.[0-9]+\.[0-9]+', src['ref']), 'Floating source ref: ' + src['id'])
        require(src['url'].startswith('https://') and '@' not in src['url'], 'Only public HTTPS sources are accepted')
        require(isinstance(src['bytes'], int) and src['bytes'] > 0, 'Missing exact archive size')
        require(src['root'] not in ('', '.', '..') and '/' not in src['root'], 'Unsafe source archive root')
    require(set(obj['engines']) == {'librime', 'librime-sbxlm'}, 'Both engines are mandatory')
    require(len(obj['frameworks']) == 12 and len(set(obj['frameworks'])) == 12, 'All twelve distinct frameworks are mandatory')
    require(obj['toolchain']['iphoneos_sdk'] == '15.5', 'Device SDK must remain 15.5')
    require(obj['slices'] == [{'id': 'ios-arm64', 'sdk': 'iphoneos',
                               'arch': 'arm64', 'platform': 2}],
            'Exactly one pinned device slice is required')
    for engine in obj['engines'].values():
        require(engine['source'] in ids and engine['lua_plugin'] in ids, 'Unresolved engine source')
    return obj

def recipe_digest():
    files = sorted(p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    files.append(PROJECT / 'tools/stage_rime_dependencies.py')
    h = hashlib.sha256()
    for path in files:
        name = path.relative_to(PROJECT).as_posix().encode()
        h.update(name + b'\0' + bytes.fromhex(digest(path)))
    return h.hexdigest()

def cache_path(cache, src):
    return Path(cache) / (src['sha256'] + '.archive')

def verify_archive(path, src):
    require(Path(path).is_file() and not Path(path).is_symlink(), 'Missing/unsafe archive: ' + src['id'])
    require(Path(path).stat().st_size == src['bytes'], 'Archive size mismatch: ' + src['id'])
    require(digest(path) == src['sha256'], 'Archive SHA-256 mismatch: ' + src['id'])

def fetch_sources(lock, cache, offline=False):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    result = []
    # Explicitly disable netrc, git helpers and environment proxies. No credentials.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for src in lock['sources']:
        dst = cache_path(cache, src)
        if not dst.exists():
            require(not offline, 'Offline cache miss: ' + src['id'])
            part = dst.with_suffix('.partial')
            try:
                with opener.open(urllib.request.Request(src['url'], headers={'User-Agent': 'MinisKeyboard-pinned-dependencies/1'}), timeout=60) as inp, part.open('wb') as out:
                    require(inp.geturl().startswith('https://'), 'Insecure source redirect')
                    count = 0
                    while True:
                        chunk = inp.read(131072)
                        if not chunk:
                            break
                        count += len(chunk)
                        require(count <= src['bytes'], 'Download exceeded locked size: ' + src['id'])
                        out.write(chunk)
                verify_archive(part, src)
                part.replace(dst)
            finally:
                if part.exists():
                    part.unlink()
        verify_archive(dst, src)
        result.append({'id': src['id'], 'sha256': src['sha256'], 'bytes': src['bytes'], 'status': 'VERIFIED'})
    return result

def safe_name(name):
    p = PurePosixPath(name)
    require(name and '\\' not in name and not p.is_absolute() and '..' not in p.parts, 'Unsafe archive path: ' + name)
    return p

def extract_source(cache, src, destination):
    """Never trust a previously extracted tree; always extract verified bytes anew."""
    archive = cache_path(cache, src)
    verify_archive(archive, src)
    destination = Path(destination)
    require(not destination.exists(), 'Extraction destination already exists: ' + str(destination))
    destination.mkdir(parents=True)
    seen = set()
    total = 0
    try:
        with tarfile.open(archive, 'r:*') as tf:
            for member in tf:
                p = safe_name(member.name)
                require(p.parts[0] == src['root'], 'Unexpected source archive root: ' + src['id'])
                if len(p.parts) == 1:
                    require(member.isdir(), 'Root is not directory')
                    continue
                rel = PurePosixPath(*p.parts[1:])
                require(str(rel) not in seen, 'Duplicate source member: ' + str(rel))
                seen.add(str(rel))
                target = destination.joinpath(*rel.parts)
                require(not member.islnk() and not member.issym(), 'Source links are rejected: ' + member.name)
                require(member.isdir() or member.isfile(), 'Special archive member: ' + member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    total += member.size
                    require(total <= src['unpacked_limit'], 'Expanded source exceeds limit: ' + src['id'])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tf.extractfile(member) as inp, target.open('wb') as out:
                        shutil.copyfileobj(inp, out, 131072)
                    target.chmod(0o755 if member.mode & 0o111 else 0o644)
    except Exception:
        shutil.rmtree(destination)
        raise
    return destination

def sources_by_id(lock):
    return {s['id']: s for s in lock['sources']}

def no_comments(text):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)

def api_fields(text):
    normalized = re.sub(r'RIME_FLAVORED\(\s*(\w+)\s*\)', r'\1', no_comments(text))
    m = re.search(r'typedef\s+struct\s+rime_api_t\s*\{(.*?)\}\s*RimeApi\s*;', normalized, re.S)
    require(m is not None, 'Cannot parse RimeApi; do not silently relax the ABI gate')
    return [re.sub(r'\s+', '', x) for x in m.group(1).split(';') if x.strip()]

def levers_slots(text):
    normalized = re.sub(r'RIME_FLAVORED\(\s*(\w+)\s*\)', r'\1', no_comments(text))
    m = re.search(r'typedef\s+struct\s+rime_levers_api_t\s*\{(.*?)\}\s*RimeLeversApi\s*;', normalized, re.S)
    require(m is not None, 'Cannot parse RimeLeversApi; do not silently relax the ABI gate')
    return set(re.findall(r'\(\*\s*(\w+)\s*\)', m.group(1)))

OFFICIAL_COMMIT = '492eec0fb6201fa0cf07fe0efd817398392525aa'
OFFICIAL_HEADER_SHA = '92deb0176e1e9625876184ff740c74694b9b216b14e64d8702ebe1b247514814'

def source_api_check(lock, cache, project=PROJECT, engines=None):
    project = Path(project)
    contract = lock['abi_contract']
    for name, sha in contract['project_files'].items():
        require(digest(project / name) == sha, 'Consumer changed; review/re-lock its ABI: ' + name)
    local = (project / contract['header']).read_text(encoding='utf-8')
    expected_fields = api_fields(local)
    require(len(expected_fields) == 101, 'Require data_size and exactly 100 official function slots')
    require(not any('(*replace_input)' in x for x in expected_fields), 'Local replacement must not occupy upstream table')
    bridge_path = project / contract.get('consumer_bridge', 'Packages/RimeKit/Sources/ObjC/irime_api.m')
    bridge_lines = [l for l in bridge_path.read_text(encoding='utf-8').splitlines() if not l.lstrip().startswith('#define')]
    bare_deprecated = sorted(set(re.findall(r'(?<!->)\b(Rime[A-Z]\w+)\s*\(', no_comments('\n'.join(bridge_lines)))))
    require(not bare_deprecated, 'Consumer bridge still calls deprecated global Rime* C symbols: ' + ', '.join(bare_deprecated))
    compat = (project / 'Packages/RimeKit/Sources/C/rime_input_compat.h').read_text(encoding='utf-8')
    require('#define MINIS_RIME_INPUT_VERSION "1.18.0"' in compat and
            '#define MINIS_RIME_INPUT_REVISION "' + OFFICIAL_COMMIT + '"' in compat,
            'Consumer contract does not accept this official source')
    result = {'status': 'PASS', 'scope': 'SOURCE_ONLY_NOT_ABI_EXECUTION', 'engines': {}}
    from source_adaptation import engine_source, migrated_read
    by_id = sources_by_id(lock)
    for engine in (engines or list(lock['engines'])):
        require(engine in lock['engines'], 'Unknown engine: ' + engine)
        spec = lock['engines'][engine]
        src, overlay = engine_source(lock, engine, cache, project)
        verify_archive(cache_path(cache, src), src)
        with tarfile.open(cache_path(cache, src), 'r:*') as tf:
            def archive_read(name):
                member = tf.getmember(src['root'] + '/' + name)
                require(member.isfile() and member.size <= 2000000, 'Unsafe API source member')
                return tf.extractfile(member).read()
            def read(name):
                return migrated_read(overlay, name, archive_read)
            raw_header = read('src/rime_api.h')
            engine_header = raw_header.decode('utf-8')
            engine_levers = read('src/rime_levers_api.h').decode('utf-8')
            cmake = read('CMakeLists.txt').decode('utf-8')
            code_files = ['src/rime_api.cc']
            try:
                tf.getmember(src['root'] + '/src/rime_api_impl.cc')
                code_files.append('src/rime_api_impl.cc')
            except KeyError:
                pass
            code = '\n'.join(read(x).decode('utf-8') for x in code_files)
        fields = api_fields(engine_header)
        up_levers = levers_slots(engine_levers)
        # Normalize only the official int-Bool flavored spelling, not signatures/slots.
        normal = lambda s: re.sub(r'RIME_FLAVORED\(\s*(\w+)\s*\)', r'\1', no_comments(s))
        declarations = set(re.findall(r'\b(Rime\w+|rime_get_api)\s*\(', normal(engine_header)))
        definitions = set(re.findall(r'\b(Rime\w+|rime_get_api)\s*\([^;{}]*\)\s*\{', normal(code), re.S))
        assigned_slots = set(re.findall(r'\bs_api\.(\w+)\s*=', normal(code)))
        missing = sorted(set(contract['required_c_symbols']) - declarations.intersection(definitions))
        missing_api_slots = sorted(set(contract.get('required_api_slots', [])) - assigned_slots)
        missing_levers_slots = sorted(set(contract.get('required_levers_slots', [])) - up_levers)
        version = re.search(r'set\(rime_version\s+([^\s)]+)\)', cmake)
        version = version.group(1) if version else None
        sha = hashlib.sha256(raw_header).hexdigest()
        problems = []
        if src['repository'] != 'https://github.com/rime/librime' or src['ref'] != OFFICIAL_COMMIT:
            problems.append('Not the exact accepted official repository/commit; fork is not relabeled')
        if sha != OFFICIAL_HEADER_SHA or fields != expected_fields:
            problems.append('Official header SHA or complete 100-slot signatures differ')
        if version != '1.18.0':
            problems.append('Engine declares ' + str(version) + ', consumer accepts exactly 1.18.0')
        if missing:
            problems.append('Missing declared AND implemented extern C APIs: ' + ', '.join(missing))
        if missing_api_slots:
            problems.append('Missing assigned RimeApi slots: ' + ', '.join(missing_api_slots))
        if missing_levers_slots:
            problems.append('Missing RimeLeversApi slots: ' + ', '.join(missing_levers_slots))
        if re.search(r'\bRimeReplaceInput\s*\([^;{}]*\)\s*\{', normal(code), re.S):
            problems.append('Kernel duplicates the application-owned RimeReplaceInput')
        result['engines'][engine] = {'status': 'BLOCKED' if problems else 'PASS',
            'source': spec['source'], 'source_commit': src['ref'], 'version': version,
            'source_header_sha256': sha, 'missing_c_symbols': missing,
            'missing_api_slots': missing_api_slots, 'missing_levers_slots': missing_levers_slots,
            'table_equal': fields == expected_fields, 'consumer_field_count': len(expected_fields),
            'adaptation_manifest_sha256': overlay['manifest_sha256'] if overlay else None,
            'provenance_source': spec['source'],
            'source_field_count': len(fields), 'problems': problems}
        if problems:
            result['status'] = 'BLOCKED'
    return result

def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check-lock', 'fetch', 'verify-sources', 'check-api'])
    parser.add_argument('--lock', type=Path, default=LOCK)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--engine', action='append', help='Optional engine filter for check-api; omitted checks all locked engines')
    args = parser.parse_args()
    try:
        lock = load_lock(args.lock)
        report = {'status': 'PASS', 'lock_sha256': digest(args.lock), 'recipe_sha256': recipe_digest(), 'ios_build': 'NOT_RUN'}
        if args.action in ('fetch', 'verify-sources', 'check-api'):
            report['sources'] = fetch_sources(lock, args.cache, offline=args.action != 'fetch')
        if args.action == 'check-api':
            report['api'] = source_api_check(lock, args.cache, engines=args.engine)
            report['status'] = report['api']['status']
        write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report['status'] == 'PASS' else 2
    except Exception as exc:
        write_json(args.report, {'status': 'FAIL', 'error': str(exc), 'ios_build': 'NOT_RUN'})
        print('FAIL: ' + str(exc))
        return 2

if __name__ == '__main__':
    raise SystemExit(cli())
