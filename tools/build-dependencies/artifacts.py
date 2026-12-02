#!/usr/bin/env python3
"""Portable fail-closed XCFramework/static Mach-O and support-package inspection."""
import json
import plistlib
from pathlib import Path
import struct
import zipfile
from dependencies import Failure, require, digest, safe_name, recipe_digest

CPUS = {0x0100000c: 'arm64', 0x01000007: 'x86_64'}

def archive_name(name):
    return (name if name.startswith('lib') else 'lib' + name) + '.a'

def inventory(root):
    root = Path(root)
    result = {}
    folded = set()
    for p in sorted(root.rglob('*')):
        require(not p.is_symlink(), 'Symlink in artifact: ' + str(p))
        require(p.is_dir() or p.is_file(), 'Special file in artifact')
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            require(rel.casefold() not in folded, 'Case-colliding artifact path')
            folded.add(rel.casefold())
            if rel != 'artifact-manifest.json':
                result[rel] = {'sha256': digest(p), 'bytes': p.stat().st_size}
    return result

def _version(n):
    return '{}.{}.{}'.format(n >> 16, (n >> 8) & 255, n & 255)

def inspect_binary(data):
    """Read archives and every constituent object; do not infer SDK from plist or filename."""
    if data[:8] == b'!<arch>\n':
        pos, result = 8, []
        while pos < len(data):
            require(pos + 60 <= len(data), 'Truncated ar header')
            head = data[pos:pos + 60]
            require(head[58:60] == b'`\n', 'Invalid ar header')
            try:
                length = int(head[48:58])
            except ValueError:
                raise Failure('Invalid ar member size')
            require(length >= 0 and pos + 60 + length <= len(data), 'Truncated ar member')
            body = data[pos + 60:pos + 60 + length]
            name = head[:16].decode('ascii').strip()
            if name.startswith('#1/'):
                n = int(name[3:])
                require(n <= len(body), 'Invalid BSD ar name')
                name, body = body[:n].rstrip(b'\0').decode('utf-8'), body[n:]
            if not (name.startswith('__.SYMDEF') or name in ('/', '//', '/SYM64/')):
                result.extend(inspect_binary(body))
            pos += 60 + length + (length % 2)
        require(result, 'No Mach-O objects in static archive')
        return result
    if data[:4] in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        wide = data[:4] == b'\xca\xfe\xba\xbf'
        count = struct.unpack_from('>I', data, 4)[0]
        require(0 < count <= 8, 'Invalid universal binary architecture count')
        size, result, ranges, cpus = (32 if wide else 20), [], [], set()
        require(8 + size * count <= len(data), 'Truncated fat header')
        for i in range(count):
            p = 8 + size * i
            cpu = struct.unpack_from('>I', data, p)[0]
            require(cpu not in cpus and cpu in CPUS, 'Duplicate/unsupported fat CPU')
            cpus.add(cpu)
            off, length = struct.unpack_from('>QQ' if wide else '>II', data, p + 8)
            require(off >= 8 + size * count and length > 0 and off + length <= len(data), 'Invalid fat slice range')
            require(all(off + length <= a or off >= b for a, b in ranges), 'Overlapping fat slices')
            ranges.append((off, off + length))
            objects = inspect_binary(data[off:off + length])
            require(all(x['arch'] == CPUS[cpu] for x in objects), 'Fat CPU disagrees with object')
            result.extend(objects)
        return result
    require(data[:4] == b'\xcf\xfa\xed\xfe' and len(data) >= 32, 'Expected little-endian 64-bit Mach-O object; bitcode/ELF/dylib not accepted')
    magic, cpu, subtype, filetype, ncmds, cmdbytes, flags, reserved = struct.unpack_from('<8I', data)
    require(cpu in CPUS and filetype == 1, 'Unexpected CPU or non-object Mach-O')
    require(cpu != 0x0100000c or subtype & 0xffffff == 0, 'arm64e is not silently substituted for arm64')
    require(32 + cmdbytes <= len(data) and ncmds <= 500, 'Truncated Mach-O commands')
    cursor, builds, symbols = 32, [], set()
    for _ in range(ncmds):
        require(cursor + 8 <= 32 + cmdbytes, 'Truncated load command')
        cmd, size = struct.unpack_from('<II', data, cursor)
        require(size >= 8 and cursor + size <= 32 + cmdbytes, 'Invalid load-command size')
        if cmd == 0x32:
            require(size >= 24, 'Truncated LC_BUILD_VERSION')
            plat, minimum, sdk, tools = struct.unpack_from('<4I', data, cursor + 8)
            builds.append({'platform': plat, 'minimum': _version(minimum), 'sdk': _version(sdk)})
        if cmd == 2:
            require(size >= 24, 'Truncated LC_SYMTAB')
            symoff, count, stroff, strsize = struct.unpack_from('<4I', data, cursor + 8)
            require(symoff + 16 * count <= len(data) and stroff + strsize <= len(data), 'Truncated symbol/string table')
            strings = data[stroff:stroff + strsize]
            for i in range(count):
                idx, typ, sect, desc, value = struct.unpack_from('<IBBHQ', data, symoff + 16 * i)
                if typ & 1 and not typ & 0xe0 and typ & 0x0e in (2, 14):
                    require(idx < len(strings), 'Invalid symbol string offset')
                    end = strings.find(b'\0', idx)
                    require(end >= 0, 'Unterminated symbol')
                    symbols.add(strings[idx:end].decode('utf-8', errors='strict'))
        cursor += size
    require(cursor == 32 + cmdbytes and len(builds) == 1, 'Require exactly one LC_BUILD_VERSION per object; legacy min-version alone is not SDK proof')
    return [dict(arch=CPUS[cpu], symbols=symbols, **builds[0])]

