"""Offline scroll-only replay, including recovery and forward selection fallback."""
from copy import deepcopy
import hashlib
import importlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def sk(request, monkeypatch):
    packages = ('core', 'scripts', 'desktop', 'config')
    original = {k:v for k,v in sys.modules.items() if k.split('.')[0] in packages}
    for key in original:
        sys.modules.pop(key)
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:16384')
    monkeypatch.syspath_prepend(str(ROOT / request.param))
    try:
        yield importlib.import_module('core.autonomous_training.skills')
    finally:
        for key in list(sys.modules):
            if key.split('.')[0] in packages:
                sys.modules.pop(key)
        sys.modules.update(original)


def context():
    tiers = [dict(id='T0', skills=['大姐头气质']), dict(id='T1', skills=['要强'])]
    return dict(terminal_build=True, target_mode='race', turn_id='offline_turn61_terminal_batch_001',
                arc_policy=dict(enabled=True, mode='tiered_ladder', ladder=dict(tiers=tiers)),
                race_profile=dict(distance_type='short',style='front'))


def report():
    row = dict(name='大姐头气质', skill_id='cn:大姐头气质', reason='partial_row_not_planner_safe',
               source_evidence=[dict(page_index=1, normalized_row_bbox=[30,930,690,1029])])
    return dict(planner_observation=dict(skipped=[row],available_skills=[],owned_skills=[]),
                planner_dry_run=dict(status='ok'),parser_manifest=dict(current_skill_points=2794),
                resolver_summary={}, verdict=dict(planner_verdict='PLANNER_READY'),
                inventory_packet=dict(execution_allowed=False,allowed_action_ids=[],current_skill_points=2794),
                batch_plan=dict(selected_action_ids=[],execution_allowed=False))


def test_no_retry_for_regular_or_stale_or_conflicting_evidence(sk):
    for change in ('no_partial','earlier','disabled','ordinary','already_owned','excluded',
                   'full_conflict','second_batch','unreadable','untiered'):
        ctx, data = context(),report()
        obs = data['planner_observation']
        clip = obs['skipped'][0]
        if change == 'no_partial':
            obs['skipped'] = []
        elif change == 'earlier':
            ctx['terminal_build'] = False
        elif change == 'disabled':
            ctx['arc_policy']['enabled'] = False
        elif change == 'ordinary':
            clip.update(name='要强',skill_id='cn:要强')
        elif change == 'already_owned':
            obs['owned_skills'] = [clip['skill_id']]
        elif change == 'excluded':
            ctx['excluded_skill_ids'] = [clip['skill_id']]
        elif change == 'full_conflict':
            clip['source_evidence'].append(dict(page_index=2,normalized_row_bbox=[30,566,690,731]))
        elif change == 'second_batch':
            ctx['turn_id']='offline_turn61_terminal_batch_002'
        elif change == 'unreadable':
            clip['reason']='name_unknown'
        elif change == 'untiered':
            ctx['arc_policy']['ladder']={}
        assert sk._t0_reveal_request(ctx,data,3) is None, change


def test_target_page_including_last_page(sk):
    data=report()
    assert sk._t0_reveal_request(context(),data,3) == ('cn:大姐头气质',1)
    assert sk._t0_reveal_request(context(),data,2) == ('cn:大姐头气质',0)
    assert sk._t0_reveal_request(context(),data,1) is None
    assert sk._t0_reveal_request(context(),data,64) is None


def test_forward_fallback_replays_short_step_only_for_recorded_page(sk):
    purchase=importlib.import_module('core.autonomous_training.purchase')
    manifest={'overlap_evidence':[dict(page_index=1,verified=True,shift=359),
                                  dict(page_index=2,verified=True,shift=114,capture_action='scroll_skill_reveal_bottom')]}
    normal='row-overlap-hold'
    assert [purchase._forward_profile(manifest,i,normal) for i in (1,2,3)]==[normal,'reveal-bottom',normal]
    assert purchase._forward_profile({},1,'full-page')=='full-page'


@pytest.mark.parametrize('case',['full','still_clipped','normal','points_changed','stop',
                                 'ocr_failure','report_points_changed','different_bottom','lost_prior'])
