#!/usr/bin/env python3
"""Static-only validation for the private MinisKeyboard candidate.

This intentionally does not build, sign, upload, install, or contact a device.
"""
from __future__ import annotations

import hashlib
import json
import plistlib
import re
import shutil
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT.parent / "upstream-hamster"
REPORT = ROOT / "LOCAL-CHECK.json"

IDENTITY = "com.niubiprass.miniskeyboard"
GROUP = "group.com.niubiprass.miniskeyboard"
ICLOUD = "iCloud.com.niubiprass.miniskeyboard"
TEAM = "M4N6995A28"

errors: list[str] = []
checks: dict[str, object] = {}

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def must(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)

# Parse the files whose malformed XML would stop an Xcode build immediately.
plist_paths = [
    ROOT / "Hamster" / "Info.plist",
    ROOT / "Hamster" / "Hamster.entitlements",
    ROOT / "Hamster" / "HamsterDebug.entitlements",
    ROOT / "HamsterKeyboard" / "Info.plist",
    ROOT / "HamsterKeyboard" / "HamsterKeyboard.entitlements",
    ROOT / "SbxlmKeyboard" / "Info.plist",
    ROOT / "SbxlmKeyboard" / "SbxlmKeyboard.entitlements",
]
plist_ok = []
for path in plist_paths:
    try:
        with path.open("rb") as f:
            plistlib.load(f)
        plist_ok.append(str(path.relative_to(ROOT)))
    except Exception as exc:
        errors.append(f"plist invalid: {path.relative_to(ROOT)}: {exc}")
checks["plist_valid_count"] = len(plist_ok)
checks["plist_files"] = plist_ok

project = read(ROOT / "Hamster.xcodeproj" / "project.pbxproj")
constants = read(ROOT / "Packages" / "HamsterKit" / "Sources" / "Constants" / "HamsterConstants.swift")
all_text_paths = [
    p for p in ROOT.rglob("*")
    if (
        p.is_file() and ".git" not in p.parts and p != REPORT and "tools" not in p.parts
        and p.relative_to(ROOT).parts[0] not in {"Pods", "Hamster.xcworkspace", ".deps", ".build", "Frameworks"}
        and "rime-sbxlm-adaptation" not in p.parts
    )
]
all_text = []
for path in all_text_paths:
    try:
        all_text.append((path, path.read_text(encoding="utf-8")))
    except UnicodeDecodeError:
        pass
joined = "\n".join(text for _, text in all_text)

must("PRODUCT_BUNDLE_IDENTIFIER = com.niubiprass.miniskeyboard;" in project, "main bundle id missing")
must("PRODUCT_BUNDLE_IDENTIFIER = com.niubiprass.miniskeyboard.keyboard;" in project, "main keyboard bundle id missing")
must("PRODUCT_BUNDLE_IDENTIFIER = com.niubiprass.miniskeyboard.sbxlm;" in project, "backup keyboard bundle id missing")
must("IPHONEOS_DEPLOYMENT_TARGET = 15.0;" in project, "iOS 15 deployment target missing")
must("M4N6995A28" not in joined, "upstream development team remains")
must("dev.fuxiao.app" not in joined, "upstream bundle namespace remains")
must("group.dev.fuxiao" not in joined, "upstream app group remains")
must("iCloud.dev.fuxiao" not in joined, "upstream iCloud identifier remains")
must("hamster://" not in joined, "upstream URL scheme remains")
must(f'public static let appGroupName = "{GROUP}"' in constants, "Swift app group constant mismatch")
must(f'public static let iCloudID = "{ICLOUD}"' in constants, "Swift iCloud constant mismatch")
must(f'public static let keyboardBundleID = "{IDENTITY}.keyboard"' in constants, "Swift keyboard bundle constant mismatch")

# Check that all three target entitlements share one private App Group.
for path in [ROOT / "Hamster" / "Hamster.entitlements", ROOT / "Hamster" / "HamsterDebug.entitlements", ROOT / "HamsterKeyboard" / "HamsterKeyboard.entitlements", ROOT / "SbxlmKeyboard" / "SbxlmKeyboard.entitlements"]:
    text = read(path)
    must(GROUP in text, f"private app group missing: {path.relative_to(ROOT)}")