# Shared include trees that Xcode would otherwise install several times.
# Only boost_system publishes the Boost headers and only librime publishes
# the Rime API headers; the other archives stay headerless.
HEADERLESS_FRAMEWORKS = frozenset({'boost_atomic', 'boost_filesystem',
                                   'boost_regex', 'boost_locale',
                                   'librime-sbxlm'})


def check_framework(root, name, lock, require_headers=False):
    xc = Path(root) / 'Frameworks' / (name + '.xcframework')
    require(xc.is_dir(), 'Missing framework: ' + name)
    with (xc / 'Info.plist').open('rb') as f:
        info = plistlib.load(f)
    require(info.get('XCFrameworkFormatVersion') == '1.0', 'Unknown XCFramework format')
    slices = info.get('AvailableLibraries', [])
    require(len(slices) == 1, 'Require the single device slice: ' + name)
    expected = {'ios-arm64': ({'arm64'}, 2, None)}
    seen, report, valid_files = set(), {}, {'Info.plist'}
    for s in slices:
        ident = s['LibraryIdentifier']
        require(ident in expected and ident not in seen, 'Unexpected/duplicate XCFramework slice')
        seen.add(ident)
        arches, platform, variant = expected[ident]
        require(s.get('SupportedPlatform') == 'ios' and s.get('SupportedPlatformVariant') == variant and set(s['SupportedArchitectures']) == arches, 'XCFramework platform/architecture mismatch')
        require(s['LibraryPath'] == archive_name(name), 'Unexpected static library filename')
        valid_files.add(ident + '/' + s['LibraryPath'])
        if require_headers or 'HeadersPath' in s:
            require(s.get('HeadersPath') == 'Headers', 'Unexpected/missing framework HeadersPath')
            header_root = xc / ident / 'Headers'
            require(header_root.is_dir() and not header_root.is_symlink(), 'Missing framework headers')
            header_files = inventory(header_root)
            require(header_files and not (header_root / 'artifact-manifest.json').exists(),
                    'Empty/reserved framework headers')
            valid_files.update(ident + '/Headers/' + rel for rel in header_files)
        p = xc / ident / s['LibraryPath']
        objects = inspect_binary(p.read_bytes())
        require(set(o['arch'] for o in objects) == arches, 'Missing/extra real object architectures')
        require(all(o['platform'] == platform and o['sdk'] == lock['toolchain']['iphoneos_sdk'] + '.0' and o['minimum'] == lock['toolchain']['deployment_target'] + '.0' for o in objects), 'Object SDK/minimum/platform mismatch: ' + name)
        counts = {}
        for arch in sorted(arches):
            subset = [o for o in objects if o['arch'] == arch]
            syms = set().union(*(o['symbols'] for o in subset))
            if name in lock['engines']:
                missing = set('_' + x for x in lock['abi_contract']['required_c_symbols']) - syms
                require(not missing, 'Missing actual exported C definitions: ' + ', '.join(sorted(missing)))
                require('_RimeReplaceInput' not in syms, 'Engine archive duplicates application-owned _RimeReplaceInput')
                require(all(any(x in sym for sym in syms) for x in lock['abi_contract']['required_module_symbols']), 'Static Lua/default module linkage is missing')
            counts[arch] = len(subset)
        report[ident] = {'objects_per_arch': counts,
                         'sdk': lock['toolchain']['iphoneos_sdk'],
                         'minimum': lock['toolchain']['deployment_target']}
    actual = {p.relative_to(xc).as_posix() for p in xc.rglob('*') if p.is_file()}
    require(actual == valid_files, 'Unexpected files in framework: ' + name)
    return report

