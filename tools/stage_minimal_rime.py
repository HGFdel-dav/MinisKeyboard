#!/usr/bin/env python3
"""Stage the smallest useful Rime-Ice Chinese bundle for MinisKeyboard.

This only packages text/config resources. It does not run Rime, compile iOS
code, sign anything, or modify an upstream checkout.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_COMMIT = "927e1cf1d3eeb9bf4be85e3f684dba4dd485b6f6"
ICE = Path(os.environ.get("RIME_ICE_SOURCE", ROOT.parent / "upstream-rime-ice")).resolve()
OUT = ROOT / "Resources" / "SharedSupport"
ZIP_PATH = OUT / "rime-ice.zip"
MANIFEST_PATH = ROOT / "resources" / "rime-ice-minimal-manifest.json"

if not ICE.is_dir():
    raise SystemExit(f"missing fixed rime-ice checkout: {ICE}")
try:
    actual_commit = subprocess.check_output(
        ["git", "-C", str(ICE), "rev-parse", "HEAD"], text=True
    ).strip()
except (OSError, subprocess.CalledProcessError) as error:
    raise SystemExit(f"cannot verify rime-ice source revision: {error}")
if actual_commit != EXPECTED_COMMIT:
    raise SystemExit(f"rime-ice revision mismatch: expected {EXPECTED_COMMIT}, got {actual_commit}")
OUT.mkdir(parents=True, exist_ok=True)
MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)

files = [
    "LICENSE",
    "README.md",
    "default.yaml",
    "symbols_v.yaml",
    "symbols_caps_v.yaml",
    "custom_phrase.txt",
    "rime_ice.schema.yaml",
    "rime_ice.dict.yaml",
    "melt_eng.schema.yaml",
    "melt_eng.dict.yaml",
    "radical_pinyin.schema.yaml",
    "radical_pinyin.dict.yaml",
    "en_dicts/cn_en.txt",
    "en_dicts/en_ext.dict.yaml",
    "en_dicts/en.dict.yaml",
    "opencc/emoji.json",
    "opencc/emoji.txt",
    "opencc/others.txt",
    "cn_dicts/8105.dict.yaml",
    "cn_dicts/base.dict.yaml",
    "cn_dicts/ext.dict.yaml",
    "cn_dicts/tencent.dict.yaml",
    "cn_dicts/others.dict.yaml",
]
files += [str(p.relative_to(ICE)) for p in sorted((ICE / "lua").glob("*.lua"))]
files += ["lua/lunar.db"]
missing = [x for x in files if not (ICE / x).is_file()]
if missing:
    raise SystemExit("missing resources: " + ", ".join(missing))

# Generate the archive to a temporary file and atomically replace only this
# generated candidate. The upstream default.yaml advertises nine-key and
# double-pinyin schemas that are deliberately not shipped in this 26-key build.
default_schema_re = re.compile(
    r"(?ms)^schema_list:\s*\n.*?(?=^[A-Za-z][A-Za-z0-9_-]*:\s*$)"
)
with tempfile.NamedTemporaryFile(prefix="rime-ice.", suffix=".zip", dir=OUT, delete=False) as temp:
    temp_archive = Path(temp.name)
try:
    with zipfile.ZipFile(temp_archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            payload = (ICE / rel).read_bytes()
            if rel == "default.yaml":
                text = payload.decode("utf-8")
                text, count = default_schema_re.subn(
                    "schema_list:\n  - schema: rime_ice\n\n", text, count=1
                )
                if count != 1:
                    raise SystemExit("could not safely restrict default schema list")
                payload = text.encode("utf-8")
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(temp_archive) as z:
        names = set(z.namelist())
        if set(files) != names:
            raise SystemExit("archive members differ from the pinned resource manifest")
        if any(".." in Path(name).parts for name in names):
            raise SystemExit("unsafe archive path")
        default = z.read("default.yaml").decode("utf-8")
        schemas = re.findall(r"^\s*-\s*schema:\s*([^\s#]+)", default, re.M)
        if schemas != ["rime_ice"]:
            raise SystemExit(f"unexpected default schema list: {schemas}")
        required_closure = {
            "en_dicts/en_ext.dict.yaml",
            "en_dicts/en.dict.yaml",
            "opencc/emoji.txt",
            "opencc/others.txt",
        }
        if not required_closure <= names:
            raise SystemExit("incomplete Rime-Ice resource dependency closure")
    os.replace(temp_archive, ZIP_PATH)
    os.chmod(ZIP_PATH, 0o644)
finally:
    if temp_archive.exists():
        temp_archive.unlink()

sha = hashlib.sha256(ZIP_PATH.read_bytes()).hexdigest()
manifest = {
    "status": "TEXT_RESOURCE_BUNDLE_CLOSURE_CHECKED_NOT_COMPILED",
    "source": "iDvel/rime-ice",
    "source_commit": EXPECTED_COMMIT,
    "files": files,
    "file_count": len(files),
    "archive": str(ZIP_PATH.relative_to(ROOT)),
    "archive_bytes": ZIP_PATH.stat().st_size,
    "archive_sha256": sha,
    "generated_default_schema_list": ["rime_ice"],
    "runtime_dependency_closure_checked": True,
    "contains_full_pinyin": True,
    "contains_super_abbreviation_rules": True,
    "contains_primary_user_dict_path": True,
    "contains_audio_or_network_code": False,
    "compiled_or_deployed": False,
}
with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=MANIFEST_PATH.parent, delete=False) as temp:
    temp.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    temp_manifest = Path(temp.name)
os.replace(temp_manifest, MANIFEST_PATH)
os.chmod(MANIFEST_PATH, 0o644)
print(json.dumps({"status": manifest["status"], "files": len(files), "bytes": manifest["archive_bytes"], "sha256": sha}, ensure_ascii=False))
