"""Offline regression tests for the 0.8.9 merged fixes (both backend and bridge)."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = ('backend', 'pacer/backend/bridges/skills/backend')


@pytest.fixture(autouse=True)
def _public_endpoint_env(monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:65535')


@pytest.mark.parametrize('root', BACKENDS)
def test_harvest_confirm_factor_choice_waits_for_lingering_dialog(root):
    with backend_imports(ROOT / root):
        from core.autonomous_training.harvest import HarvestRunner
        from core.autonomous_training.live import transition_pending

        assert transition_pending(
            'confirm_factor_choice',
            {'page': 'factor_confirm', 'actions': {'confirm_factor_choice': {}}},
            {'page': 'factor_confirm', 'actions': {}},
        ) is True
        assert transition_pending(
            'confirm_factor_choice',
            {'page': 'factor_confirm', 'actions': {'confirm_factor_choice': {}}},
            {'page': 'trained_detail', 'actions': {'close_trained_detail': {}}},
        ) is False

        stop = SimpleNamespace(is_set=lambda: False, wait=lambda _s: False)
        device = Mock()
        device.context = dict(completion_submitted=True, factors_requested=True)
        device.capture.side_effect = [
            dict(page='factor_confirm', actions={'confirm_factor_choice': {}}),
            dict(page='factor_confirm', actions={}),
            dict(page='trained_detail', actions={'close_trained_detail': {}}),
        ]

        def step(action, _stop):
            device.context['factor_choice_submitted'] = True
            if action == 'confirm_factor_choice':
                return dict(action_id=action, performed=True, observation=dict(page='factor_confirm', actions={}))
            raise RuntimeError('detail_reached')

        device.step.side_effect = step
        result = HarvestRunner(device, lambda _e: None, stop).run(execute=True)
        assert result['reason'] == 'detail_reached'
        assert [c.args[0] for c in device.step.call_args_list] == ['confirm_factor_choice', 'close_trained_detail']

        stuck = Mock()
        stuck.context = dict(completion_submitted=True, factors_requested=True)
        stuck.capture.side_effect = [
            dict(page='factor_confirm', actions={'confirm_factor_choice': {}}),
            *[dict(page='factor_confirm', actions={}) for _ in range(5)],
        ]

        def stuck_step(action, _stop):
            stuck.context['factor_choice_submitted'] = True
            return dict(action_id=action, performed=True, observation=dict(page='factor_confirm', actions={}))

        stuck.step.side_effect = stuck_step
        res = HarvestRunner(stuck, lambda _e: None, stop).run(execute=True)
        assert res['ok'] is False
        assert res['reason'] == 'unexpected_transition:confirm_factor_choice->factor_confirm'


@pytest.mark.parametrize('root', BACKENDS)
def test_jjc_opponents_recheck_and_navigation_retry_window(root, tmp_path, monkeypatch):
    with backend_imports(ROOT / root):
        from core.jjc.live import JjcDevice
        from core.jjc.runner import JjcRunner

        def frame(page, action=None, rp=None):
            return dict(page=page, rp=rp, endpoint='127.0.0.1:65535',
                        actions={action: {'point': [360, 372]}} if action else {})

        seq = iter([
            frame('opponents', rp=1),
            frame('opponents', rp=1),
            frame('opponents', 'choose_top', rp=1),
            frame('matchup', 'continue_matchup', rp=1),
            frame('items', 'enter_race', rp=1),
            frame('race_ready', 'enable_short'),
            frame('race_ready', 'view_results'),
            frame('animation', 'skip'),
            frame('results', 'continue_results'),
            frame('summary', 'next'),
            frame('arena', rp=0),
        ])
        current = [next(seq)]
        actions = []
        caps = [0]

        class RecheckDevice:
            endpoint = '127.0.0.1:65535'
            context = {}

            def capture(self):
                caps[0] += 1
                if caps[0] > 1 and current[0]['page'] == 'opponents' and not current[0]['actions']:
                    current[0] = next(seq)
                return current[0]

            def step(self, action, _stop):
                actions.append(action)
                current[0] = next(seq)
                return dict(observation=current[0], execution_status='executed')

        waits = []
        stop = SimpleNamespace(is_set=lambda: False, wait=lambda s: (waits.append(s), False)[1])
        result = JjcRunner(RecheckDevice(), lambda _e: None, stop).run()
        assert result['ok'] is True and actions.count('choose_top') == 1 and waits == [0.5, 0.5]

        now = [100.0]
        monkeypatch.setattr('core.jjc.live.time.monotonic', lambda: now[0])
        dev = JjcDevice.__new__(JjcDevice)
        dev.context, dev.endpoint, dev.output_dir = {}, '127.0.0.1:65535', tmp_path
        before = dict(frame('opponents', 'choose_top', rp=1), captured_monotonic=now[0], frame_sha256='b')
        after = dict(frame('opponents', rp=1), captured_monotonic=now[0], frame_sha256='a')
        dev.capture = Mock(side_effect=[before, *([after] * 20)])
        with patch.object(dev, 'command') as cmd:
            receipt = dev.step('choose_top', SimpleNamespace(is_set=lambda: False, wait=lambda s: (now.__setitem__(0, now[0] + s), False)[1]))
        cmd.assert_called_once()
        assert receipt['observation']['page'] == 'opponents'
        assert 3.0 <= now[0] - 100.0 < 5.0


@pytest.mark.parametrize('root', BACKENDS)
def test_champions_race_promotion_variants_and_claim_fallback(root):
    with backend_imports(ROOT / root):
        from core.champions_race.observer import observe

        def tok(text, x0, y0, x1, y1, conf=0.99):
            return dict(text=text, confidence=conf, bbox=[x0, y0, x1, y1])

        img = np.zeros((1280, 720, 3), np.uint8)
        img[200:365, 10:710] = (50, 200, 50)
        img[710:850, 10:710] = (50, 200, 50)
        raw = cv2.imencode('.png', img)[1].tobytes()
        tokens = [
            tok('公开联赛', 260, 220, 440, 290),
            tok('B', 260, 350, 400, 490),
            tok('组', 310, 470, 420, 560),
            tok('决赛轮晋级!', 180, 620, 520, 690),
        ]
        obs = observe(raw, img, tokens)
        assert obs['page'] == 'champions_promotion' and obs['promotion_group'] == 'B'
        assert 'dismiss_group_promotion' in obs['actions']

        board = np.zeros((1280, 720, 3), np.uint8)
        board[1050:1140, 220:500] = (60, 200, 60)
        board_raw = cv2.imencode('.png', board)[1].tobytes()
        board_tokens = [
            tok('第1轮', 260, 60, 400, 110),
            tok('第1场比', 30, 490, 140, 525),
            tok('第2场比', 168, 490, 278, 525),
            tok('第3场比', 306, 490, 416, 525),
            tok('第4场比', 444, 490, 554, 525),
            tok('第5场比', 582, 490, 692, 525),
            tok('胜利', 40, 540, 120, 575),
            tok('胜利', 178, 540, 258, 575),
            tok('失败', 316, 540, 396, 575),
            tok('胜利', 454, 540, 534, 575),
            tok('比赛结果', 560, 580, 700, 630),
            tok('获得奖励', 20, 640, 180, 675),
            tok('获得奖励', 280, 1065, 440, 1125),
        ]
        obs_board = observe(board_raw, board, board_tokens)
        assert obs_board['page'] == 'champions_board'
        assert obs_board['completed_matches'] == 5
        assert 'claim_round' in obs_board['actions']


def test_guild_daily_ended_requests_truncation_and_scroll_limit():
    with backend_imports(ROOT / 'backend'):
        from core.guild_daily.observer import observe as observe_guild
        from core.guild_daily.runner import GuildDailyRunner

        img = np.full((1280, 720, 3), 240, np.uint8)
        raw = cv2.imencode('.png', img)[1].tobytes()
        tokens = [
            dict(text='社团菜单', confidence=0.99, bbox=[590, 30, 690, 80]),
            dict(text='请输入信息', confidence=0.99, bbox=[240, 1060, 520, 1110]),
            dict(text='捐赠请求', confidence=0.99, bbox=[490, 995, 610, 1040]),
            dict(text='该道具捐赠请求已结束', confidence=0.99, bbox=[100, 700, 460, 740]),
            dict(text='该道具捐赠请求已结束', confidence=0.99, bbox=[100, 860, 460, 900]),
        ]
        obs = observe_guild(raw, img, tokens)
        assert obs.get('page') == 'guild_hub' and obs.get('ended_requests') == 2

        cooldown_tokens = [
            dict(text='道具捐赠请求', confidence=0.99, bbox=[200, 350, 500, 410]),
            dict(text='距离上次请求未满8小时', confidence=0.99, bbox=[140, 500, 580, 560]),
            dict(text='无法发送请求', confidence=0.99, bbox=[200, 570, 500, 620]),
            dict(text='确定', confidence=0.99, bbox=[260, 780, 460, 850]),
        ]
        c_obs = observe_guild(raw, img, cooldown_tokens)
        assert c_obs['page'] == 'guild_request_active' and 'close' in c_obs['actions']

        assert 'scrolls < 24' in (ROOT / 'backend/core/guild_daily/runner.py').read_text(encoding='utf-8')


@pytest.mark.parametrize('root', BACKENDS)
def test_plant_support_deck_dots_on_bright_green_grass(root):
    with backend_imports(ROOT / root):
        from core.autonomous_training.plant_support import _deck_index_evidence

        img = np.zeros((1280, 720, 3), np.uint8)
        # Bright green grass background (BGR) inside the dot strip y=970..998, x=275..448
        img[970:998, 275:448] = (75, 195, 95)
        for idx in range(10):
            cx = 285 + idx * 16
            cy = 984
            color = (10, 215, 60) if idx == 6 else (225, 225, 225)
            cv2.circle(img, (cx, cy), 4, color, -1)
        index, basis = _deck_index_evidence(img)
        assert index == 7 and basis in ('page_dots_bg_contrast', 'page_dots_color', 'page_dots_dim_color', 'page_dots_neutral_outline')


@pytest.mark.parametrize('root', BACKENDS)
def test_limited_legend_skip_when_unavailable_default_and_menu_absent(root, tmp_path):
    with backend_imports(ROOT / root):
        from core.event_menu import skipped_result_verified, unavailable
        from core.limited_legend.runner import LimitedLegendRunner
        from desktop.mfa_backend import validate_options

        assert validate_options('limited_legend', {}) == {'skip_when_unavailable': True}
        assert skipped_result_verified(dict(
            ok=True,
            reason='limited_legend_unavailable_skipped',
            skipped=True,
            activity_completed=False,
            pending=False,
            completed_races=0,
            races=[],
            tickets_before=None,
            tickets_after=None,
            items_used=0,
            refills=0,
            last_observation=dict(page='home', endpoint='127.0.0.1:65535'),
            unavailable_observation=dict(
                page='events',
                endpoint='127.0.0.1:65535',
                legend_available=False,
                legend_availability_basis='menu_absent_verified',
                availability_basis='menu_absent_verified',
                actions={},
            ),
        ), 'limited_legend', '127.0.0.1:65535') is True

        events_frame = dict(
            page='events',
            endpoint='127.0.0.1:65535',
            menu_content_verified=True,
            legend_token_present=False,
            actions={'return_home': {'point': [360, 1236]}},
        )
        home_frame = dict(page='home', endpoint='127.0.0.1:65535', actions={})
        frames = iter([events_frame, events_frame.copy(), events_frame.copy(), home_frame])
        dev = SimpleNamespace(
            endpoint='127.0.0.1:65535',
            output_dir=tmp_path,
            horse=None,
            event=None,
            target={},
            target_verified=False,
            context={},
            capture=lambda: next(frames),
            step=lambda action, _stop, _expected: dict(
                action_id=action,
                performed=True,
                observation=home_frame,
                source_frame_sha256='0' * 64,
            ),
        )
        stop = SimpleNamespace(is_set=lambda: False, wait=lambda _s: False)
        runner = LimitedLegendRunner(dev, lambda _e: None, stop, skip_when_unavailable=True)
        res = runner.run()
        assert res['ok'] is True and res['skipped'] is True
        assert res['reason'] == 'limited_legend_unavailable_skipped'
        assert unavailable(res['unavailable_observation'], 'legend', '127.0.0.1:65535') is True


def test_pacer_abandon_on_classic_arc_loss_and_readonly_preserved(tmp_path):
    with backend_imports(ROOT / 'pacer/backend'):
        from core.auto_trainer.ace_graduation import normalize_ace_cycle
        from core.auto_trainer.cut_farming import CutFarmingConfig
        from core.career_workflow import ACE_CYCLE_MODE, normalize_ss_sieve
        from scripts.career_workflow_runtime import CLASSIC_ARC_LOSS_RESTART, DOCUMENT, WorkflowState, authorized_classic_arc_loss_restart
        from scripts.larc_autonomous_run import _classic_arc_loss_restart

        ace = normalize_ace_cycle({'target_graduates': 1, 'abandon_on_classic_arc_loss': True})
        assert ace['abandon_on_classic_arc_loss'] is True
        assert normalize_ace_cycle(None)['abandon_on_classic_arc_loss'] is False
        assert CutFarmingConfig(character_id='101001', abandon_on_classic_arc_loss=True).abandon_on_classic_arc_loss is True
        assert normalize_ss_sieve({'pre_debut': False, 'year1_min': 4, 'allow_ready_five': False, 'abandon_on_classic_arc_loss': True})['abandon_on_classic_arc_loss'] is True

        run_root = tmp_path / 'run1'
        (run_root / 'session').mkdir(parents=True)
        doc = {
            'schema_version': 'uma.career_workflow.v1',
            'template_id': ACE_CYCLE_MODE,
            'run_graph': {'nodes': [{'id': 'n1', 'kind': 'ace_cycle', 'ace_cycle': {'target_graduates': 1}, 'ss_sieve': {'pre_debut': False, 'year1_min': 4, 'allow_ready_five': False}}]},
        }
        doc_path = run_root / DOCUMENT
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(json.dumps(doc), encoding='utf-8')
        (run_root / 'progress.json').write_text(json.dumps({'run_session_id': 'run1', 'device': '127.0.0.1:65535'}), encoding='utf-8')
        (run_root / 'session/ace_cycle_binding.json').write_text(json.dumps({
            'run_session_id': 'run1',
            'abandon_on_classic_arc_loss': True,
        }), encoding='utf-8')
        (run_root / 'session/ace_classic_arc_result.json').write_text(json.dumps({
            'run_id': 'run1',
            'race_id': 'classic_arc',
            'won': False,
        }), encoding='utf-8')
        summary = {}
        ctx = SimpleNamespace(root=run_root, run_id='run1', progress={'device': '127.0.0.1:65535'})
        provider = {'larc_period': {'value': {'year_index': 2, 'month': 10}}}
        with patch('core.auto_trainer.larc_classic_arc_result.load_classic_arc_result',
                   return_value={'race_id': 'classic_arc', 'won': False}):
            reason = _classic_arc_loss_restart(ctx, provider, 42, summary, lambda: None)
        assert reason == CLASSIC_ARC_LOSS_RESTART

        store = SimpleNamespace(
            document=doc,
            data={'run_id': 'run1', 'attempt_root': str(run_root.resolve()), 'endpoint': '127.0.0.1:65535'},
        )
        assert authorized_classic_arc_loss_restart(store, run_root, {'stop_reason': CLASSIC_ARC_LOSS_RESTART, 'run_session_id': 'run1'}) is True

        # Ensure 0.8.8's WorkflowState(..., readonly=True) remains intact.
        import inspect
        assert 'readonly' in inspect.signature(WorkflowState.__init__).parameters