workflow = read(ROOT / ".github/workflows/ci.yml")
must("runs-on: macos-15" in workflow, "GitHub runner image is unsupported")
must("actions/checkout@v4" in workflow and "actions/upload-artifact@v4" in workflow, "GitHub Actions use retired action versions")
must(re.search(r"pod (?:_[0-9.]+_ )?install --deployment --no-repo-update", workflow), "CI does not resolve the locked CocoaPods workspace")
if 'python3 tools/ci/archive_fixed_sdk.py' in workflow:
    from ci.archive_fixed_sdk import archive_args
    archive_command = archive_args(Path('/tmp/MinisKeyboard.xcarchive'))
    workspace_index = archive_command.index('-workspace')
    must(archive_command[workspace_index + 1] == 'Hamster.xcworkspace',
         'CI archive does not use the Pods workspace')
else:
    must('-workspace Hamster.xcworkspace' in workflow,
         'CI archive does not use the Pods workspace')
must("macos-13" not in workflow and "upload-artifact@v3" not in workflow and "robinraju/release-downloader" not in workflow, "retired CI path remains")
required_frameworks = (
    "librime.xcframework", "librime-sbxlm.xcframework", "boost_atomic.xcframework",
    "boost_filesystem.xcframework", "boost_regex.xcframework", "boost_system.xcframework",
    "boost_locale.xcframework", "libglog.xcframework", "libleveldb.xcframework",
    "libmarisa.xcframework", "libopencc.xcframework", "libyaml-cpp.xcframework",
)
framework_root = ROOT / "Frameworks"
missing_frameworks = [name for name in required_frameworks if not (framework_root / name).is_dir()]
for name in missing_frameworks:
    errors.append(f"required Rime framework missing: Frameworks/{name}")
shared_support_zip = ROOT / "Resources/SharedSupport/SharedSupport.zip"
if not shared_support_zip.is_file() or shared_support_zip.stat().st_size == 0:
    errors.append("required Rime SharedSupport.zip missing")
checks["ci_workflow_modernized"] = True
checks["rime_frameworks_missing"] = missing_frameworks
checks["shared_support_ready"] = shared_support_zip.is_file() and shared_support_zip.stat().st_size > 0

# Compare against the untouched upstream. The exact allowlist below now includes
# the local feature-wiring stage; original identity-only evidence is preserved
# outside the project in local-checks-20261130/identity-before-features.json.
changed = []
if UPSTREAM.exists():
    candidates = set()
    for p in ROOT.rglob("*"):
        if (
            p.is_file() and ".git" not in p.parts and p != REPORT and "tools" not in p.parts
            and p.relative_to(ROOT).parts[0] not in {"Pods", "Hamster.xcworkspace", ".deps", ".build", "Frameworks"}
        and "rime-sbxlm-adaptation" not in p.parts
        ):
            rel = p.relative_to(ROOT)
            q = UPSTREAM / rel
            if q.exists() and sha(p) != sha(q):
                candidates.add(str(rel))
            elif not q.exists():
                candidates.add(str(rel))
    changed = sorted(candidates)
