"""A white connecting splash keeps the passive footer without becoming a shop."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np


_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = Path(os.environ.get('MAAUMA_PACER_BACKEND_DIR') or (_ROOT / 'pacer/backend'))
sys.path.insert(0, str(_BACKEND))

from core.auto_trainer.frame_safety import FrameSafetyAnalyzer, FormalActionSafetyGate
from core.auto_trainer.race_route import RaceRoutePlanner, RaceRoutePolicy, RaceRouteSession
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.safe_advance import SafeAdvanceExecutor, SafeAdvancePlanner
from core.auto_trainer.transition_wait import verified_home_connecting_wait
from scripts.larc_live_takeover import observe_current


TEXT = '连接中\n活动中\n强化编成\n主页\n剧情\n招募\n赛事'


def splash():
    image = np.full((1280, 720, 3), 255, dtype=np.uint8)
    for x, y in ((100, 440), (360, 720), (610, 870)):
        cv2.ellipse(image, (x, y), (21, 34), 35, 0, 360, (244, 239, 228), -1)
    for index, color in enumerate(((150, 84, 210), (38, 166, 210), (125, 190, 44), (70, 185, 185), (44, 100, 175))):
        cv2.rectangle(image, (index * 141 + 12, 1185), (index * 141 + 114, 1255), color, -1)
    return image


class HomeConnectingWaitTests(unittest.TestCase):
    def _plans(self, path, text):
        packet = FrameSafetyAnalyzer(text_reader=lambda _: text).analyze(path)
        safe = SafeAdvancePlanner().plan(path, scenario='larc', visible_text=packet.visible_text)
        race = RaceRoutePlanner().plan(path, policy=RaceRoutePolicy(scenario='larc', post_entry_only=True,
            visible_text=packet.visible_text), session=RaceRouteSession())
        return packet, safe, race

    def test_passive_footer_waits_without_clearing_resource_guard(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'connecting.png'
            self.assertTrue(cv2.imwrite(str(path), splash()))
            packet, safe, race = self._plans(path, TEXT)
            self.assertEqual(packet.resource_terms, ('招募',))
            self.assertTrue(packet.dangerous)
            for decision in (safe, race):
                self.assertTrue(verified_home_connecting_wait(decision, packet), decision)
                self.assertNotIn('tap', decision)
                self.assertTrue(FormalActionSafetyGate().evaluate(packet, decision).allowed)
            unrelated_tap = {'action': 'tap', 'reason': 'submit_purchase',
                'tap': {'coordinate_name': 'shop.purchase', 'x': 100, 'y': 100}}
            self.assertFalse(FormalActionSafetyGate().evaluate(packet, unrelated_tap).allowed)
            route = RouteTransitionSession.new('synthetic-run')
            route.observe('training_menu', source_sha256='a' * 64, resync=True)
            before = route.to_dict()
            executor = SafeAdvanceExecutor(safety_analyzer=FrameSafetyAnalyzer(text_reader=lambda _: TEXT))
            result = executor.run_once(mode='dry-run', execute=False, confirm_token=None,
                screenshot_path=path, scenario='larc', transition_session=route)
            self.assertEqual(result['reason'], 'dry_run', result)
            self.assertEqual(result['decision']['action'], 'wait')
            self.assertEqual(route.to_dict(), before)

    def test_loading_owner_survives_takeover_without_new_start(self):
        image = splash()

        class Replay:
            def screenshot(self, path):
                assert cv2.imwrite(path, image)
                return image.copy()

        with TemporaryDirectory() as temp:
            root = Path(temp)
            progress = dict(run_session_id=root.name, device='127.0.0.1:16384', next_turn=20)
            (root / 'progress.json').write_text(json.dumps(progress), encoding='utf-8')
            ctx = SimpleNamespace(root=root, run_id=root.name, port=16384, progress=progress, goal=SimpleNamespace())
            analyzer = FrameSafetyAnalyzer(text_reader=lambda _: TEXT)
            with patch('core.auto_trainer.frame_safety.FrameSafetyAnalyzer', return_value=analyzer):
                scene = observe_current(ctx, root / 'loading', adb=Replay(), persist_route=False)
            self.assertEqual((scene['owner'], scene['state'], scene['entered']), ('common', 'loading', False))
            self.assertEqual(scene['safe_reason'], 'loading')
            self.assertEqual(scene['race_reason'], 'loading')
            self.assertEqual(progress['next_turn'], 20)

    def test_actual_resource_prompt_and_nonloading_page_are_not_exempted(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'resource.png'
            image = splash()
            self.assertTrue(cv2.imwrite(str(path), image))
            for text in (TEXT + '\n购买宝石\n支付', TEXT + '\n确定\n使用',
                         TEXT + '\n选择账号\n验证码', '招募\n主页\n剧情'):
                with self.subTest(text=text):
                    packet, safe, race = self._plans(path, text)
                    self.assertTrue(packet.dangerous)
                    for decision in (safe, race):
                        self.assertFalse(verified_home_connecting_wait(decision, packet), decision)
                        self.assertNotIn('tap', decision)
            image[250:950, :] = (76, 145, 210)
            self.assertTrue(cv2.imwrite(str(path), image))
            packet, safe, race = self._plans(path, TEXT)
            self.assertFalse(verified_home_connecting_wait(safe, packet))
            self.assertFalse(verified_home_connecting_wait(race, packet))


if __name__ == '__main__':
    unittest.main()
