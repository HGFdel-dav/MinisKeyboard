#!/usr/bin/env python3
"""Select the real, pinned iPhoneOS 15.5 SDK for xcodebuild archive.

Use a disposable APFS clone of the selected Xcode, never modifying the runner's
installation. The dependency-only xcrun shim is not evidence of SDK selection.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import plistlib
import re
import stat
import subprocess
import tempfile
from pathlib import Path

SDK_NAME = 'iPhoneOS15.5.sdk'
SDK_SELECTOR = 'iphoneos15.5'
SDK_VERSION = '15.5'
# Git tree at iPhoneOS15.5.sdk in the commit pinned by prepare_toolchain.py.
SDK_TREE = '9ed26fdef09a5185a8d3fb4ebb35c79c749dac6c'
XCODE = ['Xcode 16.4', 'Build version 16F6']
PLATFORM = Path('Contents/Developer/Platforms/iPhoneOS.platform')
REGISTRY = PLATFORM / 'Developer/SDKs'
WORK_NAME = 'minis-archive-xcode'


def need(ok, detail):
    if not ok:
        raise ValueError(detail)


def git_header(kind, size):
    return kind + b' ' + str(size).encode('ascii') + b'\0'


def sdk_tree(root):
    """Hash physical files using the Git tree format; reject unpinned types."""
    need(root.is_dir() and not root.is_symlink(), 'SDK tree directory required')
    entries = []
    for p in root.iterdir():
        s = p.lstat()
        name = os.fsencode(p.name)
        if stat.S_ISDIR(s.st_mode):
            mode, key, digest = b'40000', name + b'/', sdk_tree(p)
        else:
            need(stat.S_ISREG(s.st_mode), 'SDK tree contains a symlink or special file')
            mode, key = (b'100755' if s.st_mode & stat.S_IXUSR else b'100644'), name
            h = hashlib.sha1(git_header(b'blob', s.st_size))
            with p.open('rb') as f:
                for block in iter(lambda: f.read(256 * 1024), b''):
                    h.update(block)
            digest = h.digest()
        entries.append((key, mode + b' ' + name + b'\0' + digest))
    data = b''.join(e for _, e in sorted(entries))
    return hashlib.sha1(git_header(b'tree', len(data)) + data).digest()


def clone(source, dest):
    need(not os.path.lexists(dest), 'private clone destination already exists')
    fn = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True).clonefile
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
    fn.restype = ctypes.c_int
    if fn(os.fsencode(source), os.fsencode(dest), 0):
        raise OSError(ctypes.get_errno(), 'unable to create private Xcode APFS clone')


def command(args, env, stdin=None):
    result = subprocess.run(args, env=env, input=stdin, text=True, capture_output=True,
                            timeout=120, check=False)
    if result.returncode:
        raise ValueError(f'{Path(args[0]).name} SDK probe exited {result.returncode}: '
                         + (result.stderr or result.stdout).strip()[-1400:])
    return result.stdout.strip()


def sdk_version(value):
    need(isinstance(value, str) and re.fullmatch(r'\d{1,2}\.\d{1,2}(?:\.\d{1,2})?', value),
         'unexpected stock SDK minimum version')
    numbers = tuple(map(int, value.split('.')))
    return numbers + (0,) * (3 - len(numbers))


def register_floor(original, private, stock_version):
    # Xcode may refuse to discover SDKs below the floor in its platform plist.
    # Adapt the disposable platform registry only; never modify SDKSettings.
    for p in (original, private):
        need(p.is_file() and p.resolve(strict=True) == p, 'invalid platform plist path')
    old = original.read_bytes()
    need(not original.samefile(private) and private.read_bytes() == old,
         'platform plist is not an independent exact clone')
    conf = plistlib.loads(old)
    need(isinstance(conf, dict), 'invalid platform plist')
    old_floor = conf.get('MinimumSDKVersion')
    if 'MinimumSDKVersion' in conf:
        parsed = sdk_version(old_floor)
        need(parsed <= sdk_version(stock_version), 'unrecognized SDK floor in stock Xcode')
        if parsed > sdk_version(SDK_VERSION):
            conf['MinimumSDKVersion'] = SDK_VERSION
            fmt = plistlib.FMT_BINARY if old.startswith(b'bplist00') else plistlib.FMT_XML
            with tempfile.NamedTemporaryFile(dir=private.parent, delete=False) as f:
                plistlib.dump(conf, f, fmt=fmt, sort_keys=False)
                os.fchmod(f.fileno(), stat.S_IMODE(private.stat().st_mode))
            os.replace(f.name, private)
    need(plistlib.loads(private.read_bytes()) == conf and original.read_bytes() == old,
         'platform registry verification failed')
    return old_floor, conf.get('MinimumSDKVersion')


def select_only_device_sdk(collection, target, quarantine, stock_version):
    # The build service selected the default device SDK even with -sdk
    # iphoneos15.5. Remove that fallback from this disposable registry only.
    stock = collection / f'iPhoneOS{stock_version}.sdk'
    alias = collection / 'iPhoneOS.sdk'
    need(stock.resolve(strict=True) in (stock, alias) and
         stock.resolve(strict=True) == alias.resolve(strict=True) and
         stock.is_dir() and set(collection.glob('*.sdk')) == {stock, alias, target} and
         not os.path.lexists(quarantine), 'unexpected private device SDK layout')
    physical = stock.resolve(strict=True)
    (alias if physical == stock else stock).unlink()
    physical.rename(quarantine)
    alias.symlink_to(target.name)
    need(alias.resolve(strict=True) == target and not os.path.lexists(stock),
         'could not make the pinned SDK the only private device SDK')


def setup(work: Path, env, report, run=command, copy=clone):
    need(platform.system() == 'Darwin', 'this archive stage requires a macOS runner')
    temp = Path(env['RUNNER_TEMP']).resolve(strict=True)
    need(work.is_absolute() and work.name == WORK_NAME and work.parent.resolve() == temp and
         temp.stat().st_uid == os.getuid() and not os.path.lexists(work), 'unsafe archive work root')
    work = temp / WORK_NAME
    source = Path(env['MINIS_IOS_SDK_ROOT'])
    need(source.name == SDK_NAME and source.is_absolute() and not source.is_symlink(),
         'invalid prepared SDK path')
    source = source.resolve(strict=True)
    need(source.is_relative_to(temp) and sdk_tree(source).hex() == SDK_TREE,
         'prepared SDK does not match the pinned tree')
    report['sdk_tree'] = SDK_TREE
    xc, xcrun = '/usr/bin/xcodebuild', '/usr/bin/xcrun'
    base = dict(env)
    base.pop('SDKROOT', None)  # use the stock registry for stock probes
    need(run([xc, '-version'], base).splitlines() == XCODE, 'unexpected selected Xcode')
    xargs = [xcrun, '--no-cache', '--sdk', 'iphoneos']
    stock_platform = Path(run([*xargs, '--show-sdk-platform-path'], base)).resolve(strict=True)
    app = stock_platform.parents[3]
    need(app.parent == Path('/Applications') and app.suffix == '.app' and
         app / PLATFORM == stock_platform, 'unexpected stock Xcode platform')
    stock_version = run([*xargs, '--show-sdk-version'], base)
    need(stock_version == '18.5', 'unexpected Xcode 16.4 stock device SDK')
    work.mkdir(mode=0o700)
    dest = work / 'Xcode.app'
    copy(app, dest)
    collection = dest / REGISTRY
    need(collection.is_dir() and collection.resolve(strict=True) == collection,
         'cloned Xcode SDK registry is not private')
    target = collection / SDK_NAME
    copy(source, target)
    need(target.resolve(strict=True) == target and not target.samefile(source) and
         sdk_tree(target).hex() == SDK_TREE, 'private device SDK tree differs from the pin')
    floor = register_floor(stock_platform / 'Info.plist', dest / PLATFORM / 'Info.plist', stock_version)
    report['stock_floor'], report['job_floor'] = floor
    # Keep the stock SDK for Xcode's generic-device destination eligibility.
    # Swift Build's run-destination override must be disabled for the archive,
    # not defeated by removing the SDK required by that destination.
    selected = dest / 'Contents/Developer'
    e = dict(base, DEVELOPER_DIR=str(selected))
    need(run([xc, '-version'], e).splitlines() == XCODE, 'clone is not pinned Xcode')
    for selector in (SDK_SELECTOR,):
        query = [xc, '-version', '-sdk', selector]
        xquery = [xcrun, '--no-cache', '--sdk', selector]
        path = run([*query, 'Path'], e)
        real_path = run([*xquery, '--show-sdk-path'], e)
        need(Path(path).resolve(strict=True) == target and
             Path(real_path).resolve(strict=True) == target,
             f'{selector} resolved a fallback rather than the pinned SDK')
        need(run([*query, 'SDKVersion'], e) == SDK_VERSION and
             run([*xquery, '--show-sdk-version'], e) == SDK_VERSION,
             f'{selector} did not report 15.5')
    report['destination_sdk_retained'] = stock_version
    compiler = Path(run([xcrun, '--no-cache', '--sdk', SDK_SELECTOR, '--find', 'clang'], e))
    need(compiler.is_absolute() and compiler.resolve(strict=True).is_relative_to(selected),
         'SDK compiler is outside the private Xcode')
    # AvailabilityInternal.h defines MAX_ALLOWED via __IPHONE_15_5, so
    # evaluate it in the preprocessor rather than comparing the macro spelling.
    probe = ('#include <Availability.h>\n'
             '#if __IPHONE_OS_VERSION_MAX_ALLOWED != 150500\n'
             '#error expected the original iPhoneOS 15.5 headers\n'
             '#endif\n'
             'MINIS_SDK_PROBE __IPHONE_OS_VERSION_MAX_ALLOWED\n')
    macros = run([str(compiler), '-isysroot', str(target), '-target', 'arm64-apple-ios15.0',
                  '-P', '-E', '-x', 'c', '-'], e, probe)
    need(re.findall(r'^MINIS_SDK_PROBE +(\S+)$', macros, re.M) == ['150500'],
         'compiler did not actually read 15.5 device SDK headers')
    report.update(status='ARCHIVE_SDK_PRECHECK_PASS', xcode_path=str(selected),
                  xcode_version=XCODE[0], xcode_build=XCODE[1], sdk_path=str(target),
                  sdk_version=SDK_VERSION, clang_header_max_allowed=150500)
    return {'DEVELOPER_DIR': str(selected), 'MINIS_IOS_SDK_ROOT': str(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    report = {'status': 'FAIL', 'scope': 'SDK_PRECHECK_NOT_ARCHIVE'}
    try:
        values = setup(args.work, os.environ, report)
        command_file = Path(os.environ['GITHUB_ENV'])
        need(all('\r' not in v and '\n' not in v for v in values.values()), 'unsafe SDK path')
        with command_file.open('a', encoding='utf-8') as f:
            for key, value in values.items():
                f.write(f'{key}={value}\n')
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        report.update(status='FAIL', error=str(exc))
    args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))
    return 0 if report['status'] == 'ARCHIVE_SDK_PRECHECK_PASS' else 2


if __name__ == '__main__':
    raise SystemExit(main())
