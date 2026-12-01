#!/usr/bin/env python3
"""Synthetic Mach-O + fake Apple tools, exercising unpatched production validators."""
import copy
import json
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'build-dependencies'))
from dependencies import Failure, load_lock
from framework_assembly import FrameworkAssembly, FRAMEWORKS, SLICES, SIM
from artifacts import archive_name


def archive(arch, platform, symbols=(), sdk=0x000f0500, minimum=0x000f0000):
    strings = b'\0'
    entries = b''
    for symbol in symbols:
        entries += struct.pack('<IBBHQ', len(strings), 15, 1, 0, 0)
        strings += symbol.encode() + b'\0'
    obj = struct.pack('<8I', 0xfeedfacf,
                      0x100000c if arch == 'arm64' else 0x1000007,
                      0, 1, 2, 48, 0, 0)
    obj += struct.pack('<6I', 0x32, 24, platform, minimum, sdk, 0)
    obj += struct.pack('<6I', 2, 24, 80, len(symbols), 80 + len(entries), len(strings))
    obj += entries + strings
    header = ('%-16s%-12s%-6s%-6s%-8s%-10d`\n' %
              ('test.o/', '0', '0', '0', '100644', len(obj))).encode()
    return b'!<arch>\n' + header + obj + (b'\n' if len(obj) % 2 else b'')


