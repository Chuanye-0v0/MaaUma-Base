"""Offline UAF capture, retention and event-title tests. No device transport."""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime import device
from core.career_runtime.screen import Halt, Page
from core.portable_capture import resolve_mumu_instance_index
from core.uaf_cn import events


class CaptureTests(unittest.TestCase):
    def setUp(self):
        # Never resolve or invoke an installed executable.
        self.dev = device.Device.__new__(device.Device)
        self.dev.log = Mock()
        self.dev.raw = True
        self.dev.size = self.dev.last_frame = None
        self.dev.action_count = 0
        self.dev._run = Mock()

    def test_read_only_raw_and_png_do_not_check_focus_but_inputs_do(self):
        raw = struct.pack('<III', 720, 1280, 1) + bytes(720 * 1280 * 4)
        png = cv2.imencode('.png', np.zeros((1280, 720, 3), np.uint8))[1].tobytes()
        self.dev.foreground = Mock()
        self.dev._run.side_effect = [raw, b'', b'invalid', png, b'']
        self.assertEqual(self.dev.capture().shape, (1280, 720, 3))
        self.dev.foreground.assert_not_called()
        self.dev.tap('choice', 100, 200)
        self.dev.foreground.assert_called_once_with()
        self.dev.foreground.reset_mock()
        self.assertEqual(self.dev.capture().shape, (1280, 720, 3))
        self.dev.foreground.assert_not_called()
        self.dev.swipe('scroll', 50, 600, 50, 200)
        self.dev.foreground.assert_called_once_with()
        self.assertEqual([c.args[:3] for c in self.dev._run.call_args_list], [
            ('exec-out', 'screencap'), ('shell', 'input', 'tap'),
            ('exec-out', 'screencap'), ('exec-out', 'screencap', '-p'), ('shell', 'input', 'swipe')])

    def test_native_menu_waits_for_render_never_repeats_input(self):
        dev=self.dev
        dev.size=(720,1280)
        dev.capture_backend='mumu-ipc'
        dev.foreground=Mock()
        original=np.full((1280,720,3),100,np.uint8)
        sparkle=original.copy()
        sparkle[650:677,62:90]=255
        changed=original.copy()
        changed[180:990]=230
        dev.last_frame=original
        dev._grab_raw_frame=Mock(side_effect=[sparkle,original,changed,changed])
        dev.tap('consult-open',86,709)
        self.assertTrue(np.array_equal(dev.capture(),changed))
        self.assertEqual(dev.log.wait.call_count,2)
        self.assertEqual(dev.action_count,1)
        dev._run.assert_called_once_with('shell','input','tap',86,709)
        self.assertTrue(np.array_equal(dev.capture(),changed))
        self.assertEqual(dev.log.wait.call_count,2)

    def test_native_menu_bounded_wait_and_no_delay_for_confirm_or_fresh_view(self):
        dev=self.dev
        dev.size=(720,1280)
        dev.capture_backend='mumu-ipc'
        dev.foreground=Mock()
        first=np.zeros((1280,720,3),np.uint8)
        other=np.full_like(first,150)
        dev.last_frame=first
        dev._grab_raw_frame=Mock(side_effect=[first,first,first,first,other])
        dev.tap('train-menu',360,1000)
        self.assertIs(dev.capture(),first)
        self.assertEqual(dev.log.wait.call_count,2)
        dev.tap('consult-confirm',518,922)
        self.assertIs(dev.capture(),first)
        dev.tap('outing-menu',279,1122)
        self.assertIs(dev.capture(),other)
        self.assertEqual(dev.log.wait.call_count,2)
        self.assertEqual(dev.action_count,3)

    def test_wrong_package_or_payment_blocks_input(self):
        self.dev.size = (720, 1280)
        self.dev.last_frame = object()
        for focus in ('com.bilibili.umamusu/PayActivity', 'com.bilibili.umamusu/PaymentActivity',
                      'other.app/MainActivity'):
            with self.subTest(focus=focus):
                self.dev._run.reset_mock()
                self.dev._run.return_value = ('mCurrentFocus=Window{123 u0 ' + focus + '}').encode()
                with self.assertRaises(Halt):
                    self.dev.tap('choice', 150, 250)
                self.dev._run.assert_called_once_with('shell', 'dumpsys', 'window')
                self.assertEqual(self.dev.action_count, 0)

    def test_landscape_skip_still_checks_focus(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.dev._landscape_ocr = Mock(return_value=[])
        self.dev._run.return_value = b'mCurrentFocus=Window{123 u0 com.bilibili.umamusu/PayActivity}'
        with patch.object(device, 'landscape_skip_action', return_value=('skip', (1199, 655))):
            with self.assertRaises(Halt):
                self.dev._skip_landscape(frame)
        self.dev._run.assert_called_once_with('shell', 'dumpsys', 'window')


class FrameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'uaf-cn'
        self.root.mkdir()
        self.now = time.time()

    def sample(self, name, age, done=True):
        run = self.root / name
        frames = run / 'frames'
        frames.mkdir(parents=True)
        (frames / '000001-home-01.jpg').write_bytes(b'frame')
        (run / 'state.json').write_text(json.dumps({'done': done}), encoding='utf8')
        stamp = self.now - age
        os.utime(run, (stamp, stamp))
        return frames

    def test_jpeg_quality_defaults_and_explicit_override(self):
        log = device.Log(self.root / 'current', save_routine_frames=True)
        image = np.zeros((32, 32, 3), np.uint8)
        with patch.object(device.cv2, 'imencode', wraps=cv2.imencode) as encode:
            for tag, quality in [('train-01-0', 78), ('home-01', 78), ('confirm-race-11', 91),
                                 ('hold', 91), ('home', 91), ('landscape-timeout', 91)]:
                name = log.shot(image, tag)
                encode.assert_called_with('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, quality])
                self.assertTrue((log.shots / name).is_file())
            log.shot(image, 'train-01-1', quality=94)
            encode.assert_called_with('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 94])

    def test_error_only_default_skips_routine_writes_and_flushes_context_on_hold(self):
        log = device.Log(self.root / 'err_only')
        img1 = np.full((32, 32, 3), 10, np.uint8)
        img2 = np.full((32, 32, 3), 20, np.uint8)
        img3 = np.full((32, 32, 3), 30, np.uint8)
        err_img = np.full((32, 32, 3), 99, np.uint8)
        self.assertIsNone(log.shot(img1, 'home-01'))
        self.assertIsNone(log.shot(img2, 'train-01-0'))
        self.assertIsNone(log.shot(img3, 'train-01-1'))
        self.assertIsNone(log.shot(img3, 'rating'))
        self.assertFalse(log.shots.exists())
        scratch = log.shot(img1, 'trainee-candidate')
        self.assertEqual(scratch, '_trainee_candidate.jpg')
        self.assertTrue((log.shots / scratch).is_file())
        (log.shots / '_trainee_candidate.trainee-tokens.json').write_text('[]', encoding='utf-8')
        log.cleanup_scratch()
        self.assertFalse(log.shots.exists())
        log.shot(img2, 'train-02-0')
        log.shot(img3, 'train-02-1')
        saved = log.shot(err_img, 'hold')
        self.assertEqual(saved, '000003-hold.jpg')
        names = sorted(p.name for p in log.shots.glob('*.jpg'))
        self.assertEqual(names, ['000001-ctx-train-02-0.jpg', '000002-ctx-train-02-1.jpg', '000003-hold.jpg'])

    def test_native_capture_fast_path_and_automatic_adb_fallback(self):
        dev = device.Device.__new__(device.Device)
        dev.adb = self.root / 'MuMuPlayer' / 'nx_main' / 'adb.exe'
        dev.serial = '127.0.0.1:16384'
        dev.log = Mock()
        dev.raw = True
        dev.size = None
        dev.last_frame = None
        dev.action_count = 0
        dev._native_probed = True
        dev._logged_native_backend = False
        dev.capture_backend = 'adb'
        dev._run = Mock()
        native_frame = np.full((1280, 720, 3), 42, np.uint8)
        fake_native = Mock(backend='mumu-ipc')
        fake_native.read_image.return_value = native_frame
        dev._native = fake_native
        got = dev.capture()
        self.assertEqual(got.shape, (1280, 720, 3))
        self.assertEqual(dev.capture_backend, 'mumu-ipc')
        dev._run.assert_not_called()
        dev._run.return_value = b'mCurrentFocus=Window{1 u0 com.bilibili.umamusu/MainActivity}'
        dev.tap('ok', 100, 200)
        dev._run.assert_any_call('shell', 'dumpsys', 'window')
        # Fallback to adb exec-out screencap when native reader returns None
        fake_native.read_image.return_value = None
        dev._run.reset_mock()
        raw = struct.pack('<III', 720, 1280, 1) + bytes(720 * 1280 * 4)
        dev._run.return_value = raw
        got2 = dev.capture()
        self.assertEqual(got2.shape, (1280, 720, 3))
        self.assertEqual(dev.capture_backend, 'adb')
        dev._run.assert_called_once_with('exec-out', 'screencap')

    def test_readonly_foreground_reconnects_same_serial_once_without_resending_input(self):
        focus = b'mCurrentFocus=Window{1 u0 com.bilibili.umamusu/MainActivity}'
        def make_dev():
            dev = device.Device.__new__(device.Device)
            dev.serial = '127.0.0.1:16384'
            dev.log = Mock()
            dev.size = (720, 1280)
            dev.last_frame = np.zeros((1280, 720, 3), np.uint8)
            dev.action_count = 0
            dev.capture_backend = 'mumu-ipc'
            dev.ensure_connected = Mock()
            return dev

        # Case A: transient drop on foreground() reconnects once, then sends input once.
        dev = make_dev()
        dev._run = Mock(side_effect=[device.Hold('设备离线或命令失败，未切换实例'), focus, b''])
        dev.tap('view-race-result', 254, 1174)
        dev.ensure_connected.assert_called_once_with()
        calls = [c.args for c in dev._run.call_args_list]
        self.assertEqual(calls, [
            ('shell', 'dumpsys', 'window'),
            ('shell', 'dumpsys', 'window'),
            ('shell', 'input', 'tap', 254, 1174),
        ])

        # Case B: persistent offline raises Hold and never sends input.
        dev = make_dev()
        dev._run = Mock(side_effect=[device.Hold('设备离线或命令失败，未切换实例'), device.Hold('设备离线或命令失败，未切换实例')])
        with self.assertRaises(device.Hold):
            dev.tap('view-race-result', 254, 1174)
        dev.ensure_connected.assert_called_once_with()
        self.assertFalse(any(c.args[:2] == ('shell', 'input') for c in dev._run.call_args_list))

        # Case C: input tap failure itself is NEVER retried.
        dev = make_dev()
        dev._run = Mock(side_effect=[focus, device.Hold('设备离线或命令失败，未切换实例')])
        with self.assertRaises(device.Hold):
            dev.tap('view-race-result', 254, 1174)
        dev.ensure_connected.assert_not_called()
        input_calls = [c.args for c in dev._run.call_args_list if c.args[:2] == ('shell', 'input')]
        self.assertEqual(len(input_calls), 1)

    def test_resolve_mumu_instance_from_nemu_xml_and_port_formula(self):
        root = self.root / 'mumu_test'
        for idx, port in ((0, 16384), (3, 16999)):
            vm_dir = root / 'vms' / f'MuMuPlayer-12.0-{idx}'
            vm_dir.mkdir(parents=True)
            (vm_dir / f'MuMuPlayer-12.0-{idx}.nemu').write_text(
                f'<Machine><NAT><Forwarding name="ADB_PORT" proto="1" hostip="127.0.0.1" '
                f'hostport="{port}" guestport="5555"/></NAT></Machine>',
                encoding='utf-8',
            )
        self.assertEqual(resolve_mumu_instance_index(root, 16384), 0)
        self.assertEqual(resolve_mumu_instance_index(root, 16999), 3)
        formula_root = self.root / 'formula_only'
        self.assertEqual(resolve_mumu_instance_index(formula_root, 16384), 0)
        self.assertEqual(resolve_mumu_instance_index(formula_root, 16416), 1)
        self.assertEqual(resolve_mumu_instance_index(formula_root, 16480), 3)
        self.assertEqual(resolve_mumu_instance_index(formula_root, 5557), 1)

    def test_keep_recent_and_extra_unfinished_only_remove_old_jpegs(self):
        recent = [self.sample(f'new-{i}', 300+i, i % 2 == 0) for i in range(8)]
        unfinished = [self.sample(f'pending-{i}', 400+i, False) for i in range(4)]
        old = self.sample('past', 900)
        for name in ['plan.json', 'request.json', 'trace.jsonl', 'board-12.json', 'action-12.json']:
            (old.parent / name).write_bytes(b'keep')
        (old / 'keep.png').write_bytes(b'keep')
        (old / 'nested').mkdir()
        (old / 'nested' / 'keep.jpg').write_bytes(b'keep')
        stamp = self.now - 900
        os.utime(old.parent, (stamp, stamp))
        retained = {p: p.read_bytes() for p in old.parent.rglob('*')
                    if p.is_file() and p.name != '000001-home-01.jpg'}
        device.Log(self.root / 'current')
        for frames in recent + unfinished[:3]:
            self.assertTrue((frames / '000001-home-01.jpg').exists())
        self.assertFalse(unfinished[-1].exists())
        self.assertTrue((unfinished[-1].parent / 'state.json').is_file())
        self.assertFalse((old / '000001-home-01.jpg').exists())
        for path, content in retained.items():
            self.assertEqual(path.read_bytes(), content)

    def test_skip_current_recent_other_data_and_malformed_state(self):
        current = self.sample('current', 700)
        fresh = self.sample('fresh', 45)
        malformed = self.sample('broken', 900)
        (malformed.parent / 'state.json').write_text('{', encoding='utf8')
        unrelated = self.root / 'misc' / 'frames'
        unrelated.mkdir(parents=True)
        (unrelated / 'keep.jpg').touch()
        os.utime(unrelated.parent, (self.now-800, self.now-800))
        device.prune_old_run_frames(self.root, keep_recent=0, keep_unfinished=0, current_dir=current.parent)
        for frames in (current, fresh, malformed, unrelated):
            self.assertTrue(any(frames.glob('*.jpg')))

    def test_permission_errors_never_block_run(self):
        old = self.sample('older', 900)
        for method in ('iterdir', 'read_bytes', 'unlink', 'rmdir'):
            with self.subTest(method=method), patch.object(Path, method, side_effect=PermissionError):
                device.prune_old_run_frames(self.root, keep_recent=0)
        self.assertTrue(old.exists())
        with patch.object(device, 'prune_old_run_frames') as prune:
            device.Log(self.root.parent / 'unrelated')
            device.Log(self.root / 'current' / 'round-0002')
            prune.assert_not_called()
            device.Log(self.root / 'current')
            prune.assert_called_once_with(self.root, current_dir=self.root / 'current')

    @unittest.skipUnless(os.name == 'nt', 'Windows Device.owner lock')
    def test_active_owner_skipped_and_stale_file_is_harmless(self):
        frames = self.sample('17491-20261226-101500-000', 900)
        other = self.sample('17492-20261226-101500-000', 900)
        dev = device.Device.__new__(device.Device)
        dev.serial = '127.0.0.1:17491'
        dev.log = Mock(root=self.root / 'active')
        with dev.owner():
            device.prune_old_run_frames(self.root, keep_recent=0)
            self.assertTrue((frames / '000001-home-01.jpg').exists())
            self.assertFalse(other.exists())
        device.prune_old_run_frames(self.root, keep_recent=0)
        self.assertFalse(frames.exists())

    def test_multi_round_and_settlement_captures_pruned_keeping_json(self):
        old = self.sample('multi', 900, done=True).parent
        r2 = old / 'round-0002'
        (r2 / 'frames').mkdir(parents=True)
        (r2 / 'state.json').write_text(json.dumps({'done': True}), encoding='utf8')
        (r2 / 'frames' / '000001-home-01.jpg').write_bytes(b'jpg')
        (r2 / 'f' / 'capture').mkdir(parents=True)
        (r2 / 'f' / 'capture' / '0001.png').write_bytes(b'png')
        (r2 / 'f' / 'result.json').write_bytes(b'{}')
        batch_cap = r2 / 'learn' / 'skills' / 'batch_001' / 'capture'
        batch_cap.mkdir(parents=True)
        (batch_cap / '0001.png').write_bytes(b'png')
        (batch_cap / 'receipt.json').write_bytes(b'{}')
        prep_cap = r2 / 'learn' / 'skills' / 'batch_001' / 'transaction' / 'prepare' / 'capture'
        prep_cap.mkdir(parents=True)
        (prep_cap / '0002.png').write_bytes(b'png')
        stamp = self.now - 900
        os.utime(old, (stamp, stamp))
        os.utime(r2, (stamp, stamp))
        device.prune_old_run_frames(self.root, keep_recent=0, keep_unfinished=0)
        self.assertFalse((old / 'frames').exists())
        self.assertFalse((r2 / 'frames').exists())
        self.assertFalse((r2 / 'f' / 'capture').exists())
        self.assertTrue((r2 / 'f' / 'result.json').is_file())
        self.assertFalse((batch_cap / '0001.png').exists())
        self.assertTrue((batch_cap / 'receipt.json').is_file())
        self.assertFalse(prep_cap.exists())


class EventTitleTests(unittest.TestCase):
    def title(self, labels, known=None):
        tokens = [dict(text=text, bbox=[x-5,y-5,x+5,y+5], confidence=.99)
                  for text,x,y in [*labels, ('选项效果', 625, 960)]]
        page = Page(None, {'tokens':tokens})
        actor = events.Events()
        actor.assets, actor.plan, actor.log, actor.tap = Path('unused'), {}, Mock(), Mock()
        with patch.object(events, 'button_points', return_value=[(270, 715)]), \
                patch.object(events, 'lookup', return_value=known):
            self.assertTrue(actor.handle_options(page))
        actor.tap.assert_called_once()
        return actor.log.event.call_args.kwargs['title']

    def test_primary_band_wins(self):
        self.assertEqual(self.title([('旁注', 128, 215), ('原标题', 210, 270)]), '原标题')

    def test_wider_window_and_generic_labels(self):
        for y in (185, 215, 298, 310):
            with self.subTest(y=y):
                self.assertEqual(self.title([('协助卡事件！', 90, 190), ('标题', 554, y)]), '标题')
        for heading in ('事件', '养成优俊少女事件', '育成优俊少女事件', '剧情事件'):
            self.assertEqual(self.title([(heading, 132, 215), ('下一行', 202, 298)]), '下一行')

    def test_known_name_and_empty_fallback(self):
        known = {'story_id':'123', 'name':'本地标题'}
        self.assertEqual(self.title([('过高', 120, 184), ('过低', 150, 311),
                                     ('太靠右', 560, 298)], known), '本地标题')
        self.assertEqual(self.title([]), '')


class ReviewBoundaryFallbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'uaf-cn'
        self.root.mkdir()

    def _make_dev(self, fake_native):
        dev = device.Device.__new__(device.Device)
        dev.adb = self.root / 'adb.exe'
        dev.serial = '127.0.0.1:16384'
        dev.log = Mock()
        dev.raw = True
        dev.size = None
        dev.last_frame = None
        dev.action_count = 0
        dev._native = fake_native
        dev._native_probed = True
        dev._logged_native_backend = False
        dev.capture_backend = 'adb'
        dev._run = Mock(return_value=struct.pack('<III', 720, 1280, 1) + bytes(720 * 1280 * 4))
        return dev

    def test_native_typeerror_and_bad_shape_fallback_to_adb(self):
        from core.portable_capture import PortableNativeCapture

        for label, side_effect in [
            ('type_error', TypeError('bad ctypes arg')),
            ('small_540x960', np.zeros((960, 540, 3), np.uint8)),
        ]:
            with self.subTest(case=label):
                fake = Mock(backend='mumu-ipc', dimensions={})
                if isinstance(side_effect, Exception):
                    fake.read_image.side_effect = side_effect
                else:
                    fake.read_image.return_value = side_effect
                dev = self._make_dev(fake)
                frame = dev.capture()
                self.assertEqual(frame.shape, (1280, 720, 3))
                self.assertEqual(dev.capture_backend, 'adb')
                self.assertIsNone(dev._native)
                dev._run.assert_called_once_with('exec-out', 'screencap')

                cap = PortableNativeCapture.__new__(PortableNativeCapture)
                cap.backend = 'adb-png'
                cap.failures = []
                cap.active = fake
                cap.dimensions = {}
                cap._next = 0
                cap.candidates = []
                cap._cooldown = False
                cap._screen_size = (720, 1280)
                cap._key = ('adb', 16384, 'auto')
                self.assertIsNone(cap.read_image())

    def test_frames_probe_denied_does_not_abort_log_or_overwrite_existing_shot(self):
        for operation in ("is_dir", "glob"):
            for diagnostics in (True, False):
                with self.subTest(operation=operation, diagnostics=diagnostics):
                    run = self.root / f"blocked-{operation}-{diagnostics}"
                    frames = run / "frames"
                    frames.mkdir(parents=True)
                    previous = frames / "000001-hold.jpg"
                    previous.write_bytes(b"previous")
                    original = getattr(Path, operation)

                    def deny_only_frames(path, *args, **kwargs):
                        if path == frames:
                            raise PermissionError("frames probe")
                        return original(path, *args, **kwargs)

                    with patch.object(Path, operation, deny_only_frames):
                        log = device.Log(run, save_routine_frames=diagnostics)
                    self.assertEqual(log.sequence, 0)
                    self.assertEqual(log.shot(np.zeros((32, 32, 3), np.uint8), "hold"), "000002-hold.jpg")
                    self.assertEqual(previous.read_bytes(), b"previous")

    def test_readonly_shots_best_effort_and_writable_trainee_scratch(self):
        from core.auto_trainer.ordinary_trainee_selection import OrdinaryTraineeSelection

        log = device.Log(self.root / 'readonly_run')
        img = np.full((32, 32, 3), 64, np.uint8)
        with patch.object(device, 'atomic_write', side_effect=PermissionError('read-only')):
            self.assertIsNone(log.shot(img, 'hold'))

        orig_atomic = device.atomic_write

        def deny_shots_only(path, data):
            if Path(path).parent == log.shots:
                raise PermissionError('read-only frames dir')
            return orig_atomic(path, data)

        with patch.object(device, 'atomic_write', side_effect=deny_shots_only):
            staged = log.stage_trainee_candidate(img)
            self.assertTrue(staged.is_file())
            self.assertNotEqual(staged.parent, log.shots)
            scratch_ret = log.shot(img, 'trainee-candidate')
            self.assertTrue(Path(scratch_ret).is_file())
        scratch_dir = log._scratch_dir
        self.assertIsNotNone(scratch_dir)
        log.cleanup_scratch()
        self.assertFalse(scratch_dir.exists())

        sel = OrdinaryTraineeSelection('103202', self.root / 'd1')
        fake_proc = Mock(returncode=0, stdout=json.dumps({'selected_variant': '103202'}))
        with patch('core.auto_trainer.ordinary_trainee_selection._atomic_write_json',
                   side_effect=[PermissionError('ro source'), None]) as aw, \
                patch('core.auto_trainer.ordinary_trainee_selection.subprocess.run', return_value=fake_proc):
            res = sel.observe(self.root / 'ro_src.jpg', [{'text': 'ok', 'bbox': [0, 0, 10, 10], 'confidence': 0.99}])
        self.assertEqual(res['selected_variant'], '103202')
        self.assertEqual(aw.call_count, 2)


if __name__ == '__main__':
    unittest.main()
