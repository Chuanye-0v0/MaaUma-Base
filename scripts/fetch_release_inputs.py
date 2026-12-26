"""Fetch and SHA-256-verify pinned runtime, skill and race artwork, and previous release zip."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

REPO = 'Chuanye-0v0/MaaUma-Base'


def _sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _verify(path: Path, expected_sha: str, expected_size: int | None, label: str) -> None:
    if not path.is_file():
        raise ValueError(f'missing_input:{label}:{path}')
    actual_sha = _sha256_file(path)
    if actual_sha != expected_sha.lower():
        raise ValueError(f'input_sha_mismatch:{label}:expected={expected_sha.lower()},actual={actual_sha}')
    if expected_size is not None and path.stat().st_size != int(expected_size):
        raise ValueError(f'input_size_mismatch:{label}:expected={expected_size},actual={path.stat().st_size}')


def _version_key(ver: str) -> tuple:
    base, _, pre = ver.partition('-')
    nums = tuple(int(p) for p in base.split('.'))
    if not pre:
        return (nums, 1, 0)
    pre_num = int(pre.split('.')[-1]) if pre.split('.')[-1].isdigit() else 0
    return (nums, 0, pre_num)


def _download_asset(tag: str, pattern: str, dest_dir: Path, repo: str) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ['gh', 'release', 'download', tag, '-R', repo, '-p', pattern, '-D', str(dest_dir), '--clobber'],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-inputs', type=Path, required=True)
    parser.add_argument('--baselines', type=Path, required=True)
    parser.add_argument('--target-version', required=True)
    parser.add_argument('--out-dir', type=Path, required=True)
    parser.add_argument('--repo', default=REPO)
    parser.add_argument('--local-inputs-dir', type=Path, default=None)
    parser.add_argument('--local-prev-zip', type=Path, default=None)
    args = parser.parse_args()

    ri = json.loads(args.runtime_inputs.read_text(encoding='utf-8-sig'))
    bl = json.loads(args.baselines.read_text(encoding='utf-8-sig'))
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    rb = ri['runtime_base']
    sa = ri['skill_assets']
    race = ri['race_titles']
    ri_tag = ri['release_tag']

    rb_path = out_dir / rb['filename']
    sa_path = out_dir / sa['filename']
    race_path = out_dir / race['filename']

    if args.local_inputs_dir:
        shutil.copy2(args.local_inputs_dir / rb['filename'], rb_path)
        shutil.copy2(args.local_inputs_dir / sa['filename'], sa_path)
        shutil.copy2(args.local_inputs_dir / race['filename'], race_path)
    else:
        _download_asset(ri_tag, rb['filename'], out_dir, args.repo)
        _download_asset(ri_tag, sa['filename'], out_dir, args.repo)
        _download_asset(ri_tag, race['filename'], out_dir, args.repo)

    _verify(rb_path, rb['sha256'], rb.get('size_bytes'), 'runtime_base')
    _verify(sa_path, sa['sha256'], sa.get('size_bytes'), 'skill_assets')

    _verify(race_path, race['sha256'], race['size_bytes'], 'race_titles')

    older = [v for v in bl['versions'] if _version_key(v) < _version_key(args.target_version)]
    if not older:
        raise ValueError('no_previous_baseline_version')
    prev_ver = max(older, key=_version_key)
    prev_meta = bl['versions'][prev_ver]
    prev_name = f'maauma-community-{prev_ver}-windows-x64.zip'
    prev_path = out_dir / prev_name

    if args.local_prev_zip:
        shutil.copy2(args.local_prev_zip, prev_path)
    else:
        _download_asset('v' + prev_ver, prev_name, out_dir, args.repo)

    _verify(prev_path, prev_meta['source_sha256'], None, 'previous_release')

    print(json.dumps({
        'ok': True,
        'runtime_base': str(rb_path),
        'skill_assets': str(sa_path),
        'race_titles': str(race_path),
        'previous_version': prev_ver,
        'previous_zip': str(prev_path),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
