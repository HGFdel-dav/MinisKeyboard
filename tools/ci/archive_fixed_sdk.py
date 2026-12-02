#!/usr/bin/env python3
"""Fail closed before archive if the real target settings override SDK 15.5.

Swift Build 4e3b77e7245052ea4c8aa3d12841554b27ab8cd0 (2025-04) documents
XCBUILD_SKIP_RUN_DESTINATION_OVERRIDE in Sources/SWBUtil/UserDefaults.swift.
Settings/Settings.swift:addRunDestinationSettingsPlatformSDK otherwise replaces
an iOS target's selected SDK with the generic-device destination's SDK.
This is a process environment option, not a persistent Xcode preference.
The final archive runtime verifier remains independently required.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

if __package__:
    from .register_archive_sdk import SDK_NAME, SDK_SELECTOR, SDK_VERSION, need
else:
    from register_archive_sdk import SDK_NAME, SDK_SELECTOR, SDK_VERSION, need


def archive_args(archive):
    return ['/usr/bin/xcodebuild', 'archive',
            '-workspace', 'Hamster.xcworkspace', '-scheme', 'Hamster',
            '-configuration', 'Release', '-sdk', SDK_SELECTOR,
            '-destination', 'generic/platform=iOS', '-archivePath', str(archive),
            'ENABLE_USER_SCRIPT_SANDBOXING=NO', 'DEAD_CODE_STRIPPING=NO',
            'STRIP_INSTALLED_PRODUCT=NO', 'SWIFT_OPTIMIZATION_LEVEL=-Onone',
            'CODE_SIGNING_ALLOWED=NO']


def check_settings(rows, sdk):
    """Check every reported iOS target, including at least the scheme's App.

    Xcode may report only the scheme's buildables, not all dependencies. Do not
    pretend this checks unreported extensions; final archive checks all three.
    """
    need(isinstance(rows, list) and rows, 'build settings JSON is not a nonempty list')
    checked = []
    names = set()
    for row in rows:
        need(isinstance(row, dict) and isinstance(row.get('buildSettings'), dict),
             'malformed target build settings')
        conf = row['buildSettings']
        name = row.get('target')
        need(isinstance(name, str) and name and name not in names,
             'missing or duplicate target name')
        names.add(name)
        if conf.get('PLATFORM_NAME') != 'iphoneos':
            need(name not in ('Hamster', 'HamsterKeyboard', 'SbxlmKeyboard'),
                 f'{name}: not an iPhoneOS target')
            continue
        need(conf.get('SDK_NAME') == SDK_SELECTOR and
             conf.get('SDK_VERSION') == SDK_VERSION,
             f'{name}: selected SDK is not exactly 15.5')
        root = conf.get('SDKROOT')
        need(isinstance(root, str) and Path(root).is_absolute() and
             Path(root).resolve(strict=True) == sdk,
             f'{name}: selected SDKROOT differs from the pinned SDK')
        checked.append(name)
    need('Hamster' in checked, 'App build settings are absent')
    return checked


def execute(archive, report_path, env, run=subprocess.run):
    report = {'status': 'FAIL', 'scope': 'REPORTED_TARGET_SETTINGS_NOT_ARCHIVE',
              'unreported_dependencies_verified_by': 'check_archive_runtime.py'}
    try:
        sdk = Path(env['MINIS_IOS_SDK_ROOT'])
        developer = Path(env['DEVELOPER_DIR'])
        need(sdk.is_absolute() and sdk.name == SDK_NAME and not sdk.is_symlink(),
             'invalid prepared archive SDK')
        sdk = sdk.resolve(strict=True)
        need(sdk.is_relative_to(developer.resolve(strict=True)),
             'SDK is outside the private archive Xcode')
        # Explicit SDKROOT is in addition to -sdk and is passed identically to
        # the settings probe and archive. No changes to SDKSettings or binary.
        args = archive_args(archive) + [f'SDKROOT={sdk}']
        local = dict(env, XCBUILD_SKIP_RUN_DESTINATION_OVERRIDE='YES')
        report['run_destination_override'] = 'disabled_for_this_process'
        probe = run(args + ['-showBuildSettings', '-json'], env=local,
                    text=True, capture_output=True, timeout=600, check=False)
        need(probe.returncode == 0,
             'target settings probe failed: ' + (probe.stderr or '')[-3000:])
        checked = check_settings(json.loads(probe.stdout), sdk)
        report.update(status='TARGET_SETTINGS_PASS_NOT_ARCHIVE', targets=checked,
                      sdk_root=str(sdk), sdk_version=SDK_VERSION)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report.update(status='FAIL', error=str(exc))
        report_path.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report), flush=True)
        return 2
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)
    # Inherit stdout/stderr so the full compiler log remains available to CI.
    return run(args, env=local, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    return execute(args.archive, args.report, os.environ)


if __name__ == '__main__':
    raise SystemExit(main())
