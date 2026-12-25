"""Extract hash-locked runtime-base and skill-assets bundles from a verified release.

Produces:
  1. maauma-runtime-base-<origin>-r1.zip  (non-repo runtime/OCR/data/assets + metadata templates)
  2. maauma-skill-assets-v1.zip           (catalog.json + referenced skill icon PNGs)
  3. release/runtime-inputs.json          (pinned SHA-256, byte sizes, and release tag)

The runtime-base archive intentionally excludes all repository-supplied code/docs
and first-party C# build outputs so deleted source files can never linger across
releases when assembling into a fresh empty directory.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NORMALIZED_DT = (2026, 1, 1, 0, 0, 0)
META_MEMBER = 'runtime-base-meta.json'

STRIP_PREFIXES = (
    'agent/',
    'knowledge-tools/',
    'docs/',
    'source/',
    'licenses/',
)

STRIP_EXACT = {
    'LICENSE',
    'NOTICE.md',
    'README.md',
    'appsettings.json',
    'interface.json',
    'maauma-suite.json',
    'maauma-edition.json',
    'public-package-manifest.json',
    'MFAAvalonia.exe',
    'MFAAvalonia.dll',
    'MFAAvalonia.deps.json',
    'MFAAvalonia.runtimeconfig.json',
    'MaaUma.exe',
    'MaaUma.Entry.dll',
    'MaaUma.Entry.deps.json',
    'MaaUma.Entry.runtimeconfig.json',
    'UmaPublicCheck.exe',
    'UmaPublicCheck.dll',
    'UmaPublicCheck.deps.json',
    'UmaPublicCheck.runtimeconfig.json',
    'pacer/product-package-manifest.json',
    'pacer/package-info.json',
    'pacer/Pacer组件说明.md',
    'libs/MFAAvalonia.Core.dll',
    'libs/MFAAvalonia.Core.deps.json',
    'libs/en-US/MFAAvalonia.Core.resources.dll',
    'libs/ja-JP/MFAAvalonia.Core.resources.dll',
    'libs/zh-Hant/MFAAvalonia.Core.resources.dll',
    'libs/locales/en-US/MFAAvalonia.Core.resources.dll',
    'libs/locales/ja-JP/MFAAvalonia.Core.resources.dll',
    'libs/locales/zh-Hant/MFAAvalonia.Core.resources.dll',
    'libs/ColorDocument.Avalonia.dll',
    'libs/ColorTextBlock.Avalonia.dll',
    'libs/SukiUI.dll',
    'libs/Markdown.Avalonia.dll',
    'libs/Markdown.Avalonia.Html.dll',
    'libs/Markdown.Avalonia.Math.dll',
    'libs/Markdown.Avalonia.Svg.dll',
    'libs/Markdown.Avalonia.SyntaxHigh.dll',
    'libs/Markdown.Avalonia.Tight.dll',
}


def sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def should_strip(name: str) -> bool:
    if name in STRIP_EXACT:
        return True
    if name.startswith(STRIP_PREFIXES):
        return True
    if name.startswith(('backend/', 'pacer/backend/')) and name.endswith('.py'):
        return True
    if name.startswith('backend/') and name.endswith('.pyc'):
        return True
    if name.startswith('pacer/backend/') and name.endswith('.pyc'):
        return True
    if '__pycache__/' in name:
        return True
    return False


def _copy_raw_zip_member(src: zipfile.ZipFile, dst: zipfile.ZipFile, name: str) -> None:
    entry = copy.copy(src.getinfo(name))
    if entry.flag_bits & 9 or entry.compress_size >= 0xFFFFFFFF:
        data = src.read(name)
        info = zipfile.ZipInfo(name, NORMALIZED_DT)
        dst.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)
        return
    src.fp.seek(entry.header_offset)
    hdr = src.fp.read(30)
    if hdr[:4] != b'PK\x03\x04':
        raise ValueError(f'bad_local_header:{name}')
    total = entry.compress_size + int.from_bytes(hdr[26:28], 'little') + int.from_bytes(hdr[28:30], 'little')
    entry.header_offset = dst.fp.tell()
    dst.fp.write(hdr)
    remaining = total
    while remaining:
        chunk = src.fp.read(min(remaining, 4 * 1024 * 1024))
        if not chunk:
            raise ValueError(f'truncated_zip_member:{name}')
        dst.fp.write(chunk)
        remaining -= len(chunk)
    dst.filelist.append(entry)
    dst.NameToInfo[name] = entry
    dst.start_dir = dst.fp.tell()
    dst._didModify = True


def _sanitize_templates(src: zipfile.ZipFile) -> dict:
    pub = json.loads(src.read('public-package-manifest.json'))
    ed = json.loads(src.read('maauma-edition.json'))
    pkg = json.loads(src.read('pacer/product-package-manifest.json'))
    info = json.loads(src.read('pacer/package-info.json'))
    mfa_rc = json.loads(src.read('MFAAvalonia.runtimeconfig.json'))
    # Keep templates version-agnostic and free of release-specific file lists.
    pub.pop('files', None)
    ed.pop('release_notes', None)
    pkg.pop('files', None)
    return {
        'public_package_manifest_template': pub,
        'maauma_edition_template': ed,
        'pacer_product_manifest_template': pkg,
        'pacer_package_info_template': info,
        'mfa_runtimeconfig_template': mfa_rc,
    }


def extract_runtime_base(release_zip: Path, out_zip: Path, expected_sha: str | None, origin_version: str) -> dict:
    release_zip = release_zip.resolve()
    origin_sha = sha256_file(release_zip)
    if expected_sha and origin_sha != expected_sha.lower():
        raise ValueError(f'origin_sha_mismatch:expected={expected_sha.lower()},actual={origin_sha}')

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip.with_suffix('.zip.tmp')
    files_meta: dict[str, dict] = {}
    stripped = 0

    with zipfile.ZipFile(release_zip, 'r') as src:
        templates = _sanitize_templates(src)
        names = sorted(src.namelist())
        kept = []
        for name in names:
            if name.endswith('/'):
                continue
            rel = PurePosixPath(name)
            if rel.is_absolute() or '..' in rel.parts or '\\' in name:
                raise ValueError(f'unsafe_member:{name}')
            if should_strip(name):
                stripped += 1
                continue
            kept.append(name)

        # Safety invariant: zero .py files under repo-owned trees.
        for name in kept:
            if name.startswith(('backend/', 'pacer/backend/', 'agent/', 'knowledge-tools/')) and name.endswith('.py'):
                raise ValueError(f'unexpected_repo_python_in_runtime_base:{name}')

        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=4) as dst:
            for name in kept:
                with src.open(name) as fh:
                    digest = hashlib.file_digest(fh, 'sha256').hexdigest()
                files_meta[name] = {
                    'sha256': digest,
                    'size_bytes': src.getinfo(name).file_size,
                }
                _copy_raw_zip_member(src, dst, name)
            meta = {
                'schema_version': 'maauma.runtime_base.v1',
                'origin_version': origin_version,
                'origin_archive_sha256': origin_sha,
                'stripped_count': stripped,
                'files': files_meta,
                'templates': templates,
            }
            meta_bytes = (json.dumps(meta, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            dst.writestr(zipfile.ZipInfo(META_MEMBER, NORMALIZED_DT), meta_bytes,
                         compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)

    with zipfile.ZipFile(tmp, 'r') as check_z:
        if check_z.testzip() is not None:
            raise ValueError('runtime_base_corrupt_zip')
        loaded = json.loads(check_z.read(META_MEMBER))
        if set(loaded['files']) | {META_MEMBER} != set(check_z.namelist()):
            raise ValueError('runtime_base_manifest_mismatch')

    os.replace(tmp, out_zip)
    return {
        'filename': out_zip.name,
        'sha256': sha256_file(out_zip),
        'size_bytes': out_zip.stat().st_size,
        'members': len(files_meta),
        'stripped_members': stripped,
        'origin_version': origin_version,
        'origin_archive_sha256': origin_sha,
    }


def extract_skill_assets(skill_dir: Path, out_zip: Path) -> dict:
    skill_dir = skill_dir.resolve()
    catalog_path = skill_dir / 'catalog.json'
    if not catalog_path.is_file():
        raise ValueError(f'missing_skill_catalog:{catalog_path}')
    rows = json.loads(catalog_path.read_text(encoding='utf-8-sig'))
    if not isinstance(rows, list) or not rows:
        raise ValueError('empty_skill_catalog')
    icons = sorted({row.get('icon') for row in rows if row.get('icon') is not None})
    if not all(isinstance(icon, str) and re.fullmatch(r'[0-9]+', icon) for icon in icons):
        raise ValueError('invalid_skill_icon_id')
    members = ['catalog.json', *(f'{icon}.png' for icon in icons)]

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as dst:
        for name in members:
            src_file = skill_dir / name
            if not src_file.is_file():
                raise ValueError(f'missing_skill_asset:{name}')
            data = src_file.read_bytes()
            if name.endswith('.png') and not data.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError(f'invalid_png_magic:{name}')
            dst.writestr(zipfile.ZipInfo(name, NORMALIZED_DT), data,
                         compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)

    with zipfile.ZipFile(tmp, 'r') as check_z:
        if check_z.testzip() is not None:
            raise ValueError('skill_assets_corrupt_zip')
        if sorted(check_z.namelist()) != sorted(members):
            raise ValueError('skill_assets_member_mismatch')

    os.replace(tmp, out_zip)
    return {
        'filename': out_zip.name,
        'sha256': sha256_file(out_zip),
        'size_bytes': out_zip.stat().st_size,
        'members': len(members),
        'icons': len(icons),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-release-zip', type=Path, required=True)
    parser.add_argument('--expected-release-sha256', default=None)
    parser.add_argument('--origin-version', default='0.8.15')
    parser.add_argument('--from-skill-dir', type=Path, required=True)
    parser.add_argument('--out-dir', type=Path, required=True)
    parser.add_argument('--manifest-out', type=Path, default=ROOT / 'release/runtime-inputs.json')
    parser.add_argument('--release-tag', default='runtime-inputs-v1')
    parser.add_argument('--runtime-revision', default='r1')
    parser.add_argument('--skill-version', default='v1')
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    runtime_zip = out_dir / f'maauma-runtime-base-{args.origin_version}-{args.runtime_revision}.zip'
    skill_zip = out_dir / f'maauma-skill-assets-{args.skill_version}.zip'

    rb_info = extract_runtime_base(
        args.from_release_zip,
        runtime_zip,
        args.expected_release_sha256,
        args.origin_version,
    )
    sa_info = extract_skill_assets(args.from_skill_dir, skill_zip)

    manifest = {
        'schema_version': 'maauma.runtime_inputs.v1',
        'release_tag': args.release_tag,
        'runtime_base': rb_info,
        'skill_assets': sa_info,
    }
    args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
    args.manifest_out.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
        newline='\n',
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
