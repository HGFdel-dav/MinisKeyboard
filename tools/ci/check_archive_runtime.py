#!/usr/bin/env python3
"""Fail closed on mislabeled SDKs and unresolved strong self binds in an IPA source archive.

Only reads final arm64 iOS executables from the current Xcode chained-fixup
profile. Unknown formats must be investigated, not treated as passing. This
is a static archive gate, not a dyld simulation or device test.
"""
from __future__ import annotations

import argparse
import mmap
import plistlib
import re
import struct
import uuid
from pathlib import Path
import json


class InvalidImage(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise InvalidImage(reason)


def unpack(bits, data, offset):
    size = struct.calcsize(bits)
    need(0 <= offset <= len(data) - size, 'truncated Mach-O data')
    return struct.unpack_from(bits, data, offset)


def region(data, offset, size):
    need(0 <= offset <= len(data) and 0 < size <= len(data) - offset,
         'invalid Mach-O linkedit range')
    return data[offset:offset + size]


def string(data, offset):
    need(0 <= offset < len(data), 'invalid linkedit string offset')
    end = data.find(b'\0', offset, offset + 4096)
    need(end > offset, 'missing or overlong Mach-O symbol')
    return data[offset:end].decode(), end + 1


def leb(data, offset):
    value = 0
    for shift in range(0, 64, 7):
        need(offset < len(data), 'truncated export trie ULEB128')
        byte = data[offset]
        offset += 1
        need(shift < 63 or byte <= 1, 'invalid export trie ULEB128')
        value |= (byte & 0x7f) << shift
        if byte < 0x80:
            return value, offset
    raise InvalidImage('overlong export trie ULEB128')


def exports_from(trie):
    # An export trie can share subtrees; check cycles on the active path, not
    # globally. Bound depth and expansion independent of file size.
    exports = set()
    seen_nodes = 0
    def visit(node, prefix, ancestors):
        nonlocal seen_nodes
        seen_nodes += 1
        need(seen_nodes <= 500000 and len(prefix) <= 4096 and
             len(ancestors) < 128 and node not in ancestors, 'invalid export trie graph')
        end_len, start = leb(trie, node)
        children_at = start + end_len
        need(children_at < len(trie), 'truncated export trie node')
        if end_len:
            flags, p = leb(trie, start)
            if flags & 8:  # re-exports are not definitions in this executable
                _, p = leb(trie, p)
                nul = trie.find(b'\0', p, children_at)
                need(nul >= p, 'invalid re-export terminal')
                p = nul + 1
            else:
                _, p = leb(trie, p)
                if flags & 16:
                    _, p = leb(trie, p)  # resolver
                need(prefix and prefix not in exports, 'invalid duplicate/empty export')
                exports.add(prefix)
            need(p == children_at, 'invalid export payload')
        child_count = trie[children_at]
        p = children_at + 1
        for _ in range(child_count):
            label, p = string(trie, p)
            child, p = leb(trie, p)
            visit(child, prefix + label, ancestors | {node})
    visit(0, '', set())
    return exports


def imports_from(fix):
    version, starts, imports, names, count, fmt, compression = unpack('<7I', fix, 0)
    widths = {1: 4, 2: 8, 3: 16}
    need(version == 0 and compression == 0 and fmt in widths,
         'unsupported chained-fixup format (no static pass)')
    width = widths[fmt]
    need(28 <= starts < imports <= names <= len(fix) and
         count <= 250000 and imports + count * width <= names,
         'invalid chained-fixup table')
    strong_self = set()
    weak_self = set()
    for i in range(count):
        at = imports + i * width
        if fmt == 3:
            (bits,) = unpack('<Q', fix, at)
            ordinal, weak, offset = bits & 0xffff, bool(bits & 0x10000), bits >> 32
        else:
            (bits,) = unpack('<I', fix, at)
            ordinal, weak, offset = bits & 0xff, bool(bits & 0x100), bits >> 9
        symbol, _ = string(fix, names + offset)
        if ordinal == 0:  # BIND_SPECIAL_DYLIB_SELF
            (weak_self if weak else strong_self).add(symbol)
    return count, strong_self, weak_self


def inspect(image):
    need(image.is_file() and not image.is_symlink() and
         32 <= image.stat().st_size <= 256 * 1024 * 1024, 'missing or invalid executable')
    with image.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        magic, cpu, subtype, kind, count, nbytes, _, _ = unpack('<8I', data, 0)
        need((magic, cpu, subtype & 0xffffff, kind) == (0xfeedfacf, 0x100000c, 0, 2),
             'expected a thin arm64 iOS executable')
        end = 32 + nbytes
        need(32 <= end <= len(data) and 0 < count <= nbytes // 8, 'invalid load commands')
        command_ranges = {}
        checked = {0x1b, 0x32, 0x80000033, 0x80000034}
        o = 32
        for _ in range(count):
            cmd, size = unpack('<2I', data, o)
            need(size >= 8 and size % 8 == 0 and o + size <= end, 'invalid load command')
            if cmd in checked:
                need(cmd not in command_ranges, 'duplicate load command')
                command_ranges[cmd] = (o, size)
            o += size
        need(o == end and set(command_ranges) == checked,
             'missing chained imports, export trie, UUID or SDK version; cannot attest')
        uuid_offset, size = command_ranges[0x1b]
        need(size == 24, 'bad UUID load command')
        image_uuid = str(uuid.UUID(bytes=data[uuid_offset+8:uuid_offset+24]))
        at, size = command_ranges[0x32]
        need(size >= 24, 'bad SDK load command')
        os_platform, minimum, sdk, tools = unpack('<4I', data, at + 8)
        need(size == 24 + tools * 8, 'bad SDK tool list')
        def payload(cmd):
            at, size = command_ranges[cmd]
            need(size == 16, 'bad chained linkedit load command')
            offset, payload_size = unpack('<2I', data, at + 8)
            need(offset >= end and payload_size < 16 * 1024 * 1024, 'bad linkedit range')
            return region(data, offset, payload_size)
        count, strong, weak = imports_from(payload(0x80000034))
        exports = exports_from(payload(0x80000033))
    return {'uuid': image_uuid, 'platform': os_platform, 'minimum': minimum, 'sdk': sdk,
            'imports': count, 'strong_self_imports': len(strong), 'weak_self_imports': len(weak),
            'exports': len(exports), 'missing_strong_self_exports': sorted(strong - exports)}

TARGETS = (
    ('.', 'Hamster', '', 'MinisKeyboard', None),
    ('PlugIns/HamsterKeyboard.appex', 'HamsterKeyboard', '.keyboard', 'MinisKeyboard',
     'HamsterKeyboard.HamsterKeyboardInputViewController'),
    ('PlugIns/SbxlmKeyboard.appex', 'SbxlmKeyboard', '.sbxlm', 'MinisKeyboardBackup',
     'SbxlmKeyboard.KeyboardViewController'),
)
LOCALES = ('en', 'zh', 'zh-Hans', 'zh-Hant', 'zh-HK')
EXPECTED_MIN = (15 << 16)
EXPECTED_SDK = EXPECTED_MIN | (5 << 8)
APP_ID = 'com.niubiprass.miniskeyboard'


def version(number):
    return f'{number >> 16}.{(number >> 8) & 255}.{number & 255}'


def read_plist(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size < 1024 * 1024,
         f'invalid bundle property list: {path.name}')
    with path.open('rb') as fp:
        value = plistlib.load(fp)
    need(isinstance(value, dict), f'invalid bundle property list: {path.name}')
    return value


def verify(archive, expected_build):
    app = archive / 'Products' / 'Applications' / 'Hamster.app'
    report = {'status': 'FAIL', 'scope': 'STATIC_ARCHIVE_ONLY_NOT_DEVICE',
              'sdk_required': '15.5', 'build_required': expected_build,
              'targets': {}, 'errors': []}
    errors = report['errors']
    for relative, exe, suffix, name, principal in TARGETS:
        bundle = app / relative
        info = report['targets'][exe] = {}
        try:
            need(bundle.is_dir() and not bundle.is_symlink() and
                 bundle.resolve().is_relative_to(archive.resolve()), 'invalid bundle path')
            p = read_plist(bundle / 'Info.plist')
            for key, expected in (('CFBundleIdentifier', APP_ID + suffix),
                                  ('CFBundleExecutable', exe), ('CFBundleDisplayName', name),
                                  ('CFBundleVersion', expected_build), ('MinimumOSVersion', '15.0'),
                                  ('DTSDKName', 'iphoneos15.5')):
                if p.get(key) != expected:
                    errors.append(f'{exe}: {key}={p.get(key)!r}, expected {expected!r}')
            if principal:
                expected = p.get('NSExtension', {})
                if (expected.get('NSExtensionPointIdentifier') != 'com.apple.keyboard-service' or
                    expected.get('NSExtensionPrincipalClass') != principal or
                    expected.get('NSExtensionAttributes', {}).get('RequestsOpenAccess') is not True):
                    errors.append(f'{exe}: keyboard registration changed')
            for loc in LOCALES:
                localized = bundle / (loc + '.lproj') / 'InfoPlist.strings'
                try:
                    shown = read_plist(localized).get('CFBundleDisplayName')
                    if shown != name:
                        errors.append(f'{exe}: {loc} displays {shown!r}, expected {name!r}')
                except (ValueError, OSError) as error:
                    errors.append(f'{exe}: invalid {loc} display name: {error}')
            info.update(inspect(bundle / exe))
            if (info['platform'], info['minimum'], info['sdk']) != (2, EXPECTED_MIN, EXPECTED_SDK):
                errors.append(f"{exe}: Mach-O platform {info['platform']}, "
                              f"SDK {version(info['sdk'])}, minimum {version(info['minimum'])}; "
                              'require iPhoneOS SDK 15.5, minimum 15.0')
            missing = info['missing_strong_self_exports']
            if missing:
                errors.append(f'{exe}: {len(missing)} required internal symbols are not exported '
                              f'(e.g. {missing[0]})')
        except (ValueError, OSError, RecursionError, AttributeError, TypeError) as error:
            errors.append(f'{exe}: cannot attest: {error}')
    for filename in ('SharedSupport.zip', 'rime-ice.zip'):
        p = app / 'SharedSupport' / filename
        if not p.is_file() or p.is_symlink() or not p.stat().st_size:
            errors.append(f'missing bundled resource: {filename}')
    if not errors:
        report['status'] = 'STATIC_ARCHIVE_GATE_PASS'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--expected-build', required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[1-9][0-9]*', args.expected_build):
        parser.error('expected a positive decimal build number')
    report = verify(args.archive, args.expected_build)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    if report['errors']:
        print('\n'.join(report['errors']))
        return 2
    print(report['status'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