checks["changed_from_fixed_upstream"] = changed
allowed = {
    ".gitignore",
    ".github/workflows/ci.yml",
    "Podfile",
    "Podfile.lock",
    "docs/CHINESE-INK-LOCAL.md",
    "Packages/HamsterKeyboardKit/Sources/Resources/MinisInk/Google-MLKit-NOTICES.txt",
    "HamsterKeyboard/HamsterKeyboardInputViewController.swift",
    "HamsterKeyboard/MinisGoogleDigitalInkEngine.swift",
    "SbxlmKeyboard/KeyboardViewController.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisInkEngine.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisInkWorkPermit.swift",
    "Hamster.xcodeproj/project.pbxproj",
    "Hamster/Info.plist",
    "Hamster/Hamster.entitlements",
    "Hamster/HamsterDebug.entitlements",
    "HamsterKeyboard/HamsterKeyboard.entitlements",
    "SbxlmKeyboard/SbxlmKeyboard.entitlements",
    "Packages/HamsterKit/Sources/Constants/HamsterConstants.swift",
    "Packages/HamsterKeyboardKit/Sources/View/KeyboardToolbarView.swift",
    "HamsterKeyboard/Info.plist",
    "SbxlmKeyboard/Info.plist",
    "Packages/HamsterKeyboardKit/Sources/Controller/KeyboardInputViewController.swift",
    "Packages/HamsterKeyboardKit/Sources/RimeContext/RimeContext.swift",
    "Packages/HamsterKit/Sources/Extensions/FileManager+.swift",
    "Packages/HamsterKit/Sources/Extensions/RimeUserDataProtection.swift",
    "Packages/HamsterKit/Sources/Extensions/RimeUserDatabaseFiles.swift",
    "Packages/HamsterKit/Tests/Extensions/RimeUserDataProtectionTests.swift",
    "tools/check_word_database_native.py",
    "Packages/HamsteriOS/Sources/ViewModel/Backup/BackupViewModel.swift",
    "Packages/HamsteriOS/Sources/ViewModel/Finder/FinderViewModel.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisFeatureSession.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisInkOCRService.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatureHost.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisKeyboardFeatures.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisVoiceCaptureCoordinator.swift",
    "Packages/HamsterKeyboardKit/Sources/Features/MinisWebMicrophone.swift",
    "Packages/HamsterKeyboardKit/Sources/Resources/MinisVoice/minis-capture.js",
    "Packages/HamsterKeyboardKit/Sources/Resources/MinisVoice/MinisVoice-LICENSE.txt",
    "Packages/HamsteriOS/Sources/UILayer/Settings/MinisInputSetupViewController.swift",
    "Packages/HamsteriOS/Sources/UILayer/Settings/SettingsViewController.swift",
    "Resources/SharedSupport/rime-ice.zip",
    "resources/rime-ice-minimal-manifest.json",
    "STATUS.md",
}
import sys
sys.path.insert(0, str(ROOT / 'tools/build-dependencies'))
from dependencies import load_lock, digest as dependency_digest, source_api_check
from source_adaptation import engine_source
lock = load_lock()
adaptation_root = ROOT / lock['engines']['librime-sbxlm']['adaptation']['root']
adaptation_manifest = json.loads((adaptation_root / 'MIGRATION.json').read_text())
must(dependency_digest(adaptation_root / 'MIGRATION.json') ==
     lock['engines']['librime-sbxlm']['adaptation']['manifest_sha256'], 'Migrated source manifest drift')
for rel, entry in adaptation_manifest['files'].items():
    must(dependency_digest(adaptation_root / rel) == entry['sha256'], 'Migrated source payload drift: '+rel)
allowed.update(str((adaptation_root / rel).relative_to(ROOT))
               for rel in (*adaptation_manifest['files'], 'MIGRATION.json', 'sbxlm-on-1.18.patch'))
allowed.update({
    'resources/rime-dependency-lock.json', 'Packages/RimeKit/Package.swift',
    'Packages/RimeKit/Sources/C/rime_api.h', 'Packages/RimeKit/Sources/C/rime_levers_api.h',
    'Packages/RimeKit/Sources/C/rime_input_compat.h', 'Packages/RimeKit/Sources/ObjC/irime_api.m',
    'Packages/RimeKit/Sources/ObjC/rime_input_compat.c',
    'Packages/HamsterKeyboardKit/Sources/RimeContext/MinisRimeLifecycle.swift',
    'Packages/HamsterKeyboardKit/Sources/RimeContext/MinisRimeNotificationBridge.swift',
    'Packages/HamsterKit/Sources/Extensions/RimeDataTransaction.swift',
    'Packages/HamsteriOS/Sources/HamsterAppDependencyContainer.swift',
    'Packages/HamsterKeyboardKit/Sources/Configuration/Repositories/HamsterConfigurationRepositories.swift',
    'Packages/HamsteriOS/Sources/ViewModel/Settings/SettingsViewModel.swift',
    'Packages/HamsteriOS/Sources/ViewModel/InputSchema/InputSchemaViewModel.swift',
    'Packages/HamsteriOS/Sources/ViewModel/RIME/RimeViewModel.swift',
    'Hamster/Shortcuts/Actions/RimeDeployBackgroundIntent.swift',
    'Hamster/Shortcuts/Actions/RimeSyncIntent.swift',
    'Packages/RimeKit/INPUT_REPLACEMENT.md',
    'Packages/RimeKit/Sources/ObjC/include/irime_api.h',
    'Packages/RimeKit/Sources/Swift/Rime.swift',
    'Packages/RimeKit/Tests/RimeKitTests/RimeInputBoundaryTests.swift',
    'Packages/RimeKit/Tests/RimeKitTests/RimeKitTests.swift',
})
for item in changed:
    must(item in allowed, f"unexpected functional/source change: {item}")

