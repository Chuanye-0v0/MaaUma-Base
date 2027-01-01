"""Offline unit tests for the braked tag-triggered draft release pipeline."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_release_patches as brp
import check_source as cs
import prepare_github_draft as pgd


def _make_png(width: int = 16, height: int = 16, pad_bytes: int = 0) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    raw = b'\x00' * pad_bytes
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', raw) + chunk(b'IEND', b'')


class TagReleasePipelineTests(unittest.TestCase):
    def test_release_metadata_lists_one_current_n1_and_preserves_frozen_files(self):
        import build
        meta = build.uaf_release_metadata()
        key = 'uaf.n1l.reserve'
        self.assertEqual(meta['uaf_strategy_options']['regular'].count(key), 1)
        self.assertNotIn(key, meta['uaf_strategy_options']['parent'])
        self.assertEqual(meta['uaf_strategy_ids']['regular'], 'uaf.r3.reserve')
        root = ROOT / 'pacer/backend/core'
        current = root / 'uaf_n1l_ace'
        self.assertIn(repr(meta['uaf_strategy_versions'][key]),
                      (current / 'identity.py').read_text(encoding='utf-8'))
        manifest = set(json.loads((ROOT / 'SOURCE-CONTENTS.json').read_bytes())['files'])
        for folder in (current, root / 'uaf_frozen/r2/uaf_n1l_ace'):
            self.assertTrue((folder / 'identity.py').is_file())
            for f in folder.iterdir():
                if f.suffix in ('.json', '.py'):
                    self.assertIn(f.relative_to(ROOT).as_posix(), manifest)

    def test_local_ocr_replay_logs_do_not_enter_source_archives(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('logs/numeric_ocr/sample.jsonl', 'backend/core/sample.py',
                         'backend/runs/support-card-library/catalog.json'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}', encoding='utf-8')
            self.assertEqual(cs._collect_source_files(root), [
                'backend/core/sample.py', 'backend/runs/support-card-library/catalog.json'])

    def test_approved_png_policy_accepts_valid_and_rejects_bad_entries(self):
        good = _make_png(32, 32)
        sha = hashlib.sha256(good).hexdigest()
        policy = {'max_size_bytes': 524288, 'max_width': 1440, 'max_height': 2560}
        manifest = {
            'backend/core/demo_task/assets/sample.png': {
                'sha256': sha,
                'size_bytes': len(good),
                'width': 32,
                'height': 32,
                'source': 'unit-test fixture',
            },
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', good, policy, manifest),
            (True, None),
        )
        # SkillLibrary PNGs are strictly forbidden in git.
        self.assertEqual(
            cs._validate_approved_png('gui/MFAAvalonia/Assets/SkillLibrary/10011.png', good, policy, manifest),
            (False, 'skill_library_png_forbidden'),
        )
        # Wrong hash.
        bad_hash_manifest = {
            'backend/core/demo_task/assets/sample.png': {**manifest['backend/core/demo_task/assets/sample.png'], 'sha256': '0' * 64},
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', good, policy, bad_hash_manifest),
            (False, 'png_manifest_hash_or_metadata_mismatch'),
        )
        # Missing provenance source.
        no_source = {
            'backend/core/demo_task/assets/sample.png': {**manifest['backend/core/demo_task/assets/sample.png'], 'source': ''},
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', good, policy, no_source),
            (False, 'png_missing_provenance'),
        )
        # Disguised non-PNG bytes.
        fake = b'not-a-png-file'
        fake_manifest = {
            'backend/core/demo_task/assets/sample.png': {
                'sha256': hashlib.sha256(fake).hexdigest(),
                'size_bytes': len(fake),
                'width': 32,
                'height': 32,
                'source': 'unit-test',
            },
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', fake, policy, fake_manifest),
            (False, 'png_invalid_header'),
        )
        # Oversized dimensions.
        huge_dim = _make_png(2000, 3000)
        huge_dim_manifest = {
            'backend/core/demo_task/assets/sample.png': {
                'sha256': hashlib.sha256(huge_dim).hexdigest(),
                'size_bytes': len(huge_dim),
                'width': 2000,
                'height': 3000,
                'source': 'unit-test',
            },
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', huge_dim, policy, huge_dim_manifest),
            (False, 'png_dimensions_out_of_policy'),
        )
        # Oversized byte length.
        oversized = _make_png(32, 32, pad_bytes=524300)
        oversized_manifest = {
            'backend/core/demo_task/assets/sample.png': {
                'sha256': hashlib.sha256(oversized).hexdigest(),
                'size_bytes': len(oversized),
                'width': 32,
                'height': 32,
                'source': 'unit-test',
            },
        }
        self.assertEqual(
            cs._validate_approved_png('backend/core/demo_task/assets/sample.png', oversized, policy, oversized_manifest),
            (False, 'png_size_out_of_policy'),
        )

    def test_baselines_roundtrip_and_window_selection(self):
        invs = {}
        metas = {}
        for i in range(1, 16):
            ver = f'0.8.{i}'
            msha = hashlib.sha256(ver.encode()).hexdigest()
            invs[ver] = {
                'public-package-manifest.json': {'sha256': msha, 'size_bytes': 100 + i},
                'shared.txt': {'sha256': 'a' * 64, 'size_bytes': 42},
            }
            metas[ver] = {'source_sha256': 'b' * 64, 'source_manifest_sha256': msha}
        store = brp.encode_baselines(invs, metas, window_size=12)
        for ver, expected in invs.items():
            self.assertEqual(brp.decode_baseline(store, ver), expected)
        win_stable = brp.select_window(store, '0.8.16', 12)
        self.assertEqual(len(win_stable), 12)
        self.assertEqual(win_stable[0], '0.8.15')
        self.assertEqual(win_stable[-1], '0.8.4')
        win_beta = brp.select_window(store, '0.8.16-beta.1', 12)
        self.assertEqual(win_beta, win_stable)
        # Re-checking seeded repo baselines.json.
        seeded = json.loads((ROOT / 'release/baselines.json').read_text(encoding='utf-8'))
        self.assertEqual(seeded['schema_version'], 'maauma.release_baselines.v1')
        versions = sorted(seeded['versions'], key=brp._version_key, reverse=True)
        self.assertEqual(seeded['window_size'], 12)
        self.assertGreaterEqual(len(versions), 13)
        # The baseline rolls forward after each release. Check the exact prior
        # window and the next candidate without pinning a retired patch.
        latest = versions[0]
        self.assertEqual(brp.select_window(seeded, latest, 12), versions[1:13])
        prefix, patch_number = latest.split('-')[0].rsplit('.', 1)
        target = f'{prefix}.{int(patch_number) + 1}'
        for tag in (target, target + '-beta.1'):
            self.assertEqual(brp.select_window(seeded, tag, 12), versions[:12])

    def test_prepare_github_draft_stage_and_refuses_published_release(self):
        with TemporaryDirectory() as tmp:
            t = Path(tmp)
            full_zip = t / 'maauma-community-0.8.16-windows-x64.zip'
            src_zip = t / 'maauma-community-0.8.16-source.zip'
            delta_dir = t / 'deltas'
            stage_dir = t / 'stage'
            delta_dir.mkdir()
            with ZipFile(full_zip, 'w') as zf:
                zf.writestr('a.txt', b'full')
            with ZipFile(src_zip, 'w') as zf:
                zf.writestr('b.txt', b'src')
            dp = delta_dir / 'maauma-community-0.8.15-to-0.8.16.zip'
            ds = delta_dir / 'maauma-community-0.8.15-to-0.8.16-stable.zip'
            with ZipFile(dp, 'w') as zf:
                zf.writestr('p.txt', b'preview')
            with ZipFile(ds, 'w') as zf:
                zf.writestr('s.txt', b'stable')
            (delta_dir / 'patches.json').write_text(json.dumps({
                '0.8.15': {'file': dp.name, 'entry': {'sha256': pgd._sha256_file(dp), 'size_bytes': dp.stat().st_size}}
            }), encoding='utf-8')
            (delta_dir / 'patches-stable.json').write_text(json.dumps({
                '0.8.15': {'file': ds.name, 'entry': {'sha256': pgd._sha256_file(ds), 'size_bytes': ds.stat().st_size}}
            }), encoding='utf-8')
            notes_file = t / 'notes.json'
            notes_file.write_text(json.dumps({'version': '0.8.16', 'notes': ['测试说明']}), encoding='utf-8')

            rep = pgd.stage_assets(
                version='0.8.16',
                full_zip=full_zip,
                source_zip=src_zip,
                patches_dir=delta_dir,
                notes_file=notes_file,
                stage_dir=stage_dir,
            )
            self.assertTrue(rep['ok'])
            self.assertEqual(rep['delta_count'], 2)
            self.assertEqual(rep['assets_count'], 5)
            sums_lines = (stage_dir / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(sums_lines), 4)
            self.assertTrue(sums_lines[0].endswith(full_zip.name))
            self.assertTrue(sums_lines[1].endswith(src_zip.name))
            release_md = (stage_dir / 'RELEASE.md').read_text(encoding='utf-8')
            urls = pgd._download_urls('0.8.16', full_zip.name)
            self.assertLess(release_md.index('检查并准备更新'), release_md.index('增量补丁'))
            self.assertLess(release_md.index('安装并重开'), release_md.index(urls['github']))
            self.assertLess(release_md.index(urls['github']), release_md.index(urls['domestic']))
            self.assertIn('GitHub 完整包下载失败', release_md)
            self.assertEqual(release_md.count(urls['domestic']), 1)
            self.assertIn(urls['checksums'], release_md)
            # Both the catalog and the publisher read every "- " line as a change.
            self.assertEqual([s[2:] for s in release_md.splitlines() if s.startswith('- ')],
                             json.loads(notes_file.read_text(encoding='utf-8'))['notes'])
            self.assertIn('https://mirrorchyan.com/zh/projects?rid=MaaUma-Base', release_md)
            self.assertIn('已有 Mirror酱 CDK? 前往 Mirror酱 高速下载', release_md)

            with patch.object(pgd, '_gh_release_or_none', return_value={'tagName': 'v0.8.16', 'isDraft': False}):
                with self.assertRaisesRegex(RuntimeError, 'refusing_to_modify_published_release'):
                    pgd.publish_draft(stage_dir=stage_dir, version='0.8.16')

    def test_readme_sync_only_updates_latest_verified_stable_links(self):
        with TemporaryDirectory() as tmp, patch.object(pgd, '_domestic_size', return_value=42) as size:
            root = Path(tmp)
            (root / 'release').mkdir()
            baseline = root / 'release/baselines.json'
            path = root / 'README.md'
            original = ('# MaaUma\n\n<!-- stable-downloads -->\n**社区版 v0.8.9**　old\n'
                        '<!-- /stable-downloads -->\n\nHistory v0.8.9\n')
            path.write_text(original, encoding='utf-8')
            name = 'maauma-community-0.8.10-windows-x64.zip'
            release = dict(tag_name='v0.8.10', draft=False, prerelease=False, published_at='2026-12-01',
                           assets=[dict(name=name, size=42, state='uploaded', digest='sha256:abc'),
                                   dict(name='SHA256SUMS.txt', size=32, state='uploaded')])
            for fields in (dict(draft=True), dict(prerelease=True), dict(published_at=None),
                           dict(tag_name='v0.8.10-beta.1')):
                self.assertFalse(pgd.sync_readme(root, dict(release, **fields))['changed'])
            baseline.write_text('{"versions":{}}')
            self.assertEqual(pgd.sync_readme(root, release)['reason'], 'waiting_for_baseline')
            baseline.write_text('{"versions":{"0.8.10":{"source_sha256":"abc"},"0.8.9":{}}}')
            with self.assertRaisesRegex(ValueError, 'assets_missing'):
                pgd.sync_readme(root, dict(release, assets=release['assets'][:1]))
            with self.assertRaisesRegex(ValueError, 'baseline_mismatch'):
                pgd.sync_readme(root, dict(release, assets=release['assets'] + [dict(release['assets'][0], digest='bad')]))
            size.assert_not_called()
            size.return_value = 41
            with self.assertRaisesRegex(ValueError, 'size_mismatch'):
                pgd.sync_readme(root, release)
            self.assertEqual(path.read_text(encoding='utf-8'), original)
            size.return_value = 42
            self.assertTrue(pgd.sync_readme(root, release)['changed'])
            updated = path.read_text(encoding='utf-8')
            self.assertTrue(updated.endswith('History v0.8.9\n'))
            self.assertIn('**社区版 v0.8.10**', updated)
            urls = pgd._download_urls('0.8.10', name)
            for url in urls.values():
                self.assertEqual(updated.count(url), 1)
            visible, fallback = updated.split('<details>')
            self.assertLess(visible.index('检查并准备更新'), visible.index(urls['github']))
            self.assertIn('增量补丁', visible)
            self.assertIn('安装并重开', visible)
            self.assertNotIn(urls['domestic'], visible)
            self.assertIn(urls['domestic'], fallback.split('</details>')[0])
            self.assertFalse(pgd.sync_readme(root, release)['changed'])
            self.assertEqual(pgd.sync_readme(root, dict(release, tag_name='v0.8.9'))['reason'], 'older_version')
            for broken in (updated + updated, '# Missing'):
                path.write_text(broken, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'block_missing_or_duplicate'):
                    pgd.sync_readme(root, release)
                self.assertEqual(path.read_text(encoding='utf-8'), broken)

    def test_workflow_brake_guards_present(self):
        draft_wf = (ROOT / '.github/workflows/maauma_draft_release.yml').read_text(encoding='utf-8')
        self.assertIn("tags:\n      - 'v*'", draft_wf)
        self.assertIn('publish-draft', draft_wf)
        self.assertIn('build-and-rehearse', draft_wf)
        self.assertIn('check_source.py --verify-inventory', draft_wf)
        mirror_wf = (ROOT / '.github/workflows/mirrorchyan_release.yml').read_text(encoding='utf-8')
        self.assertIn('!github.event.release.draft', mirror_wf)
        self.assertIn("startsWith(github.event.release.tag_name, 'v')", mirror_wf)


if __name__ == '__main__':
    unittest.main()
