"""Offline factor reports. The event ledger is real, the provider and settings are stubs."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports
from test_shared_factor_profiles_daily import (
    BLUE, POW, W1, _perform, api, context, factor, observation, profile,
)

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "127.0.0.1:65535"


@pytest.mark.parametrize("backend", ["backend", "pacer/backend"])
@pytest.mark.parametrize("old_flag", [False, True])
def test_retired_push_event_is_read_only_compatibility(tmp_path, monkeypatch, backend, old_flag):
    with backend_imports(ROOT / backend):
        from desktop import notifications as notice
        for method in ("_seal", "_unseal", "_deliver"):
            monkeypatch.setattr(notice, method, Mock(side_effect=AssertionError(method)))
        provider = {"mode": "token", "protected": {"encrypted": "synthetic-opaque-data"}}
        saved = dict(schema_version=notice.SCHEMA, pushplus=provider,
                     events=dict(cut_hit=old_flag, task_failed=False, manual_takeover=False))
        path = tmp_path / notice.CONFIG
        path.parent.mkdir()
        path.write_text(json.dumps(saved), encoding="utf-8-sig")
        before = path.read_bytes()
        info = notice.status(tmp_path)
        assert info["configured"] and "synthetic-opaque-data" not in json.dumps(info)
        assert "cut_hit" not in info["events"]
        assert not any(item["event_id"] == "cut_hit" for item in info["event_catalog"])
        assert info["events"]["task_failed"] is info["events"]["manual_takeover"] is False
        assert info["events"]["career_completed"] is True
        assert notice.send_event(tmp_path, event_id="cut_hit", title="old", content="")["code"] == "invalid_request"
        with pytest.raises(notice.NotificationError, match="invalid_events"):
            notice.set_events(tmp_path, {"cut_hit": True})
        assert path.read_bytes() == before
        notice.set_events(tmp_path, {"career_completed": False})
        persisted = json.loads(path.read_bytes())
        assert persisted["pushplus"] == provider
        assert persisted["events"] == {**info["events"], "career_completed": False}
        for method in ("_seal", "_unseal", "_deliver"):
            getattr(notice, method).assert_not_called()


@pytest.mark.parametrize("events", [
    {"cut_hit": True, "unknown": False}, {"cut_hit": True, "task_completed": 1},
    {"cut_hit": "false"}, ["cut_hit"],
])
def test_retired_push_event_does_not_hide_invalid_config(tmp_path, events):
    with backend_imports(ROOT / "backend"):
        from desktop import notifications as notice
        path = tmp_path / notice.CONFIG
        path.parent.mkdir()
        path.write_text(json.dumps({**notice._defaults(), "events": events}), encoding="utf8")
        with pytest.raises(notice.NotificationError, match="saved_token_unreadable"):
            notice.status(tmp_path)
        with pytest.raises(notice.NotificationError, match="invalid_events"):
            notice.set_events(tmp_path, events)


def selection():
    cards = [
        dict(roll=0, rows=[factor(BLUE), factor(W1, 1)], score=20),
        dict(roll=1, rows=[factor(POW), factor("pink:长距离", 3), factor("green:绿因子"),
                           factor(W1, 2), factor("white:打基础", 1)], score=88.0000000001,
             contributions=[dict(key=W1, score=88.0000000001)]),
        dict(roll=2, rows=[factor("blue:耐力"), factor(W1, 3)], score=126),
    ]
    # A requirement can outrank the highest numerical score.
    return dict(done=True, rolls=2, free_rolls=1, best_roll=1, retained=cards[1],
                history=cards, tp_spent=30, jewel_spent=0)


@pytest.fixture
def pacer(tmp_path, monkeypatch):
    with backend_imports(ROOT / "pacer/backend"):
        from desktop import notifications as notice
        from core.career_runtime import series
        from scripts import larc_run_reporting
        cfg = notice._defaults()
        deliver = Mock(return_value=notice._result("accepted"))
        monkeypatch.setattr(notice, "installation_root", lambda *_: tmp_path)
        monkeypatch.setattr(notice, "_load", lambda *_: cfg)
        monkeypatch.setattr(notice, "_resolve_token", Mock(return_value="synthetic"))
        monkeypatch.setattr(notice, "_deliver", deliver)
        yield SimpleNamespace(notice=notice, deliver=deliver, cfg=cfg, series=series,
                              arc=larc_run_reporting._notify_career_outcome)


def test_formatter_includes_each_roll_and_actual_winner_without_private_metadata(pacer):
    data = selection()
    data["history"][1].update(screenshot_path="private-game-frame.png",
                              account="private-name", endpoint=ENDPOINT)
    initial = deepcopy(data)
    header, body = pacer.notice.factor_result_message(data, scenario="uaf", index=2, total=5,
                                                     finished_at=1700000000)
    assert "2★力量" in header and "3★长距离" in header
    assert "UAF" in body and "2/5" in body and "免费 1" in body and "TP 30" in body
    assert body.index("【保留】第 1 次重抽") < body.index("【放弃】原因子") < body.index("【放弃】第 2 次重抽")
    assert "2★弯道能手=88" in body and "1★打基础" in body and "2★绿因子" in body
    assert "总分 126" in body and "88.000" not in body and "结束时间" in body
    assert "private" not in header + body and ENDPOINT not in header + body
    assert data == initial


def test_formatter_takes_first_equal_group_without_a_saved_index(pacer):
    data = selection()
    data.pop("best_roll")
    data["history"][2] = dict(data["retained"], roll=2)
    _, body = pacer.notice.factor_result_message(data, scenario="larc")
    assert "【保留】第 1 次重抽" in body and "【放弃】第 2 次重抽" in body


def test_manual_picker_and_unread_rows_never_manufacture_a_score(pacer):
    data = selection()
    data.update(rolls=0, picker_last=2, tp_spent=0)
    data["history"].pop()
    data["history"][0]["score"] = None
    _, body = pacer.notice.factor_result_message(data, scenario="uaf")
    assert "接管选卡" in body and "3 组" in body
    assert body.count("未评分") == 2 and "总分 0" not in body
    assert "【放弃】第 2 次重抽" in body and "未读全" in body
    data = dict(done=True, rolls=0, unrecognized_factor_evidence={"frame_sha256":"private"})
    _, body = pacer.notice.factor_result_message(data, scenario="uaf")
    assert "未评分" in body and "总分 0" not in body and "private" not in body


@pytest.mark.parametrize("original,new,kept", [(3,1,0),(2,2,0),(1,3,1)])
def test_legacy_comparison_records_the_rejected_group_before_it_disappears(api,original,new,kept):
    from desktop.notifications import factor_result_message
    ctx = context(profile(), rerolls=1, tp=0, jewels=0)
    first = observation([factor(BLUE), factor(W1,original)],resource="free",amount=0)
    fresh = observation([factor(POW), factor(W1,new)],comparison=True)
    _perform(api,"factor_reroll",first,fresh,ctx)
    winner = observation(fresh["factor_observation"]["rows"]) if kept else first
    action = "select_new_factors" if kept else "select_original_factors"
    _perform(api,action,fresh,winner,ctx)
    assert api.choose(winner,ctx) == "confirm_factors"
    state = ctx["factor_selection"]
    assert [card["rows"][0]["key"] for card in state["history"]] == [BLUE, POW]
    assert [card["score"] for card in state["history"]] == [original*10,new*10]
    assert state.get("best_roll",0)==kept
    title,body = factor_result_message(state,scenario="harvest")
    assert ("力量" if kept else "速度") in title
    assert body.count("【放弃】")==1 and "2★力量" in body and "2★速度" in body


def test_legacy_short_read_does_not_copy_winner_into_unread_reroll(api):
    from desktop.notifications import factor_result_message
    ctx = context(profile(),rerolls=1,tp=0,jewels=0)
    first = observation([factor(BLUE),factor(W1,3)],resource="free",amount=0)
    unread = observation([],comparison=True,complete=False)
    _perform(api,"factor_reroll",first,unread,ctx)
    _perform(api,"select_original_factors",unread,first,ctx)
    assert api.choose(first,ctx)=="confirm_factors"
    _,body = factor_result_message(ctx["factor_selection"],scenario="harvest")
    assert "【保留】原因子" in body and body.count("3★弯道能手")==1
    assert "【放弃】第 1 次重抽" in body and "未评分" in body and "总分 0" not in body


def write(path, obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(obj),encoding="utf8")


def read(path):
    return json.loads(path.read_bytes())


def career(pacer, root, *, count=1, resume=False, submitted=True, factors=True):
    plan = dict(career_batch=dict(max_careers=count), factor_plan=dict(rerolls=2) if factors else None)
    log = SimpleNamespace(root=root, save=lambda k,v:write(root/k,v), load=lambda k:read(root/k),
                          check=lambda:None, event=Mock())
    def play(folder, current, fresh, index):
        state = dict(scenario="uaf",key=f"state-{index}",done=True,endpoint=ENDPOINT,final_page="home",
                     owner_plan_key=pacer.series.plan_key(current,ENDPOINT),factor_submitted=submitted,
                     factor_result=selection())
        write(folder/"state.json",state)
        return state
    return pacer.series.PortraitSeries(log,ENDPOINT,plan,Mock(side_effect=play),resume=resume)


@pytest.mark.parametrize("fail", [False,True])
def test_uaf_completion_once_per_round_across_resume_and_provider_failure(pacer,tmp_path,fail):
    root = tmp_path/"batch"
    if fail:
        pacer.deliver.side_effect = OSError("mock provider unavailable")
    owner = career(pacer,root,count=2)
    result,code = pacer.series.drive_series(owner)
    assert code==0 and result["career_batch"]["completed"]==owner.play.call_count==2
    assert pacer.deliver.call_count==2
    assert all(f"第 {i}/2 局" in c.args[2] for i,c in enumerate(pacer.deliver.call_args_list,1))
    again = career(pacer,root,count=2,resume=True)
    assert pacer.series.drive_series(again)[1]==0
    again.play.assert_not_called()
    assert pacer.deliver.call_count==2


def test_uaf_recovered_receipt_uses_existing_event_ledger(pacer,tmp_path):
    owner = career(pacer,tmp_path/"batch")
    owner.mark("running")
    owner.run(owner.root)
    checkpoint = read(owner.root/"series.json")
    pacer.deliver.assert_not_called()
    for _ in range(2):
        write(owner.root/"series.json",checkpoint)
        resumed=career(pacer,owner.root,resume=True)
        assert pacer.series.drive_series(resumed)[1]==0
        resumed.play.assert_not_called()
    pacer.deliver.assert_called_once()


def test_plain_uaf_sends_one_outcome_without_factors(pacer,tmp_path):
    owner=career(pacer,tmp_path/'plain',factors=False)
    # A verified final page is still required; don't publish a stray stored group.
    receipt,_=owner.run(owner.root)
    owner.finish(receipt)
    owner.finish(receipt)
    pacer.deliver.assert_called_once()
    title,content=pacer.deliver.call_args.args[1:3]
    assert title=='MaaUma 育成完成' and '第 1/1 局' in content
    assert '因子' not in content


@pytest.mark.parametrize('which',['date','terminal','checkpoint','retry','technical'])
def test_uaf_stops_follow_event_switch_and_are_deduplicated(pacer,tmp_path,which):
    from core.career_runtime.notices import ManualHandoff,notify_paused
    from core.career_runtime.screen import Hold
    owner=career(pacer,tmp_path/'batch')
    runner=SimpleNamespace(state=dict(turn=34))
    event='career_stopped' if which=='technical' else 'manual_takeover'
    error=Hold('PRIVATE') if which=='technical' else ManualHandoff('PRIVATE',point=which,turn=34)
    pacer.cfg['events'][event]=False
    notify_paused(owner,error,runner)
    pacer.deliver.assert_not_called()
    pacer.cfg['events'][event]=True
    for _ in range(2):
        notify_paused(owner,error,runner)
    pacer.deliver.assert_called_once()
    title,content=pacer.deliver.call_args.args[1:3]
    assert 'PRIVATE' not in content and '1/1' in content
    if which=='technical':
        assert '异常停止' in title
    else:
        assert '人工' in title
        assert ('手动学技' if which=='terminal' else '经典年6月上半月') in content


def test_user_pause_and_non_notifying_checkpoint_are_quiet(pacer,tmp_path):
    from core.career_runtime.notices import ManualHandoff,notify_paused
    from core.career_runtime.screen import Halt
    owner=career(pacer,tmp_path/'batch')
    notify_paused(owner,ManualHandoff('条件',point='checkpoint',turn=22,notify=False))
    (owner.root/'pause.flag').write_text('user')
    notify_paused(owner,Halt('已按要求暂停'))
    pacer.notice._resolve_token.assert_not_called()
    pacer.deliver.assert_not_called()


@pytest.mark.parametrize("case", ["disabled","muted","unsubmitted","pending","unfinished"])
def test_uaf_opt_out_and_incomplete_factor_selection(pacer,tmp_path,case):
    if case=="disabled":
        pacer.cfg["pushplus"]["mode"]="off"
    if case=="muted":
        pacer.cfg["events"]["career_completed"]=False
    o=career(pacer,tmp_path/"batch",submitted=case!="unsubmitted")
    receipt,_=o.run(o.root)
    state=read(o.root/"state.json")
    if case=="pending":
        state["factor_result"]["pending"]={"resource":"tp","amount":30}
    if case=="unfinished":
        state["factor_result"]["done"]=False
    write(o.root/"state.json",state)
    o.finish(receipt)
    assert o.batch["completed"]==1
    pacer.notice._resolve_token.assert_not_called()
    pacer.deliver.assert_not_called()


@pytest.mark.parametrize("case", ["full","no_history","stopped","muted","failure"])
def test_larc_uses_one_outcome_event_instead_of_two(pacer,tmp_path,case):
    hooks=SimpleNamespace(Path=Path,_read=read,_atomic_write_json=write)
    ctx=SimpleNamespace(root=tmp_path,run_id="career")
    summary=dict(career_complete=True,status="completed",completion_scope="normal_settlement",
                 output="batch/result",terminal_settlement=dict(ok=True,factor_selection=selection()))
    if case=="no_history":
        summary.pop("terminal_settlement")
    if case=="stopped":
        summary.update(status="stopped",career_complete=False)
    if case=="muted":
        pacer.cfg["events"]["career_completed"]=False
    if case=="failure":
        pacer.deliver.side_effect=OSError("mock provider unavailable")
    for _ in range(2):
        pacer.arc(hooks,ctx,summary)
    if case=="muted":
        pacer.deliver.assert_not_called()
        assert summary["notifications"]["career_completed"]["status"]=="muted"
    else:
        pacer.deliver.assert_called_once()
        body=pacer.deliver.call_args.args[2]
        if case in ("full","failure"):
            assert "凯旋门" in body and "【放弃】第 2 次重抽" in body
            assert summary["status"]=="completed"
        else:
            assert "【放弃】" not in body and "【保留】" not in body