# Verify CocoaPods resolution and generated extension link settings. This is
# dependency/configuration validation only; it does not compile any target.
lock_path = ROOT / "Podfile.lock"
manifest_path = ROOT / "Pods" / "Manifest.lock"
lock_text = read(lock_path) if lock_path.exists() else ""
manifest_text = read(manifest_path) if manifest_path.exists() else ""
lock_ok = bool(lock_text) and lock_text == manifest_text
must(lock_ok, "Podfile.lock and Pods/Manifest.lock missing or different")
for pin in (
    "MLKitDigitalInkRecognition (2.0.0)",
    "MLKitCommon (6.0.0)",
    "MLKitMDD (4.0.0)",
    "SSZipArchive (2.4.3)",
    "GoogleDataTransport (9.4.1)",
    "GoogleToolboxForMac/Logger (2.3.2)",
    "GoogleUtilities/Environment (7.13.3)",
    "GoogleUtilitiesComponents (1.1.0)",
    "GTMSessionFetcher/Core (1.7.2)",
    "nanopb (2.30910.0)",
    "PromisesObjC (2.4.1)",
    "Protobuf (3.29.6)",
):
    must(pin in lock_text, f"resolved dependency missing: {pin}")
workspace = ROOT / "Hamster.xcworkspace" / "contents.xcworkspacedata"
workspace_text = read(workspace) if workspace.exists() else ""
must("Pods/Pods.xcodeproj" in workspace_text, "CocoaPods workspace does not reference Pods project")
for target in ("Pods-Hamster-HamsterKeyboard", "Pods-Hamster-SbxlmKeyboard"):
    for config in ("debug", "release"):
        xcconfig_path = ROOT / "Pods" / "Target Support Files" / target / f"{target}.{config}.xcconfig"
        xcconfig = read(xcconfig_path) if xcconfig_path.exists() else ""
        must("OTHER_LDFLAGS = $(inherited)" in xcconfig, f"Pods linker flags missing inherited setting: {target}/{config}")
        must("-framework \"MLKitDigitalInkRecognition\"" in xcconfig, f"Digital Ink framework not linked: {target}/{config}")
pods_project_path = ROOT / "Pods" / "Pods.xcodeproj" / "project.pbxproj"
pods_project = read(pods_project_path) if pods_project_path.exists() else ""
must(pods_project.count("APPLICATION_EXTENSION_API_ONLY = YES;") >= 20, "extension-safe Pod build setting not present across targets")
checks["handwriting_sdk_dependency_resolution_verified"] = bool(lock_ok and workspace_text and pods_project)
checks["resolved_pod_count"] = 12 if lock_ok else 0

word_test_source = ROOT / "Packages/HamsterKit/Tests/Extensions/RimeUserDataProtectionTests.swift"
word_test_runner = ROOT / "tools/check_word_database_native.py"
must(word_test_source.is_file(), "word-database native test source missing")
must(word_test_runner.is_file(), "word-database native runner missing")
workflow_runs_word_tests = "python3 tools/check_word_database_native.py --require-native" in workflow
must(workflow_runs_word_tests, "CI does not run the required word-database native gate")
checks["word_database_test_source_present"] = word_test_source.is_file()
checks["word_database_required_runner_present"] = word_test_runner.is_file() and workflow_runs_word_tests
checks["word_database_native_tests_run"] = 0

# Cross-process protection and backup wiring are static contracts only.
protection = read(ROOT / "Packages/HamsterKit/Sources/Extensions/RimeUserDataProtection.swift")
database_files = read(ROOT / "Packages/HamsterKit/Sources/Extensions/RimeUserDatabaseFiles.swift")
rime_context = read(ROOT / "Packages/HamsterKeyboardKit/Sources/RimeContext/RimeContext.swift")
backup_source = read(ROOT / "Packages/HamsteriOS/Sources/ViewModel/Backup/BackupViewModel.swift")
finder_source = read(ROOT / "Packages/HamsteriOS/Sources/ViewModel/Finder/FinderViewModel.swift")
file_manager_source = read(ROOT / "Packages/HamsterKit/Sources/Extensions/FileManager+.swift")
gitignore = read(ROOT / ".gitignore")
must("LOCK_SH" in protection and "LOCK_EX" in protection, "cross-process shared/exclusive Rime lock missing")
must(".minis-rime-data.lock" in protection, "stable Rime lock path missing")
must('hasSuffix(".userdb")' in database_files and 'replaceExisting: Bool = false' in database_files
     and 'mode: .preserveDatabases' in database_files,
     "deployment does not preserve existing user databases")
must('copyRimeSelectedUserFiles' in database_files and 'makeRimeUserDataStage' in database_files
     and 'mode: .selected' in database_files,
     "selective dictionary copy still uses file-by-file database merging")
