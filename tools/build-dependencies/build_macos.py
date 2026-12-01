#!/usr/bin/env python3
"""Fail-closed macOS SDK 15.5 dual-engine Rime dependency builder and verifier.

Never compiles iOS code on Linux/iSH. Refuses to build unless toolchain preflight
and the strict source ABI gate both pass.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from dependencies import (
    LOCK,
    PROJECT,
    Failure,
    digest,
    extract_source,
    fetch_sources,
    load_lock,
    recipe_digest,
    require,
    safe_name,
    source_api_check,
    sources_by_id,
    write_json,
)
from artifacts import archive_name, check_support, inventory, verify_artifact
from host_support import HostSupportBuilder
from ios_leaf import IOSLeafBuilder
from marisa_ios import MarisaIOSBuilder
from boost_ios import BoostIOSBuilder
from opencc_ios import OpenCCIOSBuilder
from foundations import FoundationBuilder
from framework_pipeline import FrameworkPipeline
from complete_pipeline import CompleteDependencyBuilder


def _run(cmd, cwd=None, env=None):
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-1200:]
        raise Failure(f"Command failed ({proc.returncode}): {' '.join(map(str, cmd))}: {detail}")
    return proc.stdout.strip()


def _parse_version_tuple(text):
    return tuple(int(x) for x in text.split('.'))


def toolchain_preflight(lock):
    """Run only on macOS; SDK roots, Xcode build, and CMake are verified, never inferred."""
    tc = lock['toolchain']
    try:
        require(platform.system() == 'Darwin', f"macOS Darwin required; current host is {platform.system()}")
        py_min = _parse_version_tuple(tc['python_minimum'])
        require(sys.version_info[:len(py_min)] >= py_min, f"Python >= {tc['python_minimum']} required")
        for tool in ('xcode-select', 'xcodebuild', 'xcrun', 'cmake', 'lipo', 'clang', 'clang++'):
            require(shutil.which(tool) is not None, f"Missing required macOS build tool: {tool}")
        xcode_select = _run(['xcode-select', '-p'])
        xb_lines = _run(['xcodebuild', '-version']).splitlines()
        require(len(xb_lines) >= 2, 'Unexpected xcodebuild -version output')
        xv_match = re.fullmatch(r'Xcode\s+([0-9.]+)', xb_lines[0].strip())
        xb_match = re.fullmatch(r'Build version\s+([A-Za-z0-9]+)', xb_lines[1].strip())
        require(xv_match is not None and xb_match is not None, 'Unable to parse Xcode version/build')
        xcode_version, xcode_build = xv_match.group(1), xb_match.group(1)
        iphoneos_sdk = _run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'])
        iphonesim_sdk = _run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'])
        macosx_sdk = _run(['xcrun', '--sdk', 'macosx', '--show-sdk-version'])
        cmake_out = _run(['cmake', '--version']).splitlines()[0]
        cm_match = re.search(r'cmake version\s+([0-9.]+)', cmake_out)
        require(cm_match is not None, 'Unable to parse cmake version')
        cmake_version = cm_match.group(1)

        require(xcode_version == tc['xcode_version'], f"Expected Xcode {tc['xcode_version']}, got {xcode_version}")
        require(xcode_build == tc['xcode_build'], f"Expected Xcode build {tc['xcode_build']}, got {xcode_build}")
        require(iphoneos_sdk == tc['iphoneos_sdk'], f"Expected iPhoneOS SDK {tc['iphoneos_sdk']}, got {iphoneos_sdk}")
        require(iphonesim_sdk == tc['iphonesimulator_sdk'], f"Expected iPhoneSimulator SDK {tc['iphonesimulator_sdk']}, got {iphonesim_sdk}")
        require(macosx_sdk == tc['macosx_sdk'], f"Expected MacOSX SDK {tc['macosx_sdk']}, got {macosx_sdk}")
        require(cmake_version == tc['cmake_version'], f"Expected CMake {tc['cmake_version']}, got {cmake_version}")
        return {
            'status': 'PASS',
            'host': platform.platform(),
            'xcode_select': xcode_select,
            'xcode_version': xcode_version,
            'xcode_build': xcode_build,
            'cmake_version': cmake_version,
            'iphoneos_sdk': iphoneos_sdk,
            'iphonesimulator_sdk': iphonesim_sdk,
            'macosx_sdk': macosx_sdk,
            'deployment_target': tc['deployment_target'],
            'sdk_roots': {sdk: _run(['xcrun', '--sdk', sdk, '--show-sdk-path'])
                          for sdk in ('iphoneos', 'iphonesimulator')},
        }
    except Exception as exc:
        return {
            'status': 'FAIL',
            'host': platform.platform(),
            'error': str(exc),
        }


def _neutralize_default_schema_list(raw_default_yaml):
    text = raw_default_yaml.decode('utf-8')
    replaced, count = re.subn(
        r'(?ms)^schema_list:\s*(?:\n(?:\s+-.*\n?)*|\[\s*\])',
        'schema_list: []\n',
        text,
        count=1,
    )
    if count == 0:
        replaced = text.rstrip('\n') + '\nschema_list: []\n'
    return replaced.encode('utf-8')


def create_shared_support(lock, source_root, output, lock_sha, project=PROJECT):
    """Assemble deterministic BASE SharedSupport.zip; rime-ice is never an input here."""
    source_root = Path(source_root)
    output = Path(output)
    project = Path(project)
    output.mkdir(parents=True, exist_ok=True)
    files = {}
    for srcid, names in (
        ('prelude', ['default.yaml', 'key_bindings.yaml', 'punctuation.yaml', 'symbols.yaml']),
        ('essay', ['essay.txt']),
    ):
        src_dir = source_root / srcid
        require(src_dir.is_dir(), 'Missing extracted support source: ' + srcid)
        for name in names:
            p = src_dir / name
            require(p.is_file() and not p.is_symlink(), 'Missing fixed support file: ' + str(p))
            data = p.read_bytes()
            if name == 'default.yaml':
                data = _neutralize_default_schema_list(data)
            files[name] = data

    emoji_dir = source_root / 'emoji'
    if emoji_dir.is_dir():
        for name in ('emoji.json', 'emoji_word.txt', 'emoji_category.txt'):
            candidates = [emoji_dir / 'opencc' / name, emoji_dir / name]
            found = next((c for c in candidates if c.is_file() and not c.is_symlink()), None)
            if found is not None:
                files['opencc/' + name] = found.read_bytes()

    opencc_data = source_root / 'opencc-data'
    require(opencc_data.is_dir(), 'Missing compiled OpenCC data directory: ' + str(opencc_data))
    for p in sorted(opencc_data.rglob('*')):
        require(not p.is_symlink(), 'Symlink in OpenCC data: ' + str(p))
        if p.is_file():
            rel = p.relative_to(opencc_data).as_posix()
            safe_name(rel)
            files['opencc/' + rel] = p.read_bytes()

    for local_rel, expected_sha in lock['shared_support']['local_inputs'].items():
        local_path = project / local_rel
        require(local_path.is_file() and not local_path.is_symlink(), 'Missing pinned local support input: ' + local_rel)
        data = local_path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == expected_sha, 'Pinned local support input hash mismatch: ' + local_rel)
        files[Path(local_rel).name] = data

    manifest = {
        'format': 1,
        'phase': 'OPENCC_COMPILED_RIME_SCHEMAS_NOT_DEPLOYED',
        'lock_sha256': lock_sha,
        'rime_schemas_deployed': False,
        'files': {
            n: {'sha256': hashlib.sha256(v).hexdigest(), 'bytes': len(v)}
            for n, v in sorted(files.items())
        },
    }
    files['shared-support-manifest.json'] = (
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8') + b'\n'
    )
    zip_path = output / 'SharedSupport.zip'
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644) << 16
            zf.writestr(info, data)
    check_support(zip_path, lock, lock_sha)
    return zip_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lock', type=Path, default=LOCK)
    parser.add_argument('--cache', type=Path, required=True,
                        help='Previously verified source archive cache; never fetched implicitly')
    parser.add_argument('--report', type=Path, required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--toolchain-only', action='store_true',
                        help='Check exact macOS/Xcode/SDK/CMake before source downloads or compilation')
    action.add_argument('--build', action='store_true',
                        help='Full offline build, six link-smokes and verified artifact; no app staging')
    action.add_argument('--build-ios-leaves', action='store_true',
                        help='Build four static dependencies for three Apple slices; NOT full frameworks')
    action.add_argument('--build-marisa', action='store_true',
                        help='Build Marisa static libraries and headers for three Apple slices')
    action.add_argument('--build-frameworks', action='store_true',
                        help='Build foundations, both engines and twelve XCFrameworks; no staging')
    action.add_argument('--build-boost', action='store_true',
                        help='Build five Boost compatibility archives for all three slices')
    action.add_argument('--build-opencc', action='store_true',
                        help='Build OpenCC against the explicitly supplied Marisa receipt')
    action.add_argument('--build-foundations', action='store_true',
                        help='Build all eleven foundations sequentially; no engines or staging')
    parser.add_argument('--marisa-root', type=Path,
                        help='Marisa build directory with RESULT.json for --build-opencc')
    action.add_argument('--build-shared-support', action='store_true',
                        help='Build host OpenCC and verified BASE SharedSupport only; no iOS compilation')
    parser.add_argument('--work', type=Path,
                        help='Fresh, non-existing build workspace for --build-shared-support')
    args = parser.parse_args(argv)
    report = {'status': 'BLOCKED', 'ios_build': 'NOT_RUN',
              'frameworks_generated': 0, 'builder_implemented': False}
    try:
        lock = load_lock(args.lock)
        report['lock_sha256'] = digest(args.lock)
        report['recipe_sha256'] = recipe_digest()
        report['toolchain'] = toolchain_preflight(lock)
        if args.toolchain_only:
            report.update(status=('TOOLCHAIN_PREFLIGHT_PASS' if report['toolchain']['status']=='PASS'
                                  else 'BLOCKED'), scope='TOOLCHAIN_ONLY_NO_SOURCE_ACCESS')
            write_json(args.report, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report['status']=='TOOLCHAIN_PREFLIGHT_PASS' else 2
        report['sources'] = fetch_sources(lock, args.cache, offline=True)
        report['api'] = source_api_check(lock, args.cache)
        reasons = []
        if report['toolchain']['status'] != 'PASS':
            reasons.append('Required macOS/Xcode/SDK toolchain did not pass')
        if report['api']['status'] != 'PASS':
            reasons.append('Both engine source API contracts must pass; no fork substitution')
        if args.build:
            require(args.work is not None, '--work is required for --build')
        report['blockers'] = reasons
        report['status'] = 'BLOCKED' if reasons else 'PREFLIGHT_ONLY_PASS'
        report['host_support_builder_implemented'] = True
        if args.build:
            report['builder_implemented'] = True
            if not reasons:
                result = CompleteDependencyBuilder(lock, args.cache, args.work,
                    report['toolchain'], report['api']).run(
                        report['lock_sha256'], create_shared_support, PROJECT)
                report['complete_build'] = result
                report.update(status=result['status'], scope=result['scope'],
                    ios_build='COMPLETE_DEPENDENCIES_STATIC_AND_LINK_VERIFIED',
                    frameworks_generated=result['frameworks_generated'])
        if args.build_ios_leaves:
            require(args.work is not None, '--work is required for --build-ios-leaves')
            if not reasons:
                report['ios_leaves'] = IOSLeafBuilder(
                    lock, args.cache, args.work, report['toolchain'], report['api']
                ).run(report['lock_sha256'])
                report['status'] = report['ios_leaves']['status']
                report['scope'] = report['ios_leaves']['scope']
                report['ios_build'] = 'PARTIAL_STATIC_LIBRARIES_ONLY'
        if args.build_marisa:
            require(args.work is not None, '--work is required for --build-marisa')
            if not reasons:
                report['marisa'] = MarisaIOSBuilder(
                    lock, args.cache, args.work, report['toolchain'], report['api']
                ).run(report['lock_sha256'])
                report['status'] = report['marisa']['status']
                report['scope'] = report['marisa']['scope']
                report['ios_build'] = 'PARTIAL_STATIC_LIBRARIES_ONLY'
        for requested, name, builder_class in (
            (args.build_frameworks, 'frameworks', FrameworkPipeline),
            (args.build_boost, 'boost', BoostIOSBuilder),
            (args.build_foundations, 'foundations', FoundationBuilder),
            (args.build_opencc, 'opencc', OpenCCIOSBuilder),
        ):
            if not requested:
                continue
            require(args.work is not None, '--work is required for --build-' + name)
            if args.build_opencc:
                require(args.marisa_root is not None, '--marisa-root is required for --build-opencc')
            if not reasons:
                builder = builder_class(lock, args.cache, args.work,
                                        report['toolchain'], report['api'])
                extra = ()
                if args.build_opencc:
                    marisa_receipt_path = args.marisa_root / 'RESULT.json'
                    require(marisa_receipt_path.is_file() and not marisa_receipt_path.is_symlink()
                            and marisa_receipt_path.stat().st_size <= 1048576,
                            'Missing or oversized Marisa receipt')
                    extra = (args.marisa_root, json.loads(marisa_receipt_path.read_text()))
                result = builder.run(report['lock_sha256'], *extra)
                report[name] = result
                report.update(status=result['status'], scope=result['scope'],
                              ios_build=('FRAMEWORKS_STATICALLY_VERIFIED_ONLY' if name == 'frameworks'
                                         else 'PARTIAL_STATIC_LIBRARIES_ONLY'),
                              frameworks_generated=result.get('frameworks_generated', 0))
        if args.build_shared_support:
            require(args.work is not None, '--work is required for --build-shared-support')
            if not reasons:
                report['host_support'] = HostSupportBuilder(
                    lock, args.cache, args.work, report['toolchain'], report['api']
                ).run(report['lock_sha256'], create_shared_support, PROJECT)
                report['status'] = report['host_support']['status']
                report['scope'] = 'HOST_OPENCC_BASE_SUPPORT_ONLY_NOT_FRAMEWORK_BUILD'
    except Exception as exc:
        report['status'] = 'FAIL'
        report['error'] = str(exc)
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['status'] in (
        'PREFLIGHT_ONLY_PASS', 'HOST_SUPPORT_BUILT_AND_VERIFIED',
        'PARTIAL_IOS_LEAF_BUILD_PASS', 'MARISA_IOS_SLICES_BUILT',
        'BOOST_IOS_SLICES_BUILT', 'OPENCC_IOS_SLICES_BUILT', 'IOS_FOUNDATIONS_BUILT',
        'FRAMEWORK_PIPELINE_STATICALLY_VERIFIED_ONLY', 'BUILT_AND_STATICALLY_VERIFIED'
    ) else 2


if __name__ == '__main__':
    raise SystemExit(main())
