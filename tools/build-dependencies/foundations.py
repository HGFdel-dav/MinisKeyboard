#!/usr/bin/env python3
"""Sequential, offline foundation build; deliberately not a full Rime artifact.

Keeps every sub-builder receipt and failure log. No implicit staging into the
application tree, no deletion, no parallel compiler oversubscription.
"""
from pathlib import Path
from dependencies import PROJECT, digest, require, write_json
from ios_leaf import IOSLeafBuilder, require_gates
from marisa_ios import MarisaIOSBuilder
from opencc_ios import OpenCCIOSBuilder
from boost_ios import BoostIOSBuilder


class FoundationBuilder:
    def __init__(self, lock, cache, work, toolchain, api, runner=None):
        self.lock, self.cache, self.work = lock, Path(cache).resolve(), Path(work).resolve()
        self.toolchain, self.api, self.runner = toolchain, api, runner

    def run(self, lock_sha, project=PROJECT):
        require_gates(self.toolchain, self.api, self.lock)
        require(not self.work.exists(), 'Fresh non-existing foundation workspace required')
        require(self.work != self.cache and self.cache not in self.work.parents
                and self.work not in self.cache.parents, 'Workspace/cache overlap')
        self.work.mkdir(parents=True)
        receipt = dict(format=1, status='RUNNING', scope='IOS_FOUNDATIONS_ONLY',
            lock_sha256=lock_sha, complete_rime_build=False, frameworks_generated=0,
            steps={}, libraries=[])
        def build(cls, step, *args):
            result = cls(self.lock, self.cache, self.work/step, self.toolchain,
                         self.api, self.runner).run(lock_sha, *args, project=project)
            receipt['steps'][step] = result
            write_json(self.work/'RESULT.json', receipt)
            expected_status = {'leaves': 'PARTIAL_IOS_LEAF_BUILD_PASS',
                'marisa': 'MARISA_IOS_SLICES_BUILT', 'opencc': 'OPENCC_IOS_SLICES_BUILT',
                'boost': 'BOOST_IOS_SLICES_BUILT'}[step]
            require(result.get('status') == expected_status and
                    result.get('lock_sha256') == lock_sha,
                    'Foundation step did not complete for current lock: ' + step)
            return result
        try:
            leaves = build(IOSLeafBuilder, 'leaves')
            marisa = build(MarisaIOSBuilder, 'marisa')
            opencc = build(OpenCCIOSBuilder, 'opencc', self.work/'marisa', marisa)
            boost = build(BoostIOSBuilder, 'boost')
            for step, result in (('leaves',leaves),('marisa',marisa),('opencc',opencc),('boost',boost)):
                require(result['lock_sha256'] == lock_sha, 'Foundation receipt lock mismatch')
                for entry in result['libraries']:
                    item = dict(entry)
                    for key in ('path', 'headers'):
                        p = (self.work/step/item[key]).resolve()
                        require(self.work/step in p.parents, 'Foundation receipt escapes workspace')
                        item[key] = str(p.relative_to(self.work))
                    require(digest(self.work/item['path']) == item['sha256'], 'Foundation archive changed')
                    receipt['libraries'].append(item)
            keys = {(x['id'], x['slice']) for x in receipt['libraries']}
            expected = {(name, s['id']) for name in ('glog','leveldb','yaml-cpp','spdlog',
                'marisa','opencc','boost_atomic','boost_filesystem','boost_regex','boost_locale',
                'boost_system') for s in self.lock['slices']}
            require(keys == expected and len(receipt['libraries']) == len(expected),
                    'Missing or duplicate foundation output')
            receipt.update(status='IOS_FOUNDATIONS_BUILT', engines='NOT_BUILT')
            return receipt
        except BaseException as exc:
            receipt.update(status='FAIL', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            write_json(self.work/'RESULT.json', receipt)
