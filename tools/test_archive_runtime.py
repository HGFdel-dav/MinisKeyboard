"""Offline regression fixtures for the finished archive gate, not native binaries."""
import copy
import tempfile
import plistlib
import struct
import unittest
from pathlib import Path
from ci import check_archive_runtime as gate

MISSING = '__ZNK14MLKITx_strings8ByteSink9GetTypeIdEv'
PRESENT = '_exported_here'


def trie(child=PRESENT):
    label = child.encode() + b'\0'
    return b'\0\1' + label + bytes([3 + len(label)]) + b'\2\0\1\0'


def image(sdk=gate.EXPECTED_SDK, bind=MISSING, ordinal=1, weak=False,
          fmt=3, arm=0x100000c, exports=None, chain=True):
    width = {1: 4, 2: 8, 3: 16}[fmt]
    fixup = struct.pack('<7I', 0, 28, 32, 32 + width, 1, fmt, 0) + bytes(4)
    if fmt == 3:
        bind_entry = struct.pack('<QQ', ordinal | (int(weak) << 16), 0)
    else:
        bind_entry = struct.pack('<I', ordinal | (int(weak) << 8)) + bytes(width - 4)
    fixup += bind_entry + bind.encode() + b'\0'
    exports = trie() if exports is None else exports
    cmds = [struct.pack('<2I16s', 0x1b, 24, bytes(range(16))),
            struct.pack('<6I', 0x32, 24, 2, gate.EXPECTED_MIN, sdk, 0)]
    end = 32 + sum(map(len, cmds)) + 16 + 16 * chain
    cmds.append(struct.pack('<4I', 0x80000033, 16, end, len(exports)))
    if chain:
        cmds.append(struct.pack('<4I', 0x80000034, 16, end + len(exports), len(fixup)))
    header = struct.pack('<8I', 0xfeedfacf, arm, 0, 2, len(cmds),
                         sum(map(len, cmds)), 0, 0)
    return header + b''.join(cmds) + exports + fixup


class FinishedArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / 'Test.xcarchive'
        self.app = self.archive / 'Products/Applications/Hamster.app'
        for relative, exe, suffix, name, principal in gate.TARGETS:
            root = self.app / relative
            root.mkdir(parents=True)
            (root / exe).write_bytes(image())
            info = {'CFBundleIdentifier': gate.APP_ID + suffix, 'CFBundleExecutable': exe,
                    'CFBundleDisplayName': name, 'CFBundleVersion': '4',
                    'MinimumOSVersion': '15.0', 'DTSDKName': 'iphoneos15.5'}
            if principal:
                info['NSExtension'] = {'NSExtensionPointIdentifier': 'com.apple.keyboard-service',
                                       'NSExtensionPrincipalClass': principal,
                                       'NSExtensionAttributes': {'RequestsOpenAccess': True}}
            self.write(root / 'Info.plist', info)
            for lang in gate.LOCALES:
                self.write(root / (lang + '.lproj/InfoPlist.strings'), {'CFBundleDisplayName': name})
        resources = self.app / 'SharedSupport'
        resources.mkdir()
        for name in ('SharedSupport.zip', 'rime-ice.zip'):
            (resources / name).write_bytes(b'existence fixture')
        self.extension = self.app / gate.TARGETS[1][0]
        self.bin = self.extension / 'HamsterKeyboard'

    def write(self, file, value):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(plistlib.dumps(value, fmt=plistlib.FMT_BINARY))

    def verify(self):
        return gate.verify(self.archive, '4')

    def test_complete_archive_is_static_only(self):
        report = self.verify()
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['status'], 'STATIC_ARCHIVE_GATE_PASS')
        self.assertEqual(report['scope'], 'STATIC_ARCHIVE_ONLY_NOT_DEVICE')
        self.assertEqual(set(report['targets']), {'Hamster', 'HamsterKeyboard', 'SbxlmKeyboard'})

    def test_crashing_symbol_must_not_be_a_missing_strong_self_bind(self):
        for fmt in (1, 2, 3):
            with self.subTest(fmt=fmt):
                self.bin.write_bytes(image(ordinal=0, fmt=fmt))
                report = self.verify()
                self.assertEqual(report['status'], 'FAIL')
                self.assertEqual(report['targets']['HamsterKeyboard']['missing_strong_self_exports'], [MISSING])
                self.bin.write_bytes(image(ordinal=0, fmt=fmt, bind=PRESENT))
                self.assertEqual(self.verify()['status'], 'STATIC_ARCHIVE_GATE_PASS')

    def test_missing_weak_is_not_required(self):
        self.bin.write_bytes(image(ordinal=0, weak=True))
        self.assertEqual(self.verify()['status'], 'STATIC_ARCHIVE_GATE_PASS')
        self.assertEqual(self.verify()['targets']['HamsterKeyboard']['weak_self_imports'], 1)

    def test_macho_sdk_mismatch_cannot_be_hidden_by_plist(self):
        self.bin.write_bytes(image(sdk=(18 << 16) | (5 << 8)))
        self.assertTrue(any('SDK 18.5.0' in e for e in self.verify()['errors']))

    def test_bundle_sdk_mismatch_even_if_macho_matches(self):
        p = self.extension / 'Info.plist'
        info = plistlib.loads(p.read_bytes())
        info['DTSDKName'] = 'iphoneos18.5'
        self.write(p, info)
        self.assertTrue(any('DTSDKName' in e for e in self.verify()['errors']))

    def test_old_name_is_detected_in_compiled_locale(self):
        self.write(self.extension / 'zh-Hans.lproj/InfoPlist.strings', {'CFBundleDisplayName': '仓输入法'})
        self.assertTrue(any('仓输入法' in e for e in self.verify()['errors']))

    def test_unknown_or_truncated_macho_fails_closed(self):
        for malformed in (image(chain=False), image(arm=0x1000007), image()[:-3],
                          image(exports=b'\0\1x\0\0')):
            self.bin.write_bytes(malformed)
            self.assertTrue(any('cannot attest' in e for e in self.verify()['errors']))


if __name__ == '__main__':
    unittest.main()