must("validateRimeCopyTree" in database_files and "values.isSymbolicLink != true" in database_files, "database subtree symlink validation missing")
keyboard_exclusive_lease = bool(re.search(r'sharedUserDataLease\s*=\s*try RimeDataLease\(\s*shared:\s*false', rime_context))
must(keyboard_exclusive_lease, "keyboard Rime writer is not serialized against other processes")
must(rime_context.count("RimeDataLease(shared: false") >= 3, "maintenance/reset paths are not locked")
failed_sync_is_blocked = "guard handled else" in rime_context and "共享词库未更新" in rime_context
must(failed_sync_is_blocked, "failed Rime sync can still publish app-group data")
backup_includes_database_units = ('makeRimeUserDataStage' in backup_source and
    'mode: .databases(true)' in backup_source and 'appGroupUserDataDirectoryURL' in backup_source)
must(backup_includes_database_units, "backup/restore omits keyboard user databases")
backup_and_finder_locked = "RimeDataLease(shared: false" in backup_source and "RimeDataLease(shared: false" in finder_source
must(backup_and_finder_locked, "backup or file-browser operation lacks an exclusive lease")
app_group_sync_protects_database = "syncSandboxUserDataPreservingDictionaries" in file_manager_source
must(app_group_sync_protects_database, "app-group deployment still replaces the full user-data directory")
generated_pods_ignored = "/Pods/" in gitignore
must(generated_pods_ignored and "!Resources/SharedSupport/rime-ice.zip" in gitignore, "generated Pods or required Rime resource ignore rules unsafe")
resource_manifest = json.loads(read(ROOT / "resources/rime-ice-minimal-manifest.json"))
reproducible_metadata = False
try:
    with zipfile.ZipFile(ROOT / resource_manifest["archive"]) as resource_zip:
        members = set(resource_zip.namelist())
        infos = resource_zip.infolist()
        reproducible_metadata = all(
            info.date_time == (1980, 1, 1, 0, 0, 0)
            and info.create_system == 3
            and (info.external_attr >> 16) == (stat.S_IFREG | 0o644)
            for info in infos
        )
        must(reproducible_metadata, "Rime resource ZIP metadata is not canonical")
        default_text = resource_zip.read("default.yaml").decode("utf-8")
        default_schemas = re.findall(r"^\s*-\s*schema:\s*([^\s#]+)", default_text, re.M)
        required_rime_files = {"en_dicts/en_ext.dict.yaml", "en_dicts/en.dict.yaml", "opencc/emoji.txt", "opencc/others.txt"}
        must(members == set(resource_manifest["files"]), "Rime resource archive and manifest differ")
        must(required_rime_files <= members, "Rime resource dependency closure incomplete")
        must(default_schemas == ["rime_ice"], "Rime default advertises an unpackaged schema")
except Exception as exc:
    errors.append(f"Rime resource archive invalid: {exc}")
checks["rime_user_database_static_wiring_checked_not_safety_proven"] = all((
    "LOCK_SH" in protection and "LOCK_EX" in protection,
    ".minis-rime-data.lock" in protection,
    'hasSuffix(".userdb")' in database_files and 'replaceExisting: Bool = false' in database_files,
    keyboard_exclusive_lease,
    rime_context.count("RimeDataLease(shared: false") >= 3,
    failed_sync_is_blocked,
    backup_includes_database_units,
    backup_and_finder_locked,
    app_group_sync_protects_database,
))
checks["rime_resource_dependency_closure_checked"] = (
    not any(item.startswith("Rime resource archive invalid:") for item in errors)
    and resource_manifest.get("runtime_dependency_closure_checked") is True
)
checks["rime_resource_zip_metadata_canonical"] = reproducible_metadata
checks["rime_replace_input_abi_verified"] = False  # Native ABI is a separate required CI gate.
shim_pins = all(sha(ROOT / rel) == expected for rel, expected in lock['abi_contract']['project_files'].items())
shim = read(ROOT / 'Packages/RimeKit/Sources/C/rime_input_compat.h')
shim_source_ready = shim_pins and '#define MINIS_RIME_REPLACE_CONTRACT 1' in shim
must(shim_source_ready, 'Reviewed Rime input shim or consumer ABI source pins changed')
checks['rime_replace_input_source_contract_ready'] = shim_source_ready

