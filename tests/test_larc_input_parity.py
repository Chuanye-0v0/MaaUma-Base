"""Synthetic regression for the shared L'Arc input parity interfaces."""
from contextlib import ExitStack
from copy import deepcopy
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"


class InputParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = list(sys.path)
        cls.relevant = staticmethod(lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'})
        cls.saved = {name: value for name, value in sys.modules.copy().items() if cls.relevant(name)}
        for name in cls.saved:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(BACKEND))
        cls.modules = {}
        for path in ('scripts.ug_parent_one_turn_pipeline',
                     'core.auto_trainer.larc_trainee_growth',
                     'core.auto_trainer.larc_year1_engine',
                     'core.auto_trainer.larc_adaptation_strategy',
                     'core.auto_trainer.larc_tail263.strategy182',
                     'core.auto_trainer.larc_ss_visible',
                     'core.auto_trainer.larc_departure_planner',
                     'core.auto_trainer.larc_vitality_preview'):
            mod = importlib.import_module(path)
            actual = Path(mod.__file__).resolve()
            assert actual == (BACKEND / (path.replace('.', '/') + '.py')).resolve()
            cls.modules[path.rsplit('.', 1)[1]] = mod

    @classmethod
    def tearDownClass(cls):
        sys.path[:] = cls.paths
        for name in list(sys.modules):
            if cls.relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(cls.saved)

    def test_growth_reference_is_bound_to_current_confirmed_outfit(self):
        growth = self.modules['larc_trainee_growth']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(growth.load_trainee_growth_context(root, 'fixture'), {})
            owner = {'status': 'complete', 'new_career_started': True, 'run_session_id': 'fixture',
                     'trainee_identity': {'basis': 'ordinary_start_confirmed_with_selected_costume',
                                          'variant_id': '100202'}}
            path = root / 'ordinary_opening_owner.json'
            path.write_text(json.dumps(owner), encoding='utf-8')
            result = growth.load_trainee_growth_context(root, 'fixture')
            self.assertEqual(result['trainee_growth_rates'], dict(zip(growth.STATS, (15, 15, 0, 0, 0))))
            self.assertIs(result['trainee_growth_reference']['cn_verified'], False)
            self.assertEqual(result['trainee_growth_reference']['source_kind'], 'jp_inherited')
            self.assertEqual(len(growth._GROWTH), 159)
            self.assertEqual(growth.load_trainee_growth_context(root, 'other'), {})
            owner['trainee_identity']['variant_id'] = '999999'
            path.write_text(json.dumps(owner), encoding='utf-8')
            self.assertEqual(growth.load_trainee_growth_context(root, 'fixture'), {})

    def test_nonfull_ss_entry_counts_and_owner_binding(self):
        pipeline = self.modules['ug_parent_one_turn_pipeline']
        args = SimpleNamespace(run_session_id='fixture', turn_index=7)
        canonical = {'absolute_path': 'fixture.png', 'run_session_id': 'fixture', 'turn_index': 7, 'sha256': 'a' * 64}
        option = SimpleNamespace(raw_data={'capture': canonical})
        state = SimpleNamespace(training_options=[option])
        for count in range(5):
            scan = {'source_path': 'fixture.png', 'count': {'status': 'accepted', 'count': count}}
            entry = pipeline._bound_nonfull_ss_entry(scan, state, args)
            self.assertEqual(entry['ready_count'], count)
            report = {'current_nonfull_entry': entry, 'step_reports': []}
            self.assertEqual(pipeline._latest_ss_observation(report, 'entry', args), entry)
            self.assertIsNone(pipeline._latest_ss_observation(report, 'preview', args))
            self.assertIsNone(pipeline._latest_ss_observation(report, 'entry', SimpleNamespace(run_session_id='other', turn_index=7)))
            self.assertIsNone(pipeline._bound_nonfull_ss_entry(scan, state, SimpleNamespace(run_session_id='fixture', turn_index=8)))
        for missing in ({'source_path': 'fixture.png', 'count': {'status': 'abstained', 'count': 4}},
                        {'source_path': 'fixture.png', 'count': {'status': 'accepted', 'count': 5}},
                        {'reason': 'ss_not_unlocked'}):
            self.assertIsNone(pipeline._bound_nonfull_ss_entry(missing, state, args))

    def test_actual_nonfull_fast_path_in_both_modes(self):
        pipeline = self.modules['ug_parent_one_turn_pipeline']
        args = SimpleNamespace(run_session_id='fixture', turn_index=7, goal_config='synthetic')
        option = SimpleNamespace(raw_data={'capture': {'absolute_path': 'fixture.png',
                                                        'run_session_id': 'fixture',
                                                        'turn_index': 7, 'sha256': 'a' * 64}})
        scan = {'source_path': 'fixture.png', 'count': {'status': 'accepted', 'count': 4}}
        for collect in (False, True):
            state = SimpleNamespace(training_options=[option], scenario_state={})
            with tempfile.TemporaryDirectory() as tmp, ExitStack() as resources:
                (Path(tmp) / 'larc_ss').mkdir()
                with patch.object(pipeline, '_scanned_ss_unavailable', return_value=scan), \
                     patch.object(pipeline, 'load_goal_config', return_value=SimpleNamespace()), \
                     patch('core.auto_trainer.larc_strategy_params.unified_larc_enabled', return_value=True), \
                     patch('core.auto_trainer.larc_policy.training_balance_v2_enabled', return_value=True), \
                     patch('core.auto_trainer.larc_ss_deadline.deadline_status', return_value={}), \
                     patch('core.auto_trainer.larc_ss_deadline_execution.requires_ss_observation', return_value=False), \
                     patch.object(pipeline, '_apply_strategy18_ss_comparison', return_value={'selected': False}) as plan:
                    report, code = pipeline._run_larc_ss_comparison_owned(
                        args, None, {'output_root': tmp}, state, collect_only=collect, resources=resources)
            self.assertEqual(code, 0)
            self.assertEqual(report['stop_reason'], 'ready_training_menu')
            self.assertEqual(state.scenario_state['larc_ss_entry'], report['current_nonfull_entry'])
            self.assertEqual(plan.call_count, int(not collect))

    def test_b197_uses_existing_charge_resolution_without_mutating_observation(self):
        engine = self.modules['larc_year1_engine']
        rows = [{'member_ref': {'status': 'accepted', 'member_id': 'a'},
                 'charge': {'status': 'accepted', 'capacity': 3, 'filled_cells': 1, 'preview_cells': 0}},
                {'member_ref': {'status': 'accepted', 'member_id': 'b'},
                 'charge': {'status': 'accepted', 'capacity': 3, 'filled_cells': 0, 'preview_cells': 2}}]
        before = deepcopy(rows)
        state = SimpleNamespace(turn=8, scenario_state={'scenario': 'larc'})
        people = engine._page_people(rows, state=state, candidate=SimpleNamespace(training_type='speed'))
        p = next(row for row in people if row['member_id']=='a')
        self.assertEqual(p['charge_gain'], 2)
        self.assertEqual(p['sources']['charge_basis'], 'derived_from_tab_intensity')
        self.assertEqual(rows, before)
        self.assertEqual(engine._page_people(rows)[0]['charge_gain'], 0)

    def test_overseas_income_primary_and_evidence_floor(self):
        strategy = self.modules['larc_adaptation_strategy']
        tail = self.modules['strategy182']
        calendar = importlib.import_module('core.auto_trainer.larc_calendar')
        capture = {'run_session_id': 'fixture', 'turn_index': 36, 'sha256': 'a' * 64}
        participants = {'schema_version': 'larc_training_participants.v1', 'status': 'accepted',
                        'training_type': 'speed', 'visible_portrait_count': 2, 'participants': [{}, {}]}
        candidate = SimpleNamespace(training_type='speed', friendship=None, raw_data={'capture': capture},
                                    scenario_mechanics={'larc': {'training_participants': participants}})
        period = calendar.period_at(36)
        before = deepcopy(candidate.scenario_mechanics)
        self.assertEqual(strategy.training_income(candidate)[0], 90)
        with patch('core.auto_trainer.larc_recovery_timing._friendship_evidence', return_value='eligible_partner_observed'):
            self.assertEqual(strategy.training_income(candidate)[0], 110)
            quote = tail.conditional_income_quote(candidate, period, run_id='fixture', turn=36)
            self.assertEqual(quote['conditional_amount'], 110)
            self.assertEqual(quote['rainbow_basis'], 'eligible_partner_estimate_at_least_one')
            self.assertIs(quote['observed'], False)
            self.assertTrue(quote['forecast_only'] and quote['not_current_cash'])
        self.assertEqual(candidate.scenario_mechanics, before)
        candidate.scenario_mechanics['larc']['training_effects'] = dict(status='accepted', source=capture, adaptation_pt=170)
        self.assertEqual(strategy.training_income(candidate), (170, 'observed_training_preview'))
        quote = tail.conditional_income_quote(candidate, period, run_id='fixture', turn=36)
        self.assertEqual(quote['conditional_amount'], 170)
        self.assertIs(quote['observed'], True)
        self.assertIsNone(tail.conditional_income_quote(candidate, period, run_id='wrong', turn=36))

    def test_ss_forecast_does_not_duplicate_total_or_unknown_rewards(self):
        ss = self.modules['larc_ss_visible']
        rows = [{'slot': 0, 'current_reward': {'status': 'accepted', 'kind': 'adaptation_pt'}},
                {'slot': 1, 'current_reward': {'status': 'accepted', 'kind': 'aptitude_pt', 'earned': True}},
                {'slot': 2, 'current_reward': {'status': 'abstained'}},
                {'slot': 3, 'current_reward': {'status': 'accepted', 'kind': 'friendship'}},
                {'slot': 4, 'current_reward': {'status': 'accepted', 'kind': 'aptitude_pt', 'amount': 80}}]
        for kind in ('SS', 'SSS'):
            preview = {'status': 'accepted', 'stage': 'preview', 'kind': kind, 'ready_count': 5,
                       'participants_observation': {'status': 'accepted', 'participants': rows},
                       'source': {'run_session_id': 'fixture', 'turn_index': 36, 'sha256': 'a' * 64},
                       'stats_gain': dict(speed=1, stamina=1, power=1, guts=1, wisdom=1, skill_pt=1)}
            quote = ss.ss_adaptation_income_quote(preview)
            self.assertEqual(quote['conditional_amount'], 180)
            self.assertEqual(quote['unknown_member_rewards'], 1)
            self.assertTrue(quote['forecast_only'] and quote['not_current_cash'])
            self.assertEqual(ss.ss_adaptation_income_quote({**preview, 'adaptation_points_if_all_win': 0})['conditional_amount'], 0)
            self.assertEqual(ss.ss_adaptation_income_quote({**preview, 'adaptation_points_if_all_win': 123})['conditional_amount'], 123)
        self.assertIsNone(ss.ss_adaptation_income_quote({'status': 'accepted', 'stage': 'entry', 'ready_count': 5}))

    def test_departure_held_offer_consumes_the_forecast_not_current_cash(self):
        departure = self.modules['larc_departure_planner']
        ss = self.modules['larc_ss_visible']
        rows = [{'slot': slot, 'current_reward': {'status': 'accepted', 'kind': 'aptitude_pt' if slot == 0 else 'friendship'}}
                for slot in range(5)]
        source = {'run_session_id': 'fixture', 'turn_index': 36, 'sha256': 'a' * 64}
        preview = {'status': 'accepted', 'stage': 'preview', 'kind': 'SSS', 'ready_count': 5,
                   'participants_observation': {'status': 'accepted', 'participants': rows}, 'source': source,
                   'stats_gain': dict(speed=1, stamina=1, power=1, guts=1, wisdom=1, skill_pt=1)}
        state = SimpleNamespace(turn=36, current_stats={k: 100 for k in departure.TABS})
        result = departure._ss(state, preview, source)
        quote = ss.ss_adaptation_income_quote(preview)
        self.assertEqual(result['ss_income_quote'], quote)
        self.assertEqual(quote['conditional_amount'], 100)
        self.assertEqual(result['held_offer']['conditional_income_points'], 100)
        self.assertNotIn('adaptation_points_if_all_win', preview)

    def test_adaptation_ocr_fallback_requires_complete_numeric(self):
        import cv2
        import numpy as np

        reader = self.modules['larc_vitality_preview'].read_overseas_adaptation_gain
        image = np.full((1280, 720, 3), 255, np.uint8)
        image[335:395, 24:180] = (255, 100, 0)
        cv2.putText(image, '+130', (46, 326), cv2.FONT_HERSHEY_SIMPLEX, 1.05, (0, 180, 255), 2, cv2.LINE_AA)
        with patch('pytesseract.image_to_string', side_effect=RuntimeError('mock unavailable')):
            result = reader(image, numeric_reader=lambda crop: ('+130', .98))
            self.assertEqual(result['adaptation_pt'], 130)
            self.assertEqual(result['read_basis'], 'same_frame_local_numeric_fallback')
        with patch('pytesseract.image_to_string', return_value='+3100'):
            result = reader(image, numeric_reader=lambda crop: ('+1300', .98))
            self.assertEqual(result['status'], 'abstained')
            self.assertIsNone(result['adaptation_pt'])
        with patch('pytesseract.image_to_string', return_value='+130'):
            def forbidden(crop):
                self.fail('successful primary read should not invoke fallback')
            result = reader(image, numeric_reader=forbidden)
            self.assertEqual(result['adaptation_pt'], 130)
            self.assertEqual(result['read_basis'], 'tesseract_complete_numeric')