def check_support(path, lock, lock_sha):
    with zipfile.ZipFile(path) as z:
        files, folded = {}, set()
        total = 0
        for member in z.infolist():
            safe_name(member.filename)
            require(not member.is_dir(), 'Directory entries are not part of deterministic support ZIP')
            require((member.external_attr >> 16) & 0o170000 != 0o120000, 'ZIP symlink')
            require(member.filename.casefold() not in folded, 'Duplicate/case-colliding ZIP path')
            folded.add(member.filename.casefold())
            total += member.file_size
            require(total <= 150000000, 'Expanded support ZIP exceeds bound')
            files[member.filename] = z.read(member)
        needed = {'default.yaml', 'key_bindings.yaml', 'punctuation.yaml', 'symbols.yaml', 'essay.txt', 'hamster.yaml', 'opencc/t2s.json', 'opencc/emoji.json', 'opencc/emoji_word.txt', 'opencc/emoji_category.txt', 'shared-support-manifest.json'}
        require(needed <= files.keys(), 'Not a complete BASE SharedSupport package')
        require(b'schema_list: []' in files['default.yaml'], 'Base support package must not advertise absent schemes')
        require(not any(x.endswith(('.schema.yaml', '.table.bin', '.prism.bin', '.reverse.bin')) for x in files), 'Base resources confused with pre-deployed scheme data')
        meta = json.loads(files['shared-support-manifest.json'])
        require(meta['phase'] == 'OPENCC_COMPILED_RIME_SCHEMAS_NOT_DEPLOYED' and meta['rime_schemas_deployed'] is False and meta['lock_sha256'] == lock_sha, 'Resource provenance/phase mismatch')
        import hashlib
        actual = {n: {'sha256': hashlib.sha256(v).hexdigest(), 'bytes': len(v)} for n, v in files.items() if n != 'shared-support-manifest.json'}
        require(meta['files'] == actual, 'Resource manifest is incomplete or changed')
        for local, sha in lock['shared_support']['local_inputs'].items():
            require(hashlib.sha256(files[Path(local).name]).hexdigest() == sha, 'Unpinned local support input')
        def refs(value):
            if isinstance(value, dict):
                if isinstance(value.get('file'), str):
                    yield value['file']
                for v in value.values():
                    yield from refs(v)
            elif isinstance(value, list):
                for v in value:
                    yield from refs(v)
        for name, data in files.items():
            if name.startswith('opencc/') and name.endswith('.json'):
                for ref in refs(json.loads(data)):
                    p = safe_name(ref)
                    require(len(p.parts) == 1 and 'opencc/' + ref in files, 'Missing OpenCC referenced dictionary: ' + ref)
        expected_ocd2 = set(lock['shared_support'].get('expected_opencc_ocd2', []))
        actual_ocd2 = {x[len('opencc/'):] for x in files if x.startswith('opencc/') and x.endswith('.ocd2')}
        if expected_ocd2:
            require(actual_ocd2 == expected_ocd2, 'Compiled OpenCC .ocd2 set differs from locked expected list')
        else:
            require(len(actual_ocd2) == 16, 'Require all 16 OpenCC compiled dictionaries')
        return {'phase': meta['phase'], 'files': len(files), 'opencc_ocd2_count': len(actual_ocd2), 'rime_schemas_deployed': False}

