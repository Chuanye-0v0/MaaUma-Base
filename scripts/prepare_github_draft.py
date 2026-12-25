"""Stage release assets (full + source + 24 deltas) and optionally upload a GitHub Draft."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

REPO = 'Chuanye-0v0/MaaUma-Base'
COS_ORIGIN = 'https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com'
MIRRORCHYAN_URL = 'https://mirrorchyan.com/zh/projects?rid=MaaUma-Base'


def _sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _render_release_notes(version: str, tag: str, base_file: str, notes: list[str], repo: str = REPO) -> str:
    bullets = '\n'.join('- ' + n for n in notes)
    return (
        f'# MaaUma {tag}\n\n'
        f'[Windows x64 完整包](https://github.com/{repo}/releases/download/{tag}/{base_file})'
        f' · [国内完整包]({COS_ORIGIN}/public/{version}/{base_file})'
        f' · [SHA-256 校验](https://github.com/{repo}/releases/download/{tag}/SHA256SUMS.txt)\n\n'
        f'## 更新与反馈\n\n'
        f'{bullets}\n\n'
        '镜像首次同步需要一些时间。CDK 可留空，MaaUma 免费使用。'
        '已经在使用 0.8 系列的用户，可在「系统设置 → 更新与反馈」检查更新，停止任务后安装重开。\n\n'
        '首次使用请选择 Windows x64 完整包，解压到新目录后双击「打开MaaUma.cmd」。'
        '增量附件由更新器选择和校验，请勿手动解压覆盖安装目录。\n\n'
        f'[已有 Mirror酱 CDK? 前往 Mirror酱 高速下载]({MIRRORCHYAN_URL})\n'
    )


def stage_assets(
    *,
    version: str,
    full_zip: Path,
    source_zip: Path,
    patches_dir: Path,
    notes_file: Path,
    stage_dir: Path,
    repo: str = REPO,
) -> dict:
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}(?:-beta\.[1-9][0-9]*)?', version):
        raise ValueError(f'invalid_version:{version}')
    tag = 'v' + version
    base_file = f'maauma-community-{version}-windows-x64.zip'
    source_file = f'maauma-community-{version}-source.zip'

    notes_doc = _read_json(notes_file)
    if notes_doc.get('version') != version or not isinstance(notes_doc.get('notes'), list) or not notes_doc['notes']:
        raise ValueError(f'release_notes_mismatch:{notes_file}')

    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)

    full_dst = stage_dir / base_file
    src_dst = stage_dir / source_file
    shutil.copy2(full_zip, full_dst)
    shutil.copy2(source_zip, src_dst)

    delta_names: list[str] = []
    for manifest_name in ('patches.json', 'patches-stable.json'):
        matrix = _read_json(patches_dir / manifest_name)
        for _from_ver, item in sorted(matrix.items()):
            fname = item['file']
            src_delta = patches_dir / fname
            if not src_delta.is_file():
                raise ValueError(f'missing_delta_zip:{fname}')
            dst_delta = stage_dir / fname
            shutil.copy2(src_delta, dst_delta)
            actual = _sha256_file(dst_delta)
            if actual != item['entry']['sha256'] or dst_delta.stat().st_size != item['entry']['size_bytes']:
                raise ValueError(f'delta_digest_mismatch:{fname}')
            delta_names.append(fname)

    ordered = [base_file, source_file] + sorted(set(delta_names))
    digests = {name: _sha256_file(stage_dir / name) for name in ordered}
    sums_text = ''.join(f'{digests[n]}  {n}\n' for n in ordered)
    (stage_dir / 'SHA256SUMS.txt').write_text(sums_text, encoding='utf-8', newline='\n')

    notes_md = _render_release_notes(version, tag, base_file, notes_doc['notes'], repo=repo)
    notes_out = stage_dir / 'RELEASE.md'
    notes_out.write_text(notes_md, encoding='utf-8', newline='\n')

    report = {
        'ok': True,
        'tag': tag,
        'version': version,
        'prerelease': '-beta.' in version,
        'assets_count': len(ordered) + 1,  # + SHA256SUMS.txt
        'delta_count': len(set(delta_names)),
        'digests': digests,
        'sums_sha256': _sha256_file(stage_dir / 'SHA256SUMS.txt'),
        'notes_file': str(notes_out),
    }
    return report


def _gh(*args: str, timeout: int = 300) -> str:
    res = subprocess.run(['gh', *args], capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f'gh_failed:{args[0]}:{res.returncode}:{res.stderr.strip()[:300]}')
    return res.stdout


def _gh_release_or_none(tag: str, repo: str) -> dict | None:
    res = subprocess.run(
        ['gh', 'release', 'view', tag, '-R', repo, '--json', 'tagName,isDraft,isPrerelease,assets'],
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=30,
    )
    if res.returncode != 0:
        return None
    return json.loads(res.stdout)


def publish_draft(*, stage_dir: Path, version: str, repo: str = REPO) -> dict:
    tag = 'v' + version
    prerelease = '-beta.' in version
    sums_path = stage_dir / 'SHA256SUMS.txt'
    notes_path = stage_dir / 'RELEASE.md'
    if not sums_path.is_file() or not notes_path.is_file():
        raise ValueError('staged_sums_or_notes_missing')

    expected: dict[str, str] = {}
    for line in sums_path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        sha, fname = line.split()
        expected[fname] = sha.lower()
    expected['SHA256SUMS.txt'] = _sha256_file(sums_path)

    existing = _gh_release_or_none(tag, repo)
    if existing is not None:
        if not existing.get('isDraft'):
            raise RuntimeError('refusing_to_modify_published_release')
        _gh('release', 'edit', tag, '-R', repo, '--draft=true',
            f'--prerelease={"true" if prerelease else "false"}',
            '--title', f'MaaUma {tag}', '--notes-file', str(notes_path), timeout=60)
    else:
        cmd = ['release', 'create', tag, '-R', repo, '--draft', '--verify-tag',
               '--title', f'MaaUma {tag}', '--notes-file', str(notes_path)]
        if prerelease:
            cmd.append('--prerelease')
        _gh(*cmd, timeout=60)

    def upload_one(fname: str) -> None:
        fpath = stage_dir / fname
        for attempt in range(3):
            try:
                _gh('release', 'upload', tag, str(fpath), '-R', repo, '--clobber', timeout=1200)
                return
            except RuntimeError:
                if attempt == 2:
                    raise
                time.sleep(2)

    names_sorted = sorted(expected, key=lambda n: -(stage_dir / n).stat().st_size)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(upload_one, names_sorted))

    expected_digests = {k: 'sha256:' + v for k, v in expected.items()}
    final = None
    uploaded: dict[str, str | None] = {}
    for attempt in range(6):
        final = _gh_release_or_none(tag, repo)
        if final is not None:
            assets = final.get('assets', [])
            uploaded = {a['name']: a.get('digest') for a in assets if a.get('state') == 'uploaded'}
            if len(assets) >= len(expected) and all(uploaded.get(k) for k in expected):
                break
        if attempt < 5:
            time.sleep(2)
    if final is None or not final.get('isDraft') or bool(final.get('isPrerelease')) != prerelease:
        raise RuntimeError('draft_release_final_state_invalid')
    if uploaded != expected_digests:
        raise RuntimeError('draft_release_asset_digest_mismatch')
    return {
        'ok': True,
        'tag': tag,
        'is_draft': True,
        'is_prerelease': prerelease,
        'assets_verified': len(uploaded),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)

    st = sub.add_parser('stage')
    st.add_argument('--version', required=True)
    st.add_argument('--full-zip', type=Path, required=True)
    st.add_argument('--source-zip', type=Path, required=True)
    st.add_argument('--patches-dir', type=Path, required=True)
    st.add_argument('--notes-file', type=Path, required=True)
    st.add_argument('--stage-dir', type=Path, required=True)
    st.add_argument('--repo', default=REPO)

    pub = sub.add_parser('publish-draft')
    pub.add_argument('--stage-dir', type=Path, required=True)
    pub.add_argument('--version', required=True)
    pub.add_argument('--repo', default=REPO)

    args = parser.parse_args()
    if args.action == 'stage':
        res = stage_assets(
            version=args.version,
            full_zip=args.full_zip,
            source_zip=args.source_zip,
            patches_dir=args.patches_dir,
            notes_file=args.notes_file,
            stage_dir=args.stage_dir,
            repo=args.repo,
        )
    else:
        res = publish_draft(stage_dir=args.stage_dir, version=args.version, repo=args.repo)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