def fat(a, b):
    start = 48
    return (struct.pack('>II', 0xcafebabe, 2)
            + struct.pack('>5I', 0x100000c, 0, start, len(a), 0)
            + struct.pack('>5I', 0x1000007, 0, start + len(a), len(b), 0)
            + a + b)


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lock = load_lock()
        self.tc = dict(self.lock['toolchain'], status='PASS')
        self.api = {'status': 'PASS', 'engines': {
            n: {'status': 'PASS'} for n in self.lock['engines']}}
        self.inputs = {}
        for sid, (_, arch, plat) in SLICES.items():
            self.inputs[sid] = {}
            for name in FRAMEWORKS:
                base = self.root / 'inputs' / sid / name
                (base / 'include').mkdir(parents=True)
                (base / 'include' / 'public.h').write_text('/* synthetic header */\n')
                symbols = (['_' + s for s in self.lock['abi_contract']['required_c_symbols']]
                           + ['_' + s for s in self.lock['abi_contract']['required_module_symbols']])
                lib = base / archive_name(name)
                lib.write_bytes(archive(arch, plat, symbols))
                self.inputs[sid][name] = {'library': lib, 'headers': base / 'include'}
        self.calls = []
        self.fail_at = None
        self.damage = None

    def builder(self, name='work'):
        return FrameworkAssembly(self.lock, self.root / name, self.tc, self.api, self.runner)

    def runner(self, argv, **kwargs):
        self.calls.append(argv)
        self.assertTrue(kwargs['capture_output'])
        self.assertTrue(kwargs['text'])
        self.assertNotIn('CFLAGS', kwargs['env'])
        if self.fail_at == len(self.calls):
            return subprocess.CompletedProcess(argv, 23, 'synthetic stdout', 'synthetic failure')
        out = ''
        if argv == ['xcodebuild', '-version']:
            out = 'Xcode 13.4.1\nBuild version 13F100\n'
            if self.damage == 'xcode': out = 'Xcode 99\nBuild version nope'
        elif '--show-sdk-version' in argv:
            out = '16.0' if self.damage == 'sdk' else '15.5'
        elif argv[:3] == ['xcrun', 'lipo', '-create']:
            dest = Path(argv[-1])
            dest.write_bytes(fat(Path(argv[3]).read_bytes(), Path(argv[4]).read_bytes()))
            if self.damage == 'lipo': dest.write_bytes(b'bad fat')
        elif argv[:2] == ['xcodebuild', '-create-xcframework']:
            xc = Path(argv[-1]); xc.mkdir(parents=True)
            slices = []
            for i, (ident, arches) in enumerate((('ios-arm64', ['arm64']),
                                                (SIM, ['arm64', 'x86_64']))):
                lib, hdr = Path(argv[3 + i * 4]), Path(argv[5 + i * 4])
                dst = xc / ident; dst.mkdir()
                shutil.copyfile(lib, dst / lib.name)
                shutil.copytree(hdr, dst / 'Headers')
                item = {'LibraryIdentifier': ident, 'LibraryPath': lib.name,
                        'HeadersPath': 'Headers', 'SupportedPlatform': 'ios',
                        'SupportedArchitectures': arches}
                if i: item['SupportedPlatformVariant'] = 'simulator'
                slices.append(item)
            if self.damage == 'info': slices[1]['SupportedPlatformVariant'] = 'macabi'
            if self.damage == 'headerspath': slices[0]['HeadersPath'] = '../escape'
            if self.damage == 'headers': (xc/'ios-arm64'/'Headers'/'public.h').write_text('changed')
            if self.damage == 'extra': (xc / 'unexpected').write_text('unexpected')
            if self.damage == 'symlink': (xc / 'linked').symlink_to(self.root)
            if self.damage == 'archive': (xc/'ios-arm64'/Path(argv[3]).name).write_bytes(b'bad')
            with (xc/'Info.plist').open('wb') as stream:
                plistlib.dump({'XCFrameworkFormatVersion': '1.0', 'AvailableLibraries': slices}, stream)
        else:
            self.fail('Unexpected subprocess: ' + repr(argv))
        return subprocess.CompletedProcess(argv, 0, out, '')

    def run_fake(self, builder=None):
        with patch('framework_assembly.platform.system', return_value='Darwin'):
            return (builder or self.builder()).run(self.inputs)

    def test_production_flow_12_frameworks_and_original_verifier(self):
        b = self.builder(); report = self.run_fake(b)
        self.assertEqual(report['status'], 'XCFRAMEWORKS_STATICALLY_VERIFIED_ONLY')
        self.assertFalse(report['complete_rime_build'])
        self.assertEqual(report['link_smoke'], 'NOT_RUN')
        self.assertEqual(len(report['frameworks']), 12)
        self.assertEqual(len(self.calls), 27)
        self.assertEqual(len([c for c in self.calls if c[:3] == ['xcrun','lipo','-create']]), 12)
        for c in self.calls:
            if '-create-xcframework' in c:
                self.assertEqual(c.count('-library'), 2)
                self.assertEqual(c.count('-headers'), 2)
            if c[:3] == ['xcrun','lipo','-create']:
                self.assertIn('ios-arm64-simulator', c[3])
                self.assertIn('ios-x86_64-simulator', c[4])
        for name, data in report['frameworks'].items():
            self.assertIn('ios-arm64/Headers/public.h', data['files'])
            self.assertEqual(data['slices'][SIM]['objects_per_arch'], {'arm64': 1, 'x86_64': 1})
        self.assertEqual(json.loads((b.work/'assembly-manifest.json').read_text()), report)
        self.assertEqual(len(list(b.work.glob('command-*.stdout.log'))), 27)
        self.assertEqual(len(list(b.work.glob('command-*.stderr.log'))), 27)

    def test_each_subcommand_failure_stops_and_keeps_failure_logs(self):
        for n in range(1, 28):
            with self.subTest(command=n):
                self.calls = []; self.fail_at = n
                b = self.builder('failure-%d' % n)
                with self.assertRaises(Failure): self.run_fake(b)
                report = json.loads((b.work/'assembly-manifest.json').read_text())
                self.assertEqual(report['status'], 'FAIL')
                self.assertFalse(report['complete_rime_build'])
                self.assertEqual(len(self.calls), n)
                log = json.loads((b.work/'commands.json').read_text())
                self.assertEqual(log[-1]['status'], 'FAIL')
                self.assertEqual(log[-1]['returncode'], 23)
                self.assertEqual((b.work/('command-%03d.stderr.log' % n)).read_text(), 'synthetic failure')

    def test_output_validation_damage_and_toolchain_drift(self):
        for damage in ('xcode', 'sdk', 'lipo', 'info', 'headerspath',
                       'headers', 'extra', 'symlink', 'archive'):
            with self.subTest(damage=damage):
                self.calls = []; self.damage = damage
                b = self.builder('damage-' + damage)
                with self.assertRaises(Failure): self.run_fake(b)
                self.assertEqual(json.loads((b.work/'assembly-manifest.json').read_text())['status'], 'FAIL')
                self.assertLessEqual(len(self.calls), 5)

    def test_linux_rejected_without_commands_or_output(self):
        b = self.builder()
        with patch('framework_assembly.platform.system', return_value='Linux'):
            with self.assertRaises(Failure): b.run(self.inputs)
        self.assertFalse(b.work.exists()); self.assertEqual(self.calls, [])

    def test_abi_blocked_in_either_engine(self):
        for name in self.api['engines']:
            self.api['engines'][name]['status'] = 'BLOCKED'
            with self.assertRaises(Failure): self.run_fake()
            self.api['engines'][name]['status'] = 'PASS'
        self.assertEqual(self.calls, []); self.assertFalse((self.root/'work').exists())

    def test_changed_lock_and_receipt_rejected(self):
        self.lock['toolchain']['iphoneos_sdk'] = '16.0'
        with self.assertRaises(Failure): self.run_fake()
        self.lock = load_lock(); self.tc['xcode_build'] = 'wrong'
        with self.assertRaises(Failure): self.run_fake()
        self.assertEqual(self.calls, [])

    def test_missing_slice_library_header_or_engine_exports(self):
        original = copy.deepcopy(self.inputs)
        bad_cases = []
        missing_slice = copy.deepcopy(original); missing_slice.pop('ios-arm64')
        bad_cases.append(missing_slice)
        missing_lib = copy.deepcopy(original); missing_lib['ios-arm64'].pop('librime')
        bad_cases.append(missing_lib)
        missing_header = copy.deepcopy(original)
        missing_header['ios-arm64']['librime']['headers'] = self.root/'absent'
        bad_cases.append(missing_header)
        for inputs in bad_cases:
            self.inputs = inputs
            with self.assertRaises(Failure): self.run_fake()
        self.inputs = original
        lib = self.inputs['ios-arm64']['librime-sbxlm']['library']
        lib.write_bytes(archive('arm64', 2))
        with self.assertRaises(Failure): self.run_fake()
        self.assertEqual(self.calls, [])

    def test_wrong_platform_arch_sdk_minimum_and_forbidden_export(self):
        lib = self.inputs['ios-arm64']['librime']['library']
        for data in (archive('arm64', 7), archive('x86_64', 2),
                     archive('arm64', 2, sdk=0x100000),
                     archive('arm64', 2, minimum=0xe0000),
                     b'!<arch>\nnot an object'):
            lib.write_bytes(data)
            with self.assertRaises(Failure): self.run_fake()
        symbols = (['_' + s for s in self.lock['abi_contract']['required_c_symbols']]
                   + ['_' + s for s in self.lock['abi_contract']['required_module_symbols']]
                   + ['_RimeReplaceInput'])
        lib.write_bytes(archive('arm64', 2, symbols))
        with self.assertRaises(Failure): self.run_fake()
        self.assertEqual(self.calls, [])

    def test_simulator_headers_must_match(self):
        (self.inputs['ios-x86_64-simulator']['librime']['headers']/'public.h').write_text('different')
        with self.assertRaises(Failure): self.run_fake()
        self.assertEqual(self.calls, [])

    def test_existing_output_is_untouched(self):
        b = self.builder(); b.work.mkdir(); (b.work/'keep').write_text('keep')
        with self.assertRaises(Failure): self.run_fake(b)
        self.assertEqual((b.work/'keep').read_text(), 'keep'); self.assertEqual(self.calls, [])

    def test_path_traversal_symlink_and_overlap(self):
        with self.assertRaises(Failure):
            FrameworkAssembly(self.lock, self.root/'..'/'escape', self.tc, self.api, self.runner)
        alias = self.root/'alias'; alias.symlink_to(self.root/'inputs', target_is_directory=True)
        self.inputs['ios-arm64']['librime']['headers'] = alias/'ios-arm64'/'librime'/'include'
        with self.assertRaises(Failure): self.run_fake()
        self.inputs['ios-arm64']['librime']['headers'] = self.root/'inputs'
        with self.assertRaises(Failure): self.run_fake(self.builder('inputs/new-output'))
        self.assertEqual(self.calls, [])

    def test_case_colliding_headers_rejected(self):
        hdr = self.inputs['ios-arm64']['librime']['headers']
        (hdr/'Public.h').write_text('collision')
        with self.assertRaises(Failure): self.run_fake()
        self.assertEqual(self.calls, [])

    def test_fat_members_must_be_archives_not_bare_objects(self):
        from framework_assembly import check_archive
        path = self.root/'bare-fat.a'
        def object_only(data):
            size = int(data[56:66])
            return data[68:68 + size]
        path.write_bytes(fat(object_only(archive('arm64', 7)),
                             object_only(archive('x86_64', 7))))
        with self.assertRaisesRegex(Failure, 'not a static archive'):
            check_archive(path, {'arm64', 'x86_64'}, 7, self.lock, 'boost_atomic', fat=True)

    def test_runner_exception_marks_failure(self):
        b = self.builder()
        b.runner = lambda *a, **k: (_ for _ in ()).throw(OSError('synthetic spawn error'))
        with self.assertRaises(OSError): self.run_fake(b)
        self.assertEqual(json.loads((b.work/'commands.json').read_text())[-1]['status'], 'FAIL')
        self.assertEqual(json.loads((b.work/'assembly-manifest.json').read_text())['status'], 'FAIL')


if __name__ == '__main__':
    unittest.main(verbosity=2)
