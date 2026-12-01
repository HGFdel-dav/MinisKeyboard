#!/usr/bin/env python3
"""Verify a pinned dual-engine dependency package; stage only with explicit --apply.
This never fetches, compiles, triggers CI, signs, pushes or installs anything.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent / 'build-dependencies'))
from dependencies import LOCK, PROJECT, Failure, digest, load_lock, require, safe_name, write_json
from artifacts import verify_artifact


def unpack_package(package, target):
    total, count, seen = 0, 0, set()
    with tarfile.open(package, 'r:gz') as archive:
        for member in archive:
            p = safe_name(member.name)
            require(member.name.casefold() not in seen, 'Duplicate/case-colliding package member')
            seen.add(member.name.casefold())
            count += 1
            total += member.size
            require(count <= 300000 and total <= 6000000000, 'Package expansion bound exceeded')
            require(member.isdir() or member.isfile(), 'Package links/special files are forbidden')
            out = target.joinpath(*p.parts)
            if member.isdir():
                out.mkdir(parents=True, exist_ok=True)
            else:
                out.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as inp, out.open('wb') as dst:
                    shutil.copyfileobj(inp, dst, 131072)
                out.chmod(0o644)


def stage_verified(artifact, destination, replace=False):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    targets = [destination / 'Frameworks', destination / 'Resources/SharedSupport/SharedSupport.zip']
    for p in targets:
        require(not p.is_symlink(), 'Refusing symlink destination: ' + str(p))
        if p.exists():
            require(replace, 'Destination exists; use --replace after checking it: ' + str(p))
    for parent in (destination / 'Resources', destination / 'Resources/SharedSupport'):
        require(not parent.is_symlink(), 'Refusing symlink resource parent')
    # Fully copy and verify both payloads before replacing either target.
    with tempfile.TemporaryDirectory(prefix='.rime-stage-', dir=destination) as work:
        work = Path(work)
        staged = [work / 'Frameworks', work / 'SharedSupport.zip']
        shutil.copytree(Path(artifact) / 'Frameworks', staged[0])
        shutil.copyfile(Path(artifact) / 'Resources/SharedSupport/SharedSupport.zip', staged[1])
        for src in (Path(artifact) / 'Frameworks').rglob('*'):
            if src.is_file():
                require(digest(src) == digest(staged[0] / src.relative_to(Path(artifact) / 'Frameworks')), 'Staging copy changed a framework')
        require(digest(staged[1]) == digest(Path(artifact) / 'Resources/SharedSupport/SharedSupport.zip'), 'Staging copy changed resources')
        backups, moved = [], []
        try:
            for i, (src, dst) in enumerate(zip(staged, targets)):
                dst.parent.mkdir(parents=True, exist_ok=True)
                backup = work / ('backup-' + str(i))
                if dst.exists():
                    dst.rename(backup)
                    backups.append((backup, dst))
                src.rename(dst)
                moved.append(dst)
        except Exception:
            for p in reversed(moved):
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            for old, p in reversed(backups):
                old.rename(p)
            raise
    return [str(p) for p in targets]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--artifact-dir', type=Path)
    source.add_argument('--package', type=Path)
    parser.add_argument('--sha256', help='Required independently trusted archive SHA-256 with --package')
    parser.add_argument('--lock', type=Path, default=LOCK)
    parser.add_argument('--project', type=Path, default=PROJECT, help='Read-only consumer ABI input')
    parser.add_argument('--destination', type=Path, help='Explicit copy root, e.g. project root; untouched without --apply')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--replace', action='store_true')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    try:
        require(not args.apply or args.destination is not None, '--apply requires --destination')
        require(not args.replace or args.apply, '--replace requires --apply')
        lock = load_lock(args.lock)
        with tempfile.TemporaryDirectory(prefix='rime-package-') as temporary:
            artifact = args.artifact_dir
            if args.package:
                require(args.sha256 is not None and len(args.sha256) == 64, '--package requires a trusted --sha256')
                require(digest(args.package) == args.sha256, 'Package SHA-256 mismatch')
                artifact = Path(temporary)
                unpack_package(args.package, artifact)
            report = verify_artifact(artifact, lock, digest(args.lock), args.project)
            report['staging'] = 'NOT_APPLIED'
            if args.apply:
                report['staged_paths'] = stage_verified(artifact, args.destination, args.replace)
                report['staging'] = 'APPLIED'
            write_json(args.report, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
    except Exception as exc:
        report = {'status': 'FAIL', 'staging': 'NOT_APPLIED', 'error': str(exc)}
        write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

if __name__ == '__main__':
    raise SystemExit(main())