def test_prepare_retries_only_once_without_mixing_snapshots(sk, tmp_path, monkeypatch, case):
    rng=np.random.default_rng(5831)
    canvas=rng.integers(0,255,(1450,660,3),dtype=np.uint8)
    snapshots={}
    for shift in [0,360,720,470]:
        frame=np.full((1280,720,3),245,dtype=np.uint8)
        frame[468:1029,30:690]=canvas[shift:shift+561]
        path=tmp_path/f'{shift}.png'
        path.write_bytes(cv2.imencode('.png',frame)[1].tobytes())
        snapshots[shift]=dict(page='skills',skill_list_at_top=shift==0,skill_list_at_bottom=shift==720,
            current_skill_points=2794,screenshot_path=str(path),frame_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            captured_at_unix_ms=100000,expires_at_unix_ms=700000,
            actions={k:{} for k in ('scroll_skill_overlap','scroll_skill_up','scroll_skill_reveal_bottom')})
    class Dev:
        endpoint=sk._ALLOWED_ENDPOINT
        context={}
        steps=[]
        y=0
        def capture(self):
            obs=deepcopy(snapshots[self.y])
            if case=='points_changed' and len(self.steps)>=3:
                obs['current_skill_points']=2700
            return obs
        capture_skill_scroll=capture
        def step(self,kind):
            self.steps.append(kind)
            if case=='stop' and len(self.steps)==3:
                raise RuntimeError('operator_stop')
            if kind=='scroll_skill_up':
                self.y-=360
            elif kind=='scroll_skill_overlap':
                self.y=min(self.y+360,720)
            elif kind=='scroll_skill_reveal_bottom':
                assert self.y==360
                self.y+=110
            else:
                pytest.fail('unexpected action '+kind)
            return {'observation':self.capture()}
    dev=Dev()
    manifests=[]
    def dry_run(**kwargs):
        manifest=kwargs['capture_manifest']
        manifests.append(manifest)
        out=report()
        if case=='lost_prior' and len(manifests)==1:
            out['inventory_packet']['allowed_action_ids']=['cn:紫电一闪']
        if len(manifests)==2 and case=='report_points_changed':
            out['parser_manifest']['current_skill_points']=2600
        if len(manifests)==2 and case in ('ocr_failure','different_bottom'):
            if case=='different_bottom':
                dev.y=360
            raise ValueError('skill_planner_ocr_unavailable')
        if case=='normal' or (len(manifests)==2 and case=='full'):
            out['planner_observation']['skipped']=[]
            out['inventory_packet']['allowed_action_ids']=['cn:大姐头气质']
        mod=importlib.import_module('scripts.plan_fresh_skill_acquisition')
        out['batch_plan']['reverse_scroll_shifts']=mod._harvest_reverse_shifts(manifest,kwargs['build_context'])
        return out
    monkeypatch.setattr(sk,'run_fresh_dry_run',dry_run)
    ctx=context()
    for key in ('planner_catalog','resolver_catalog'):
        ctx[key]=str(tmp_path/'fixture.json')
    (tmp_path/'fixture.json').write_text('{}')
    if case=='stop':
        with pytest.raises(RuntimeError,match='operator_stop'):
            sk.prepare_skills(dev,tmp_path/'prepare',ctx)
        return
    res=sk.prepare_skills(dev,tmp_path/'prepare',ctx)
    if case=='points_changed':
        assert res['status']=='blocked' and len(manifests)==1
        return
    if case in ('report_points_changed','different_bottom'):
        assert res['status']=='blocked' and len(manifests)==2 and res['tap_count']==0
        return
    assert res['status']=='ready'
    assert res['tap_count']==0 and res['purchase_executed'] is False
    if case=='normal':
        assert dev.steps==['scroll_skill_overlap']*2 and len(manifests)==1
        return
    assert dev.steps==['scroll_skill_overlap']*2+['scroll_skill_up']*2+[
        'scroll_skill_overlap','scroll_skill_reveal_bottom','scroll_skill_overlap']
    assert len(manifests)==2
    assert set(manifests[0]['captured_pages']).isdisjoint(manifests[1]['captured_pages'])
    assert manifests[1]['overlap_evidence'][1]['capture_action']=='scroll_skill_reveal_bottom'
    assert res['t0_reveal']['recovered'] == (case=='full')
    plan=json.loads(Path(res['batch_plan_path']).read_bytes())
    if case in ('ocr_failure','lost_prior'):
        expected='skill_planner_failed' if case=='ocr_failure' else 't0_retry_lost_candidates'
        assert res['t0_reveal']['fallback']==expected
        if case=='lost_prior':
            saved=json.loads(Path(res['inventory_path']).read_bytes())
            assert saved['allowed_action_ids']==['cn:紫电一闪']
        assert plan['reverse_scroll_shifts']==[360,360]
    else:
        assert plan['reverse_scroll_shifts']==[360,110,250]
    assert dev.y==720
