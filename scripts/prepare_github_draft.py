"""Stage release assets (full + source + 24 deltas) and optionally upload a GitHub Draft."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.request import Request, urlopen

REPO = 'Chuanye-0v0/MaaUma-Base'
COS_ORIGIN = 'https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com'
MIRRORCHYAN_URL = 'https://mirrorchyan.com/zh/projects?rid=MaaUma-Base'


def _sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _download_urls(version: str, base_file: str, repo: str = REPO) -> dict[str, str]:
    releases = f'https://github.com/{repo}/releases'
    return {
        'domestic': f'{COS_ORIGIN}/public/{version}/{base_file}',
        'github': f'{releases}/download/v{version}/{base_file}',
        'notes': f'{releases}/tag/v{version}',
        'checksums': f'{releases}/download/v{version}/SHA256SUMS.txt',
    }


def _domestic_size(url: str) -> int:
    with urlopen(Request(url, method='HEAD'), timeout=15) as response:
        return int(response.headers['Content-Length'])


def sync_public_catalogs(root: Path, release: dict) -> dict:
    """Publish both public channels only after GitHub and the new baseline agree."""
    tag = release['tag_name']
    if (release['draft'] or release['prerelease'] or not release['published_at']
            or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag)):
        return {'changed': False, 'reason': 'not_stable'}
    version = tag[1:]
    folder = root / 'release'
    store = _read_json(folder / 'baselines.json')
    versions = store['versions']
    if version not in versions:
        return {'changed': False, 'reason': 'waiting_for_baseline'}
    window = sorted(versions, key=lambda v: tuple(map(int, v.split('.'))), reverse=True)
    if window[0] != version:
        return {'changed': False, 'reason': 'older_version'}
    if len(window) != 13 or store.get('window_size') != 12:
        raise ValueError('incomplete_update_window')
    items = {r['name']: r for r in release['assets'] if r.get('state') == 'uploaded'}
    if len(items) != len(release['assets']):
        raise ValueError('release_assets_ambiguous')
    origin = 'https://maauma-community-updates.2234198378.workers.dev/v1/public'
    full_name = f'maauma-community-{version}-windows-x64.zip'
    def asset(name):
        row = items.get(name, {})
        digest, size = row.get('digest'), row.get('size')
        if (not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
                or type(size) is not int or not 0 < size <= 2**31):
            raise ValueError('release_asset_missing_or_invalid:' + name)
        return dict(product_id='umaa-public', version=version, sha256=digest[7:], size_bytes=size,
                    public_download_url=f'{COS_ORIGIN}/public/{version}/{name}')
    full = asset(full_name)
    if full['sha256'] != versions[version]['source_sha256']:
        raise ValueError('release_package_baseline_mismatch')
    notes = ' '.join(line[2:].strip() for line in release['body'].splitlines() if line.startswith('- '))
    if not notes or len(notes) > 16000:
        raise ValueError('release_notes_invalid')
    output = {}
    for channel in ('stable', 'preview'):
        asset_id = int(full['sha256'][:13], 16) or 1
        base = dict(full, channel=channel, platform='windows-x64', notes=notes,
                    url=f'{origin}/downloads/{asset_id}')
        patches = {}
        for previous in window[1:]:
            edge = f'base:{previous}:{version}:{version}:{channel}'
            key = 'fp_' + hashlib.sha256(edge.encode()).hexdigest()[:32]
            suffix = '-stable' if channel == 'stable' else ''
            patch = asset(f'maauma-community-{previous}-to-{version}{suffix}.zip')
            a = versions[previous]['source_manifest_sha256']
            b = versions[version]['source_manifest_sha256']
            if (not all(re.fullmatch('[0-9a-f]{64}', h) for h in (a, b))
                    or patch['size_bytes'] >= full['size_bytes']):
                raise ValueError('release_patch_invalid')
            patches[previous] = dict(patch, channel=channel, schema_version='maauma.file_patch.v1',
                transfer='file_patch', component_id='base', patch_id=key, from_version=previous,
                base_version=version, from_manifest_sha256=a, target_manifest_sha256=b,
                target_archive_sha256=full['sha256'], url=f'{origin}/patches/{key}/download')
        data = dict(ok=True, schema_version='maauma.public_catalog.v1', channel=channel,
                    base=base, components=[], patches=patches)
        path = folder / f'github-{channel}.json'
        # This is a review date, not an expiry. Never remove a legacy route on a timer.
        if version == '0.8.43':
            started = datetime.fromisoformat(release['published_at'].replace('Z', '+00:00'))
            if started.tzinfo is None:
                raise ValueError('missing_release_timezone')
            data['cos_transition'] = dict(first_version=version, published_at=release['published_at'],
                review_after=(started.astimezone(timezone.utc)+timedelta(days=14)).isoformat(),
                policy='keep_until_manual_review')
        elif path.exists():
            prior = _read_json(path).get('cos_transition')
            if prior:
                data['cos_transition'] = prior
        output[path] = (json.dumps(data, ensure_ascii=False, indent=2)+'\n').encode()
    changed = []
    for path, data in output.items():
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)
            changed.append(path.name)
    return {'changed': bool(changed), 'files': changed, 'tag': tag}


_UPDATE_GUIDE = (
    '**已安装 0.8 系列？优先在客户端更新。** 打开「系统设置 → 更新与反馈」，点击「检查并准备更新」。'
    '默认优先下载增量补丁，没有匹配的补丁时自动下载完整包。任务结束后点击「安装并重开」。'
)


def _windows_downloads(urls: dict[str, str]) -> str:
    return (
        f"[Windows x64 完整包（GitHub）]({urls['github']}) · [SHA-256 校验]({urls['checksums']})"
    )


def sync_readme(root: Path, release: dict) -> dict:
    """Only advertise a published stable release with both download sources ready."""
    tag = release['tag_name']
    if (release['draft'] or release['prerelease'] or not release['published_at']
            or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag)):
        return {'changed': False, 'reason': 'not_stable'}
    version = tag[1:]
    # The post-release baseline commit can arrive after the publication event.
    baseline = _read_json(root / 'release/baselines.json')['versions'].get(version)
    if baseline is None:
        return {'changed': False, 'reason': 'waiting_for_baseline', 'tag': tag}
    path = root / 'README.md'
    text = path.read_text(encoding='utf-8')
    block = r'(?ms)^<!-- stable-downloads -->\n(.*?)\n<!-- /stable-downloads -->$'
    matches = list(re.finditer(block, text))
    if len(matches) != 1:
        raise ValueError('readme_download_block_missing_or_duplicate')
    current = re.match(r'\*\*社区版 v([0-9]+\.[0-9]+\.[0-9]+)\*\*', matches[0][1])
    if not current:
        raise ValueError('readme_download_version_missing')
    if tuple(map(int, version.split('.'))) < tuple(map(int, current[1].split('.'))):
        return {'changed': False, 'reason': 'older_version', 'tag': tag}
    name = f'maauma-community-{version}-windows-x64.zip'
    assets = {a['name']: a for a in release['assets'] if a['state'] == 'uploaded' and a['size'] > 0}
    if name not in assets or 'SHA256SUMS.txt' not in assets:
        raise ValueError('release_download_assets_missing')
    if assets[name]['digest'] != 'sha256:' + baseline['source_sha256']:
        raise ValueError('release_package_baseline_mismatch')
    urls = _download_urls(version, name)
    if _domestic_size(urls['domestic']) != assets[name]['size']:
        raise ValueError('domestic_package_size_mismatch')
    links = (
        f"**社区版 {tag}** · [更新说明]({urls['notes']})\n\n"
        f"{_UPDATE_GUIDE}\n\n"
        f"**首次安装或手动迁移**　{_windows_downloads(urls)}\n\n"
        "<details>\n<summary>GitHub 完整包下载失败？展开备用下载</summary>\n\n"
        f"可改用[国内备用完整包]({urls['domestic']})。两个下载地址提供同一份文件。\n\n"
        "</details>"
    )
    start, end = matches[0].span(1)
    changed = text[start:end] != links
    if changed:
        path.write_text(text[:start] + links + text[end:], encoding='utf-8', newline='\n')
    return {'changed': changed, 'tag': tag}


def _render_release_notes(version: str, tag: str, base_file: str, notes: list[str], repo: str = REPO) -> str:
    urls = _download_urls(version, base_file, repo)
    bullets = '\n'.join('- ' + n for n in notes)
    return (
        f'# MaaUma {tag}\n\n'
        f'{_UPDATE_GUIDE}\n\n'
        '## 本次更新\n\n'
        f'{bullets}\n\n'
        '## 首次安装或手动迁移\n\n'
        f'{_windows_downloads(urls)}\n\n'
        '将完整包解压到新目录，双击「打开MaaUma.cmd」。请勿手动解压增量补丁覆盖安装目录。\n\n'
        f"如果 GitHub 完整包下载失败，可改用[国内备用完整包]({urls['domestic']})。\n\n"
        'MaaUma 免费使用，CDK 可留空。镜像首次同步需要一些时间。\n\n'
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

    sub.add_parser('sync-readme', help='Sync the README with the published stable release')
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
    elif args.action == 'sync-readme':
        latest = json.loads(_gh('api', f'repos/{REPO}/releases/latest', timeout=30))
        root = Path(__file__).resolve().parents[1]
        res = sync_readme(root, latest)
        res['catalogs'] = sync_public_catalogs(root, latest)
    else:
        res = publish_draft(stage_dir=args.stage_dir, version=args.version, repo=args.repo)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
