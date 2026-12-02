#!/usr/bin/env python3
"""Prepare the pinned CI toolchain overlay on macOS.

Why this exists: GitHub's macos-15 runners ship Xcode 16.4 (no Xcode 13.x, which
would be required to obtain an iPhoneOS 15.5 SDK from the bundled toolchain).
The project still pins the shipped device SDK at iPhoneOS 15.5, so CI installs a
pinned external SDK and redirects only iphoneos SDK lookups to it. Simulator and
macOS SDKs stay with the selected Xcode; nothing here fabricates an SDK version.

Refuses to run off macOS. Downloads are SHA-256 pinned; the SDK commit is pinned
and its SDKSettings.plist version is verified, never assumed.
"""
import argparse
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

CMAKE_VERSION = '3.31.5'
CMAKE_URL = ('https://github.com/Kitware/CMake/releases/download/v3.31.5/'
             'cmake-3.31.5-macos-universal.tar.gz')
CMAKE_SHA256 = 'cc8e3d9bef7eee70db52601a5ed60d221436a8def18388effdab0e7d0866f50d'
SDK_REPO = 'https://github.com/xybp888/iOS-SDKs.git'
SDK_COMMIT = '4a48e5409f8ea6ac422c44d91b86fa0f8ae010ff'
SDK_DIR = 'iPhoneOS15.5.sdk'
SDK_VERSION = '15.5'


def require(cond, message):
    if not cond:
        raise SystemExit('prepare_toolchain: ' + message)


def run(cmd, cwd=None, env=None):
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
    require(proc.returncode == 0,
            'command failed (%s): %s' % (proc.returncode, ' '.join(map(str, cmd))))
    return proc.stdout.strip()


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest):
    request = urllib.request.Request(url, headers={'User-Agent': 'MinisKeyboard-ci'})
    with urllib.request.urlopen(request, timeout=180) as response, open(dest, 'wb') as out:
        shutil.copyfileobj(response, out)


def install_cmake(work):
    archive = work / 'cmake.tar.gz'
    if not archive.is_file() or sha256(archive) != CMAKE_SHA256:
        download(CMAKE_URL, archive)
    require(sha256(archive) == CMAKE_SHA256, 'CMake archive digest mismatch')
    root = work / ('cmake-' + CMAKE_VERSION + '-macos-universal')
    if not (root / 'CMake.app').is_dir():
        with tarfile.open(archive, 'r:gz') as tar:
            tar.extractall(work, filter='data')
    binary = root / 'CMake.app/Contents/bin/cmake'
    require(binary.is_file(), 'CMake binary missing after extraction')
    require(run([str(binary), '--version']).splitlines()[0] ==
            'cmake version ' + CMAKE_VERSION, 'Extracted CMake version mismatch')
    return binary.parent


def install_device_sdk(work):
    root = work / 'sdk-src'
    if not (root / '.git').is_dir():
        run(['git', 'clone', '--filter=blob:none', '--no-checkout', SDK_REPO, str(root)])
    run(['git', 'fetch', '--depth', '1', 'origin', SDK_COMMIT], cwd=root)
    run(['git', 'sparse-checkout', 'init', '--cone'], cwd=root)
    run(['git', 'sparse-checkout', 'set', SDK_DIR], cwd=root)
    run(['git', 'checkout', '--detach', SDK_COMMIT], cwd=root)
    require(run(['git', 'rev-parse', 'HEAD'], cwd=root) == SDK_COMMIT, 'SDK commit changed')
    sdk = root / SDK_DIR
    require((sdk / 'SDKSettings.plist').is_file(), 'SDKSettings.plist missing')
    with open(sdk / 'SDKSettings.plist', 'rb') as stream:
        settings = plistlib.load(stream)
    require(settings.get('Version') == SDK_VERSION,
            'Pinned SDK reports version %r, expected %s' % (settings.get('Version'), SDK_VERSION))
    require((sdk / 'usr/lib/libSystem.tbd').is_file(), 'Pinned SDK lacks libSystem.tbd')
    return sdk


def write_xcrun_shim(bindir, real_xcrun, sdk_root, version):
    bindir.mkdir(parents=True, exist_ok=True)
    shim = bindir / 'xcrun'
    shim.write_text('''#!/bin/sh
# Selects the pinned iPhoneOS %(version)s SDK for device queries only.
# Every other invocation is delegated to the real Xcode xcrun.
real=%(real)s
root=%(root)s
case " $* " in
  *" --sdk iphoneos "*)
    case " $* " in
      *" --show-sdk-path "*) printf '%%s\\n' "$root" ;; 
      *" --show-sdk-version "*) printf '%%s\\n' "%(version)s" ;;
      *) exec "$real" "$@" ;;
    esac
    exit 0
    ;;
esac
exec "$real" "$@"
''' % {'real': real_xcrun, 'root': sdk_root, 'version': version})
    shim.chmod(0o755)
    return shim


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', required=True)
    args = parser.parse_args()
    require(platform.system() == 'Darwin', 'macOS required for the CI toolchain overlay')
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)

    cmake_bin = install_cmake(work)
    sdk = install_device_sdk(work)
    real_xcrun = shutil.which('xcrun')
    require(real_xcrun is not None, 'xcrun not found')
    shim = write_xcrun_shim(work / 'bin', real_xcrun, sdk, SDK_VERSION)

    require(run([str(shim), '--sdk', 'iphoneos', '--show-sdk-path']) == str(sdk),
            'xcrun shim returned the wrong SDK root')
    require(run([str(shim), '--sdk', 'iphoneos', '--show-sdk-version']) == SDK_VERSION,
            'xcrun shim returned the wrong SDK version')

    # xcodebuild's -sdk accepts a name, not an arbitrary directory. Expose the
    # pinned SDK inside the selected Xcode's platform so the name resolves to it.
    developer = Path(run(['xcode-select', '-p']))
    platform_sdks = developer / 'Platforms/iPhoneOS.platform/Developer/SDKs'
    require(platform_sdks.is_dir(), 'Xcode iPhoneOS SDK directory missing')
    sdk_name = 'iPhoneOS' + SDK_VERSION + '.sdk'
    target = platform_sdks / sdk_name
    subprocess.run(['sudo', '-n', 'ln', '-sfn', str(sdk), str(target)], check=True)
    require(target.resolve() == sdk.resolve(), 'SDK link was not installed')
    require(run(['xcrun', '--sdk', 'iphoneos' + SDK_VERSION, '--show-sdk-version']) == SDK_VERSION,
            'Named SDK does not report the pinned version')

    receipt = {
        'status': 'PASS',
        'cmake_version': CMAKE_VERSION,
        'cmake_sha256': CMAKE_SHA256,
        'device_sdk': {'version': SDK_VERSION, 'commit': SDK_COMMIT, 'root': str(sdk)},
        'xcrun_shim': str(shim),
        'real_xcrun': real_xcrun,
    }
    (work / 'toolchain-overlay.json').write_text(json.dumps(receipt, indent=2) + '\n')
    for name, value in (('GITHUB_PATH', str(cmake_bin) + '\n' + str(shim.parent) + '\n'),
                        ('GITHUB_ENV', 'MINIS_IOS_SDK_ROOT=' + str(sdk) + '\n'
                         + 'MINIS_IOS_SDK_NAME=iphoneos' + SDK_VERSION + '\n')):
        target = os.environ.get(name)
        if target:
            with open(target, 'a', encoding='utf-8') as stream:
                stream.write(value)
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