# Feature wiring contracts: these are source/plist checks, NOT Swift syntax,
# runtime behavior or the user's requested finished functionality.
feature_root = ROOT / "Packages/HamsterKeyboardKit/Sources/Features"
voice = read(feature_root / "MinisVoiceCaptureCoordinator.swift")
web = read(feature_root / "MinisWebMicrophone.swift")
host = read(feature_root / "MinisKeyboardFeatureHost.swift")
ink = read(feature_root / "MinisInkOCRService.swift")
controller = read(ROOT / "Packages/HamsterKeyboardKit/Sources/Controller/KeyboardInputViewController.swift")
for rel in ("Hamster/Info.plist", "HamsterKeyboard/Info.plist", "SbxlmKeyboard/Info.plist"):
    data = plistlib.loads((ROOT / rel).read_bytes())
    must(bool(data.get("NSMicrophoneUsageDescription")), f"microphone purpose missing: {rel}")
    must(bool(data.get("NSSpeechRecognitionUsageDescription")), f"speech purpose missing: {rel}")
must("AVAudioEngine()" not in voice and "setCategory(" not in voice, "unsupported direct microphone path")
must("requiresOnDeviceRecognition = true" in voice, "unapproved cloud speech fallback")
must(".addsPunctuation" not in voice and "AVAudioApplication" not in voice, "post-iOS15 API in voice")
must("setMicrophoneCaptureState(.none" in web, "missing native capture stop")
must('forResource: "minis-capture"' in web, "capture resource entry missing")
must("session.consume(ticket" in host and "documentIdentifier" in host, "original-field/one-shot guard missing")
must("rimeStartTask?.cancel()" in controller and "shutdownRIME()" in controller, "Rime start task is not cancelled before keyboard disappearance")
must('let fullAccess = hasFullAccess' in controller and
     'context.start(hasFullAccess: fullAccess, startupIdentifier: startupIdentifier)' in controller,
     "Rime start ignores actual full-access state")
for hook in ("setActive(false)", "inputContextWillChange()", "minisFeatureHost?.shutdown()"):
    must(hook in controller, f"missing feature lifecycle hook: {hook}")
must("recognitionLevel = .accurate" in ink and "VNRecognizeTextRequestRevision2" in ink, "SDK15 Chinese OCR path wrong")
must("guard !busy" in ink, "OCR physical concurrency gate missing")
manifest = json.loads(read(ROOT / "resources/rime-ice-minimal-manifest.json"))
must(sha(ROOT / manifest["archive"]) == manifest["archive_sha256"], "staged Rime archive hash mismatch")
checks["source_contracts_only"] = True
checks["xcodebuild_available"] = shutil.which("xcodebuild") is not None
checks["swift_compiler_available"] = shutil.which("swiftc") is not None
checks["swift_compiled"] = False
checks["device_or_install_attempted"] = False
checks["push_or_upload_attempted"] = False
checks["speech_candidate_wired"] = True
checks["speech_runtime_verified"] = False
checks["restore_transaction_atomicity_verified"] = False
checks["cross_process_keyboard_lifecycle_verified"] = False
checks["limited_access_rime_path_verified"] = False
checks["word_database_native_tests_run"] = 0
checks["rime_replace_input_abi_verified"] = False
overlay = read(feature_root / "MinisKeyboardFeatures.swift")
must("MinisInkInput(strokes: canvas.strokes" in overlay, "digital-ink vector input not wired")
must("MinisInkOCRService.shared.recognize" not in overlay, "image OCR still on handwriting production path")
checks["handwriting_ocr_experiment_wired"] = False
checks["handwriting_digital_ink_adapter_wired"] = True
checks["handwriting_sdk_dependency_resolution_verified"] = bool(lock_ok and workspace_text and pods_project)
checks["handwriting_digital_ink_integrated"] = False  # Lock/workspace resolved, but no native build.
checks["handwriting_accuracy_verified"] = False
checks["update_channel_integrated"] = False
checks["status"] = (
    "LOCAL_BLOCKED_MISSING_OR_CHANGED_RIME_INPUTS_NOT_RELEASE_READY"
    if missing_frameworks or not shared_support_zip.is_file() or not shim_source_ready
    else "LOCAL_SOURCE_CHECKS_PASS_NATIVE_AND_DEVICE_ACCEPTANCE_SEPARATE"
)
checks["sha256"] = {str(p.relative_to(ROOT)): sha(p) for p in sorted(all_text_paths) if p.suffix in {".swift", ".plist", ".entitlements", ".pbxproj"}}

REPORT.write_text(json.dumps({"errors": errors, "checks": checks}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"errors": errors, "status": checks["status"], "changed": changed, "plist_valid_count": len(plist_ok)}, ensure_ascii=False))
raise SystemExit(1 if errors else 0)