def verify_artifact(root, lock, lock_sha, project):
    root = Path(root)
    actual = inventory(root)
    meta = json.loads((root / 'artifact-manifest.json').read_text(encoding='utf-8'))
    require(meta['format'] == 1 and meta['files'] == actual, 'Artifact inventory/hash mismatch')
    receipt = json.loads((root / 'build-receipt.json').read_text(encoding='utf-8'))
    require(receipt['lock_sha256'] == lock_sha and receipt['recipe_sha256'] == recipe_digest(), 'Build uses another source lock/recipe')
    require(receipt['status'] == 'BUILT_AND_STATICALLY_VERIFIED' and receipt['source_api']['status'] == 'PASS', 'A NOT_RUN/ABI_BLOCKED receipt cannot be staged')
    from source_adaptation import local_migration_pins
    for engine, manifest_sha in local_migration_pins(lock, project).items():
        require(receipt['source_api']['engines'][engine].get('adaptation_manifest_sha256') == manifest_sha,
                'Build did not consume current custom source manifest')
    require(receipt['toolchain']['status'] == 'PASS', 'No actual macOS toolchain preflight')
    engine_checks = receipt['source_api'].get('engines', {})
    require(set(engine_checks) == set(lock['engines']) and
            all(value.get('status') == 'PASS' for value in engine_checks.values()),
            'Incomplete or failed source API receipt')
    for key, value in lock['toolchain'].items():
        if key != 'python_minimum':
            require(receipt['toolchain'][key] == value, 'Toolchain receipt mismatch: ' + key)
    require(receipt['sources'] == {s['id']: s['sha256'] for s in lock['sources']}, 'Missing/unpinned source in receipt')
    expected_links = {e + '/' + s['id'] for e in lock['engines'] for s in lock['slices']}
    require(set(receipt['link_smoke']) == expected_links and all(v == 'PASS' for v in receipt['link_smoke'].values()), 'Both engines must pass all three real link-smokes')
    images = receipt.get('link_images', {})
    require(set(images) == expected_links and all(
        isinstance(value.get('sha256'), str) and len(value['sha256']) == 64 and
        all(c in '0123456789abcdef' for c in value['sha256']) and
        isinstance(value.get('bytes'), int) and value['bytes'] > 32 for value in images.values()),
        'Missing linked image evidence')
    for name, sha in lock['abi_contract']['project_files'].items():
        require(digest(Path(project) / name) == sha, 'Consumer ABI changed since build')
    framework_dir = root / 'Frameworks'
    require({p.name for p in framework_dir.iterdir()} == {x + '.xcframework' for x in lock['frameworks']}, 'Artifact must contain exactly twelve frameworks')
    allowed = {'build-receipt.json', 'Resources/SharedSupport/SharedSupport.zip'}
    for path in actual:
        require(path in allowed or path.startswith(('Frameworks/', 'licenses/')), 'Unexpected artifact content: ' + path)
    headers_receipt = receipt.get('framework_headers', {})
    require(set(headers_receipt) == set(lock['frameworks']), 'Missing complete header provenance')
    for name in lock['frameworks']:
        if name in HEADERLESS_FRAMEWORKS:
            continue
        expected_headers = headers_receipt[name]
        require(set(expected_headers) == {s['id'] for s in lock['slices']}, 'Missing header slice provenance')
        for ident, sid in (('ios-arm64','ios-arm64'),):
            require(inventory(framework_dir / (name+'.xcframework') / ident / 'Headers') == expected_headers[sid]
                    and expected_headers[sid], 'Final public headers changed: '+name)
    licenses = receipt.get('licenses', {})
    require(set(licenses) == {s['id'] for s in lock['sources']}, 'Missing source license provenance')
    license_files = set()
    for src in lock['sources']:
        expected = {'licenses/'+src['id']+'/'+name for name in src['license_paths']}
        require(expected and set(licenses[src['id']]) == expected, 'Incomplete license files: '+src['id'])
        for name, value in licenses[src['id']].items():
            require(actual.get(name) == value and value['bytes'] > 0, 'License payload changed')
        license_files.update(expected)
    require({name for name in actual if name.startswith('licenses/')} == license_files,
            'Unexpected license payload')
    frameworks = {name: check_framework(root, name, lock,
                                        require_headers=name not in HEADERLESS_FRAMEWORKS)
                  for name in lock['frameworks']}
    support = check_support(root / 'Resources/SharedSupport/SharedSupport.zip', lock, lock_sha)
    return {'status': 'PASS', 'scope': 'STATIC_AND_LINK_EVIDENCE_NOT_DEVICE_ACCEPTANCE', 'frameworks': frameworks, 'shared_support': support, 'lock_sha256': lock_sha, 'recipe_sha256': recipe_digest()}
