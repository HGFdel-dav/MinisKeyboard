#!/usr/bin/env python3
"""Check localized display names, their Xcode group wiring, and bundle IDs."""
import plistlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PBXPROJ = ROOT / "Hamster.xcodeproj/project.pbxproj"
LOCALES = ("en", "zh", "zh-Hans", "zh-Hant", "zh-HK")
DISPLAY_NAMES = {
    "Resources": "MinisKeyboard",
    "HamsterKeyboard": "MinisKeyboard",
    "SbxlmKeyboard": "MinisKeyboardBackup",
}
BUNDLE_IDS = {
    "Hamster": "com.niubiprass.miniskeyboard",
    "HamsterKeyboard": "com.niubiprass.miniskeyboard.keyboard",
    "SbxlmKeyboard": "com.niubiprass.miniskeyboard.sbxlm",
}
ID = r"[0-9A-Fa-f]{24}"
QUOTED = r'"(?:\\.|[^"\\])*"'
TOKEN = rf'(?:{QUOTED}|[^"\s=;]+)'


def without_comments(text):
    return re.sub(rf"({QUOTED})|/\*.*?\*/|//[^\r\n]*", lambda m: m[1] or " ", text, flags=re.S)


def section(pbx, kind):
    body = pbx.split(f"/* Begin {kind} section */", 1)[1]
    return without_comments(body.split(f"/* End {kind} section */", 1)[0])


def field(body, name):
    match = re.search(rf"(?:^|[;{{])\s*{re.escape(name)}\s*=\s*([^;]+);", body)
    return match[1].strip().strip('"') if match else None


def objects(pbx, kind):
    # Split at Xcode object declarations, not at nested buildSettings braces.
    parts = re.split(rf"(?m)^[ \t]*({ID})\s*=\s*{{", section(pbx, kind))
    return {ref: body for ref, body in zip(parts[1::2], parts[2::2]) if field(body, "isa") == kind}


def refs(body, name="children"):
    return re.findall(rf"\b{ID}\b", field(body, name) or "")


class DisplayNamesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pbx = PBXPROJ.read_text(encoding="utf-8")

    def test_display_names(self):
        for directory, expected in DISPLAY_NAMES.items():
            for locale in LOCALES:
                path = f"{directory}/{locale}.lproj/InfoPlist.strings"
                with self.subTest(path=path):
                    text = without_comments((ROOT / path).read_text(encoding="utf-8-sig"))
                    assignments = re.findall(rf"(?:^|;)\s*({TOKEN})\s*=\s*({TOKEN})\s*(?=;)", text)
                    values = [value for key, value in assignments if key.strip('"') == "CFBundleDisplayName"]
                    self.assertEqual(values, [f'"{expected}"'])

    def test_pbx_group_references(self):
        groups = objects(self.pbx, "PBXGroup")
        variants = objects(self.pbx, "PBXVariantGroup")
        files = objects(self.pbx, "PBXFileReference")
        root = field(section(self.pbx, "PBXProject"), "mainGroup")
        top_groups = [groups[ref] for ref in refs(groups[root]) if ref in groups]
        for directory in DISPLAY_NAMES:
            with self.subTest(directory=directory):
                parents = [group for group in top_groups if field(group, "path") == directory]
                self.assertEqual(len(parents), 1)
                self.assertEqual(field(parents[0], "sourceTree"), "<group>")
                localized = [variants[ref] for ref in refs(parents[0]) if ref in variants
                             and field(variants[ref], "name") == "InfoPlist.strings"]
                self.assertEqual(len(localized), 1)
                variant = localized[0]
                self.assertEqual(field(variant, "sourceTree"), "<group>")
                paths = {Path(directory, field(variant, "path") or "", field(files[ref], "path") or "").as_posix()
                         for ref in refs(variant) if ref in files and field(files[ref], "sourceTree") == "<group>"}
                for locale in LOCALES:
                    self.assertIn(f"{directory}/{locale}.lproj/InfoPlist.strings", paths)

    def test_bundle_identifiers(self):
        targets = {field(body, "name"): body for body in objects(self.pbx, "PBXNativeTarget").values()}
        lists = objects(self.pbx, "XCConfigurationList")
        configs = objects(self.pbx, "XCBuildConfiguration")
        for target, expected in BUNDLE_IDS.items():
            with self.subTest(target=target):
                config_list = lists[field(targets[target], "buildConfigurationList")]
                bodies = [configs[ref] for ref in refs(config_list, "buildConfigurations")]
                ids = {field(body, "name"): field(body, "PRODUCT_BUNDLE_IDENTIFIER") for body in bodies}
                for name in ("Debug", "Release"):
                    self.assertEqual(ids.get(name), expected, name)
                info = plistlib.loads((ROOT / target / "Info.plist").read_bytes())
                self.assertIn(info.get("CFBundleIdentifier"), (None, "$(PRODUCT_BUNDLE_IDENTIFIER)", expected))


if __name__ == "__main__":
    unittest.main()
