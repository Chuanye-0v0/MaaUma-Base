"""Offline tests for reusable parent auto-rotation and Beijing 05:00 cross-day resume."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

PACER = Path(__file__).resolve().parents[1] / "pacer/backend"
if str(PACER) not in sys.path:
    sys.path.insert(0, str(PACER))

from core.auto_trainer.parent_rotation import (  # noqa: E402
    beijing_game_day,
    can_resume_waiting_batch,
    make_rotation_state,
    match_borrowed_candidate,
    next_beijing_refresh_ts,
    normalize_parent_rotation,
    parse_borrow_remaining,
    record_run_borrow_outcome,
    resolve_next_run,
)
from core.career_runtime.series import PortraitSeries, drive_series  # noqa: E402
from core.uaf_cn.opening import opening_uses_explicit_parents, setup_action  # noqa: E402

BJ = timezone(timedelta(hours=8))


def _ts(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=BJ).timestamp()


def _own(entry_id, vid="100101", name="特别周", outfit="特别梦想家", score=18500):
    return dict(entry_id=entry_id, source="own", variant_id=vid, character_name=name,
                variant_name=outfit, score=score)


def _friend(owner="好友A", vid="106802", name="北部玄驹", outfit="压轴主角·庆鹤之志", score=22345, slot=0, **extra):
    base = dict(source="friend", owner_name=owner, variant_id=vid, character_name=name,
                variant_name=outfit, score=score, preferred_slot_index=slot)
    base.update(extra)
    return base


def _rotation_cfg(mode="borrow_then_own_resume", *, fallback=None, primary=None, **extra):
    cfg = dict(
        mode=mode,
        primary=primary if primary is not None else dict(left=_own("own-1"), right=_friend()),
    )
    if fallback is not None:
        cfg["fallback"] = fallback
    elif mode in ("borrow_then_own_resume", "own_only"):
        cfg["fallback"] = dict(left=_own("own-1"), right=_own("own-2", vid="100201", name="无声铃鹿", outfit="沉默之蓝", score=19000))
    cfg.update(extra)
    return normalize_parent_rotation(cfg)


class _MemLog:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.events = []

    def save(self, name, data):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def check(self):
        return None

    def event(self, kind, **fields):
        self.events.append((kind, fields))


def test_beijing_0500_rollover_and_next_refresh():
    before = _ts(2026, 12, 31, 4, 59, 59)
    at = _ts(2026, 12, 31, 5, 0, 0)
    assert beijing_game_day(before) == "2026-12-30"
    assert beijing_game_day(at) == "2026-12-31"
    assert next_beijing_refresh_ts(before) == at
    assert next_beijing_refresh_ts(at) == _ts(2027, 1, 1, 5, 0, 0)


def test_disabled_and_current_modes_preserve_legacy_default():
    assert normalize_parent_rotation(None) is None
    assert normalize_parent_rotation({}) is None
    assert normalize_parent_rotation({"mode": "current"}) is None
    assert normalize_parent_rotation({"enabled": False, "mode": "borrow_then_pause"}) is None
    assert opening_uses_explicit_parents({"mode": "parent"}, {}) is False


def test_fallback_supports_reusing_one_own_or_two_distinct_own_and_preserves_primary():
    p_left = _own("own-1")
    cfg_reuse = _rotation_cfg(fallback=dict(left=p_left, right=_own("own-2", score=17000)))
    assert cfg_reuse["primary"]["right"]["source"] == "friend"
    assert cfg_reuse["fallback"]["left"]["entry_id"] == "own-1"
    assert cfg_reuse["fallback"]["right"]["entry_id"] == "own-2"

    cfg_two = _rotation_cfg(fallback=dict(
        left=_own("own-3", score=16500),
        right=_own("own-4", score=16800),
    ))
    assert cfg_two["primary"]["left"]["entry_id"] == "own-1"
    assert cfg_two["fallback"]["left"]["entry_id"] == "own-3"

    with pytest.raises(ValueError, match="同一匹"):
        _rotation_cfg(fallback=dict(left=_own("own-1"), right=_own("own-1")))


@pytest.mark.parametrize("raw,expected", [
    ("本日剩余 0/15", 0),
    ("剩余次数 3/5", 3),
    ("还可借用 1 次", 1),
    ("本日借用次数已用完", 0),
    ("剩余0次", 0),
    ("无数字信息", None),
])
def test_parse_borrow_remaining_never_hardcodes_15(raw, expected):
    assert parse_borrow_remaining(raw) == expected


def test_match_same_slot_and_shifted_slot_and_persists_index():
    cfg = _rotation_cfg()
    target = cfg["primary"]["right"]
    same_rows = [dict(_friend(), index=0), dict(_friend(owner="好友B", score=20000), index=1)]
    m_same = match_borrowed_candidate(target, same_rows, preferred_index=0, list_state="ready")
    assert m_same["status"] == "matched_same_slot" and m_same["index"] == 0

    shifted_rows = [dict(_friend(owner="好友B", score=20000), index=0), dict(_friend(), index=3)]
    m_shift = match_borrowed_candidate(target, shifted_rows, preferred_index=0, list_state="ready")
    assert m_shift["status"] == "matched_shifted" and m_shift["index"] == 3

    st = make_rotation_state(cfg)
    dec = resolve_next_run(cfg, st, now_ts=_ts(2026, 12, 31, 10, 0), friend_match=m_shift)
    assert dec["action"] == "use_primary"
    assert st["preferred_friend_index"] == 3


def test_owner_changed_rep_and_unfollowed_missing_never_mark_exhausted_and_notify_once():
    cfg = _rotation_cfg(mode="borrow_then_own_resume", fallback_on_borrow_missing=True)
    target = cfg["primary"]["right"]
    st = make_rotation_state(cfg)
    t = _ts(2026, 12, 31, 11, 0)

    rep_rows = [dict(_friend(owner="好友A", vid="100101", name="特别周", outfit="特别梦想家", score=19999), index=0)]
    m_rep = match_borrowed_candidate(target, rep_rows, list_state="complete")
    assert m_rep["status"] == "owner_changed_rep"
    d1 = resolve_next_run(cfg, st, now_ts=t, friend_match=m_rep)
    d2 = resolve_next_run(cfg, st, now_ts=t + 60, friend_match=m_rep)
    assert d1["action"] == "use_fallback" and d1["notify"] is True
    assert d2["action"] == "use_fallback" and d2["notify"] is False
    assert st["exhausted_game_day"] is None

    m_miss = match_borrowed_candidate(target, [], list_state="complete")
    assert m_miss["status"] == "unfollowed_or_missing"
    d3 = resolve_next_run(cfg, st, now_ts=t + 120, friend_match=m_miss)
    assert d3["action"] == "use_fallback" and d3["notify"] is True
    assert st["exhausted_game_day"] is None


def test_loading_filtered_and_ambiguous_conflict_refuse_fallback_and_exhaustion():
    cfg = _rotation_cfg()
    target = cfg["primary"]["right"]
    st = make_rotation_state(cfg)
    t = _ts(2026, 12, 31, 11, 0)

    m_load = match_borrowed_candidate(target, [], list_state="loading")
    assert m_load["status"] == "list_loading_or_filtered"
    d_load = resolve_next_run(cfg, st, now_ts=t, friend_match=m_load)
    assert d_load["action"] == "wait" and st["exhausted_game_day"] is None

    dup_rows = [dict(_friend(), index=0), dict(_friend(), index=2)]
    m_dup = match_borrowed_candidate(target, dup_rows, list_state="ready")
    assert m_dup["status"] == "ambiguous_conflict"
    d_dup = resolve_next_run(cfg, st, now_ts=t, friend_match=m_dup)
    assert d_dup["action"] == "pause" and st["exhausted_game_day"] is None


def test_rejects_rows_requiring_follow_or_purchase():
    cfg = _rotation_cfg()
    target = cfg["primary"]["right"]
    rows = [dict(_friend(), index=0, requires_follow=True), dict(_friend(), index=1, requires_purchase=True)]
    m = match_borrowed_candidate(target, rows, list_state="complete")
    assert m["status"] == "owner_changed_rep"


def test_one_to_zero_to_dual_own_and_cross_0500_restore():
    cfg = _rotation_cfg(mode="borrow_then_own_resume")
    st = make_rotation_state(cfg)
    t_day1 = _ts(2026, 12, 30, 23, 30)
    d_ok = resolve_next_run(cfg, st, now_ts=t_day1, observed_remaining=1)
    assert d_ok["action"] == "use_primary"

    # Run finishes and remaining becomes 0 (manual usage adapted transparently)
    record_run_borrow_outcome(st, now_ts=t_day1 + 600, used_borrow=True, observed_remaining_after=0)
    assert st["exhausted_game_day"] == "2026-12-30"

    # Still before 05:00 Beijing -> stays on dual self-owned fallback
    t_before = _ts(2026, 12, 31, 4, 59, 59)
    d_fb = resolve_next_run(cfg, st, now_ts=t_before)
    assert d_fb["action"] == "use_fallback" and d_fb["role"] == "fallback"

    # At 05:00:00 Beijing -> clears exhaustion and restores primary borrow
    t_after = _ts(2026, 12, 31, 5, 0, 0)
    d_restore = resolve_next_run(cfg, st, now_ts=t_after)
    assert d_restore["action"] == "use_primary"
    assert d_restore["reason"] == "restored_after_refresh"
    assert st["exhausted_game_day"] is None


def test_borrow_wait_refresh_and_series_no_duplicate_or_ledger_reset(tmp_path, monkeypatch):
    cfg = _rotation_cfg(mode="borrow_wait_refresh")
    plan = dict(schema="maauma.uaf.plan.v1", career_batch={"max_careers": 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / "batch")
    t_exhaust = _ts(2026, 12, 31, 1, 0, 0)
    monkeypatch.setattr("time.time", lambda: t_exhaust)

    def _play(root, _plan, _fresh, n):
        st = dict(done=True, final_page="home", endpoint="emu-1", owner_plan_key=series.key, key=f"k-{n}")
        (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
        return st

    series = PortraitSeries(log, "emu-1", plan, _play, resume=False)
    # Complete round 1, exhaust borrow, enter waiting_refresh
    report1, code1 = series.run(series._folder(1))
    assert code1 == 0
    series.finish(report1)
    dec = series.resolve_parent_rotation(now_ts=t_exhaust, observed_remaining=0)
    assert dec["action"] == "wait_refresh"

    # drive_series exits cleanly releasing device without creating round-0002 (still before 05:00)
    out, code = drive_series(series)
    assert code == 0 and out["status"] == "waiting_refresh"
    assert series.batch["completed"] == 1 and series.batch["max_careers"] == 3
    assert not (series.root / "round-0002").exists()

    # Before 05:00, paused, disconnected, or unfinished run -> refuse resume
    assert series.check_refresh_resume(now_ts=_ts(2026, 12, 31, 4, 59, 59))[0] is False
    assert series.check_refresh_resume(now_ts=_ts(2026, 12, 31, 5, 0, 1), paused=True)[0] is False
    assert series.check_refresh_resume(now_ts=_ts(2026, 12, 31, 5, 0, 1), connected=False)[0] is False

    # After 05:00 on resume -> prepare() calls check_refresh_resume, clears wait, no duplicate
    monkeypatch.setattr("time.time", lambda: _ts(2026, 12, 31, 5, 0, 1))
    resumed = PortraitSeries(log, "emu-1", plan, _play, resume=True)
    resumed.prepare()
    assert resumed.batch["completed"] == 1 and resumed.batch["max_careers"] == 3
    assert resumed.batch["tp_items_used"] == 0 and resumed.batch["carrots_used"] == 0
    assert resumed.parent_rotation["waiting_refresh_until"] is None


def test_borrow_then_pause_and_own_only():
    cfg_pause = _rotation_cfg(mode="borrow_then_pause")
    st_p = make_rotation_state(cfg_pause)
    d = resolve_next_run(cfg_pause, st_p, now_ts=_ts(2026, 12, 31, 10, 0), observed_remaining=0)
    assert d["action"] == "pause" and d["reason"] == "exhausted_pause"

    cfg_own = _rotation_cfg(mode="own_only")
    st_o = make_rotation_state(cfg_own)
    d_o = resolve_next_run(cfg_own, st_o, now_ts=_ts(2026, 12, 31, 10, 0))
    assert d_o["action"] == "use_fallback" and d_o["reason"] == "own_only"


def test_uaf_opening_skips_auto_parents_when_explicit_rotation_present():
    import numpy as np
    im = np.zeros((1280, 720, 3), dtype=np.uint8)
    # Uma bright green button BGR (approx HSV H=45, S=200, V=220)
    im[945:1005, 480:560] = (50, 220, 120)
    page = SimpleNamespace(
        im=im,
        labels=[],
        text="",
        has=lambda pat, *args, **kwargs: pat in (
            '选择继承优俊少女|契合度', '因子一览', '请选择', '自动选择'
        ),
        point=lambda *args, **kwargs: None,
    )
    assert setup_action(page, {"name": "特别周"}, None, {}) == ("auto-parents", (518, 973))
    cfg = _rotation_cfg()
    assert setup_action(page, {"name": "特别周", "parent_rotation": cfg}, None, {}) is None


def test_parent_rotation_opening_decision_distinguishes_matched_empty_exhausted_and_spend():
    from core.uaf_cn.opening import parent_rotation_opening_decision
    cfg = _rotation_cfg(mode="borrow_then_own_resume")
    plan = {"name": "特别周", "parent_rotation": cfg}

    def _page(text="", *, empty=False, changed=2, spend=False):
        labels = [("更改", 180, 890), ("更改", 540, 890)][:changed]
        return SimpleNamespace(
            text=text,
            labels=labels,
            has=lambda pat, *args, **kwargs: (
                pat in ("选择继承优俊少女|契合度", "因子一览")
                or (empty and pat == "请选择")
                or (spend and pat == "宝石|购买|支付")
            ),
        )

    # Already matched filled parent -> continue without re-entering list
    st_ok = {"parent_rotation_match": "matched"}
    d_keep = parent_rotation_opening_decision(_page("今日剩余借用次数 15/15"), plan, st_ok, now_ts=_ts(2026, 12, 31, 6, 0))
    assert d_keep["action"] == "continue" and d_keep["reason"] == "already_matched_keep"

    # Filled but not yet verified -> needs_verify_current (do not blindly continue)
    st_chk = {}
    d_chk = parent_rotation_opening_decision(_page("今日剩余借用次数 15/15"), plan, st_chk, now_ts=_ts(2026, 12, 31, 6, 0))
    assert d_chk["action"] == "needs_verify_current"

    # Empty slot -> NEVER marked as 0/N daily exhaustion
    st_empty = {}
    d_empty = parent_rotation_opening_decision(_page("", empty=True, changed=1), plan, st_empty, now_ts=_ts(2026, 12, 31, 6, 0))
    assert d_empty["action"] == "open_slot2" and d_empty["reason"] == "empty_slot_not_exhausted"
    assert st_empty["parent_rotation_state"]["exhausted_game_day"] is None

    # Verified 0/N remaining -> triggers configured fallback
    st_zero = {}
    d_zero = parent_rotation_opening_decision(_page("本日剩余 0/15"), plan, st_zero, now_ts=_ts(2026, 12, 31, 6, 0))
    assert d_zero["action"] == "use_fallback" and d_zero["reason"] == "exhausted_fallback"

    # Unexpected spend prompt -> immediate pause
    d_spend = parent_rotation_opening_decision(_page("是否支付购买", spend=True), plan, {}, now_ts=_ts(2026, 12, 31, 6, 0))
    assert d_spend["action"] == "pause" and d_spend["reason"] == "parent_spend_prompt_unverified"


def test_harvest_empty_skill_list_hints_distinguish_reasons_and_bridge_parity():
    import hashlib
    import subprocess
    root = Path(__file__).resolve().parents[1]
    a = (root / "backend/core/autonomous_training/harvest.py").read_bytes().replace(b"\r\n", b"\n")
    b = (root / "pacer/backend/bridges/skills/backend/core/autonomous_training/harvest.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()

    script = r"""
import sys, threading
sys.path.insert(0, sys.argv[1])
import core.harvest_presets as hp
hp.validate_snapshot = lambda value, library=None: value
from core.autonomous_training.harvest import HarvestRunner

def base_preset(sl):
    return {"version": 1, "skill_list": sl, "factor_profile": None, "rerolls": 0, "tp_budget": 0, "jewel_budget": 0}

class HomeDev:
    endpoint = "emu-test"
    def __init__(self): self.context = {}
    def capture(self): return {"page": "home", "actions": {}, "endpoint": self.endpoint}
    def step(self, action, stop): raise AssertionError(action)

for name, preset, exp_detail, exp_text in [
    ("missing", None, "missing", "未配置技能清单"),
    ("cutoff", base_preset({"id": "l1", "name": "c", "tiers": [{"label": "T1", "skills": []}, {"label": "T2", "skills": ["cn:弧线大师"]}], "through": 1, "avoid": []}), "cutoff_empty", "当前截止档位下无候选技能"),
    ("avoided", base_preset({"id": "l2", "name": "a", "tiers": [{"label": "T1", "skills": ["cn:弧线大师"]}], "through": 1, "avoid": ["cn:弧线大师"]}), "all_avoided", "已全部列入禁买"),
]:
    dev, msgs = HomeDev(), []
    rep = HarvestRunner(dev, msgs.append, threading.Event(), preset=preset).run(update_team=False, execute=True, learn_skills=True)
    assert rep["skill_learning_skipped_reason"] == "skill_list_empty", (name, rep)
    assert rep["skill_learning_skipped_detail"] == exp_detail, (name, rep)
    assert any(exp_text in m.get("message", "") for m in msgs), (name, msgs)
print("OK")
"""
    res = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script, str(root / "backend")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr or res.stdout
    assert "OK" in res.stdout


def test_borrow_list_separated_from_summary_screen():
    from core.uaf_cn.opening import borrow_list_visible, evaluate_borrow_list_frame, inheritance_summary_visible
    cfg = _rotation_cfg(mode="borrow_then_own_resume")
    plan = {"name": "特别周", "parent_rotation": cfg}

    # Friend borrow list screen (even if title/footer text overlaps summary)
    list_page = SimpleNamespace(
        text="选择继承优俊少女 自有 借用 今日剩余借用次数 15/15 登记日",
        labels=[],
        has=lambda pat, *args, **kwargs: (
            pat in ("自有", "借用", "选择继承优俊少女|契合度", "因子一览")
            or ("剩余" in pat and "15/15" in "今日剩余借用次数 15/15")
            or ("登记日" in pat)
        ),
    )
    assert borrow_list_visible(list_page) is True
    assert inheritance_summary_visible(list_page) is False
    st = {}
    obs = evaluate_borrow_list_frame(list_page, plan, st, now_ts=_ts(2026, 12, 31, 6, 0))
    assert obs["action"] == "list_observed" and obs["remaining"] == 15
    assert st["parent_rotation_state"]["last_observed_remaining"] == 15

    # Verified 0/15 on borrow list triggers configured fallback
    zero_page = SimpleNamespace(
        text="今日剩余借用次数 0/15 自有 借用",
        labels=[],
        has=lambda pat, *args, **kwargs: pat in ("自有", "借用"),
    )
    assert borrow_list_visible(zero_page) is True
    obs_z = evaluate_borrow_list_frame(zero_page, plan, {}, now_ts=_ts(2026, 12, 31, 6, 0))
    assert obs_z["action"] == "use_fallback" and obs_z["remaining"] == 0


def test_compile_request_empty_and_all_avoided_downgrade_with_notice_and_preserve_input(tmp_path, monkeypatch):
    import core.uaf_cn.adapter as adapter_mod
    from core.uaf_cn.plan import compile_request
    ref = Path(__file__).resolve().parents[1] / ".build/tasks/0845-event-preferences-20261230/offline/assembled/pacer/backend/data/cn_uaf_end"
    if not (ref / "roster.json").is_file():
        pytest.skip("offline cn_uaf_end reference not present")

    # Point preflight to stubbed Policy/checked only when source tree lacks staged assets
    if not (adapter_mod.DATA.parent / "cn_uaf_end/roster.json").is_file():
        monkeypatch.setattr(adapter_mod, "checked", lambda _path: None)
        monkeypatch.setattr(adapter_mod, "Policy", lambda _data, plan: SimpleNamespace(
            local_version=plan.get("strategy_version"),
            version=plan["strategy"],
            strategy_id=plan["strategy_id"],
            variant=plan["variant"],
        ))

    def _req(ids, avoid, *, mode="regular", strategy_id="uaf.n1l.reserve"):
        return {
            "schema": "maauma.uaf.request.v1",
            "mode": mode,
            "strategy_id": strategy_id,
            "character_id": "106801",
            "finish": "list",
            "skill_list": {
                "id": "sample",
                "name": "sample",
                "tiers": [
                    {"id": "a", "label": "a", "skills": list(ids)},
                    {"id": "b", "label": "b", "skills": ["cn:弯道恢复"]},
                ],
                "through": 1,
                "avoid": list(avoid),
            },
        }

    # Normal active list remains untouched
    raw_normal = _req(["cn:弧线大师"], [])
    res_normal = compile_request(raw_normal, reference=ref)
    assert res_normal["finish"] == "list"
    assert res_normal.get("skill_learning_notice") is None
    assert res_normal["skill_list"] is not None

    for kind, ids, avoid, exp_detail in [
        ("no_active", [], [], "cutoff_empty"),
        ("forbidden", ["cn:弧线大师"], ["cn:弧线大师"], "all_avoided"),
    ]:
        raw = _req(ids, avoid)
        before = deepcopy(raw["skill_list"])
        compiled = compile_request(raw, reference=ref)
        assert raw["skill_list"] == before, kind
        assert compiled["finish"] == "skip", kind
        assert compiled["skill_list"] is None, kind
        assert compiled["spend_down"] is False, kind
        notice = compiled.get("skill_learning_notice")
        assert isinstance(notice, dict) and notice["reason"] == "skill_list_empty" and notice["detail"] == exp_detail
        assert notice["message"]

        # Summary and run event both expose the notice
        summary = adapter_mod.preflight(compiled)
        assert summary.get("skill_learning_notice") == notice
        log = _MemLog(tmp_path / f"series-{kind}")

        def _play(root, _plan, _fresh, n):
            st = dict(done=True, final_page="home", endpoint="emu-1", owner_plan_key=series.key, key=f"k-{n}")
            (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
            return st

        series = PortraitSeries(log, "emu-1", compiled, _play, resume=False)
        series.run(series._folder(1))
        assert any(k == "skill-learning-notice" and f["detail"] == exp_detail for k, f in log.events), log.events


def test_parent_rotation_match_generated_from_observed_parents_and_series_calls_hooks(tmp_path):
    from core.uaf_cn.opening import evaluate_borrow_list_frame, parent_rotation_opening_decision
    cfg = _rotation_cfg(mode="borrow_then_own_resume")
    plan = {"name": "特别周", "parent_rotation": cfg}

    summary_page = SimpleNamespace(
        text="今日剩余借用次数 15/15",
        labels=[("更改", 180, 890), ("更改", 540, 890)],
        has=lambda pat, *args, **kwargs: pat in ("选择继承优俊少女|契合度", "因子一览"),
    )

    # Without pre-injected parent_rotation_match: generated directly from observed_parents
    st_match = {"observed_parents": {"left": _own("own-1"), "right": _friend()}}
    d_match = parent_rotation_opening_decision(summary_page, plan, st_match, now_ts=_ts(2026, 12, 31, 6, 0))
    assert st_match["parent_rotation_match"] == "matched"
    assert d_match["action"] == "continue" and d_match["reason"] == "already_matched_keep"

    st_mismatch = {"observed_parents": {"left": _own("own-1"), "right": _friend(score=11111)}}
    d_mismatch = parent_rotation_opening_decision(summary_page, plan, st_mismatch, now_ts=_ts(2026, 12, 31, 6, 0))
    assert st_mismatch["parent_rotation_match"] == "mismatch"
    assert d_mismatch["action"] == "needs_verify_current" and d_mismatch["reason"] == "current_parent_mismatch"

    # Borrow list row matching (loading -> wait; matched -> candidate_matched; missing -> use_fallback)
    list_page = SimpleNamespace(
        text="自有 借用 今日剩余借用次数 10/15 登记日",
        labels=[],
        has=lambda pat, *args, **kwargs: pat in ("自有", "借用") or "登记日" in pat,
    )
    st_wait = {"observed_borrow_rows": [], "observed_borrow_list_state": "loading"}
    assert evaluate_borrow_list_frame(list_page, plan, st_wait, now_ts=_ts(2026, 12, 31, 6, 0))["action"] == "wait"

    st_hit = {"observed_borrow_rows": [dict(_friend(), index=2)], "observed_borrow_list_state": "ready"}
    obs_hit = evaluate_borrow_list_frame(list_page, plan, st_hit, now_ts=_ts(2026, 12, 31, 6, 0))
    assert obs_hit["action"] == "candidate_matched" and obs_hit["index"] == 2
    assert st_hit["parent_rotation_match"] == "matched"

    # Series.finish() actually persists parent_borrow_outcome via record_parent_borrow
    log = _MemLog(tmp_path / "series-borrow")
    plan_series = dict(schema="maauma.uaf.plan.v1", career_batch={"max_careers": 2}, parent_rotation=cfg)

    def _play(root, _plan, _fresh, n):
        st = dict(
            done=True, final_page="home", endpoint="emu-1", owner_plan_key=series.key, key=f"k-{n}",
            parent_borrow_outcome=dict(used_borrow=True, observed_remaining_after=0),
        )
        (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
        return st

    series = PortraitSeries(log, "emu-1", plan_series, _play, resume=False)
    rep, code = series.run(series._folder(1))
    assert code == 0
    series.finish(rep)
    assert series.parent_rotation["last_observed_remaining"] == 0
    assert series.parent_rotation["exhausted_game_day"] is not None


def test_parent_rotation_2tab_and_exhausted_toast():
    from core.auto_trainer.parent_rotation import parse_borrow_remaining
    from core.uaf_cn.opening import (
        borrow_list_visible, inheritance_summary_visible,
        parent_picker_tab_point, parse_picker_borrow_remaining,
    )

    assert parse_borrow_remaining('今日无剩余借用次数') == 0
    assert parse_borrow_remaining('剩余05:53 35/100 剩余1:42:48 2/5') is None
    assert parse_borrow_remaining('今日剩余借用次数 1/15') == 1
    assert parse_borrow_remaining('今日剩余借用次数 0/15') == 0

    class FakePage:
        def __init__(self, labels):
            self.labels = labels
            self.im = None
            self.text = ' '.join(s for s, _, _ in labels)

        def has(self, pat, y0=0, y1=1280, x0=0, x1=720):
            import re
            return any(y0 <= y <= y1 and x0 <= x <= x1 and re.search(pat, s) for s, x, y in self.labels)

        def point(self, pat, y0=0, y1=1280, x0=0, x1=720):
            import re
            for s, x, y in self.labels:
                if y0 <= y <= y1 and x0 <= x <= x1 and re.search(pat, s):
                    return (x, y)
            return None

    # Synthetic 2-tab 50/50 layout (no 活动 tab)
    p_2tab = FakePage([
        ('优俊少女名人堂', 180, 657),
        ('借用', 540, 657),
        ('显示因子', 86, 991),
        ('确定', 356, 1078),
        ('因子一览', 623, 1078),
        ('剩余05:20', 239, 50),
        ('今日剩余借用次数', 578, 382),
        ('0/15', 577, 407),
    ])
    assert borrow_list_visible(p_2tab) is True
    assert inheritance_summary_visible(p_2tab) is False
    assert parent_picker_tab_point(p_2tab, 'own') == (180, 657)
    assert parent_picker_tab_point(p_2tab, 'borrow') == (540, 657)
    assert parse_picker_borrow_remaining(p_2tab) == 0

    # Real toast overrides everything
    p_toast = FakePage([
        ('优俊少女名人堂', 132, 657),
        ('借用', 361, 656),
        ('今日无剩余借用次数', 361, 639),
        ('因子一览', 623, 1078),
    ])
    assert borrow_list_visible(p_toast) is True
    assert parse_picker_borrow_remaining(p_toast) == 0


def test_lightweight_picker_capture_and_abc_rotation():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import (
        evaluate_borrow_list_frame, parse_selected_parent_from_picker,
    )

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    def _make_picker_frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='1/15'):
        im = np.full((1280, 720, 3), 245, dtype=np.uint8)
        tab_cx = 132 if tab_active == 'own' else 360 if tab_active == 'borrow' else 588
        im[640:674, tab_cx - 60:tab_cx + 60] = (50, 210, 80)  # bright green active tab
        if ring_col is not None:
            cols = (88, 222, 356, 490, 625)
            cx = cols[ring_col]
            im[755:825, cx - 55:cx - 45] = (40, 215, 70)
            im[755:825, cx + 45:cx + 55] = (40, 215, 70)
        tokens = [
            _tok('优俊少女名人堂', 132, 657),
            _tok('借用', 360, 656),
            _tok('活动', 588, 657),
            _tok('移除', 88, 777),
            _tok('显示因子', 86, 991),
            _tok('确定', 356, 1078),
            _tok('因子一览', 623, 1078),
        ]
        if ring_col is not None:
            cx = (88, 222, 356, 490, 625)[ring_col]
            tokens.append(_tok(score, cx, 845))
        if tab_active == 'borrow':
            tokens.extend([
                _tok(owner, 577, 350),
                _tok('今日剩余借用次数', 578, 382),
                _tok(rem, 577, 407),
            ])
        return Page(im, {'tokens': tokens})

    # Borrow capture reads friend target, owner, score, slot, remaining, and thumbnail.
    p_borrow = _make_picker_frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='1/15')
    rb = parse_selected_parent_from_picker(p_borrow, expected_source='friend')
    assert rb['ok'] is True
    assert rb['target'] == {
        'source': 'friend',
        'score': 22804,
        'preferred_slot_index': 1,
        'capture_mode': 'picker_lightweight',
        'owner_name': '雪',
    }
    assert rb['remaining'] == 1
    assert len(rb['portrait_png_base64']) > 20

    # Wrong tab and unselected ring are rejected safely.
    assert parse_selected_parent_from_picker(p_borrow, expected_source='own')['reason'] == 'wrong_tab'
    p_no_ring = _make_picker_frame(tab_active='borrow', ring_col=None)
    assert parse_selected_parent_from_picker(p_no_ring, expected_source='friend')['reason'] == 'no_card_selected'

    # Own capture reads own target cleanly.
    p_own = _make_picker_frame(tab_active='own', ring_col=2, score='509')
    ro = parse_selected_parent_from_picker(p_own, expected_source='own')
    assert ro['ok'] is True
    assert ro['target'] == {
        'source': 'own',
        'score': 509,
        'preferred_slot_index': 2,
        'capture_mode': 'picker_lightweight',
    }

    # normalize_parent_rotation accepts lightweight A+B+C and auto-inherits fallback.left from primary.left.
    cfg = normalize_parent_rotation({
        'mode': 'borrow_then_own_resume',
        'primary': {
            'left': ro['target'],
            'right': rb['target'],
        },
        'fallback': {
            'right': {'source': 'own', 'score': 508, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'},
        },
    })
    assert cfg['fallback']['left'] == ro['target']
    assert cfg['fallback']['right']['score'] == 508

    # Matching lightweight B on borrow list succeeds.
    ev_b = evaluate_borrow_list_frame(p_borrow, {'parent_rotation': cfg}, {})
    assert ev_b['action'] == 'candidate_matched'
    assert ev_b['index'] == 1

    # Matching lightweight C on own tab when fallback active selects card 1.
    p_own_c = _make_picker_frame(tab_active='own', ring_col=1, score='508')
    ev_c = evaluate_borrow_list_frame(
        p_own_c,
        {'parent_rotation': cfg},
        {'parent_rotation_state': {'active_role': 'fallback'}},
    )
    assert ev_c['action'] == 'select_parent_card'
    assert ev_c['index'] == 1

    # Scrolled-row green ring (ring_cy=835, y=785..885, score 16,667 at y=900 in col 3).
    im_scroll = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im_scroll[640:674, 132 - 60:132 + 60] = (50, 210, 80)  # active own tab
    cx_scroll = 490
    im_scroll[785:885, cx_scroll - 55:cx_scroll - 45] = (40, 215, 70)
    im_scroll[785:885, cx_scroll + 45:cx_scroll + 55] = (40, 215, 70)
    tokens_scroll = [
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('活动', 588, 657),
        _tok('显示因子', 86, 991),
        _tok('确定', 356, 1078),
        _tok('因子一览', 623, 1078),
        _tok('16,667', cx_scroll, 900),
    ]
    p_scroll = Page(im_scroll, {'tokens': tokens_scroll})
    rs = parse_selected_parent_from_picker(p_scroll, expected_source='own')
    assert rs['ok'] is True
    assert rs['target']['source'] == 'own'
    assert rs['target']['score'] == 16667
    cfg_scroll = normalize_parent_rotation({
        'mode': 'borrow_then_own_resume',
        'primary': {'left': ro['target'], 'right': rb['target']},
        'fallback': {'right': rs['target']},
    })
    ev_scroll = evaluate_borrow_list_frame(
        p_scroll,
        {'parent_rotation': cfg_scroll},
        {'parent_rotation_state': {'active_role': 'fallback'}},
    )
    assert ev_scroll['action'] == 'select_parent_card'
    assert ev_scroll['point'] == (490, 835)


def test_unattended_borrow_confirm_and_exhausted_fallback_flow():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import (
        evaluate_borrow_list_frame, parent_rotation_opening_decision,
    )

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    def _frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='0/15', confirm_green=False):
        im = np.full((1280, 720, 3), 245, dtype=np.uint8)
        tab_cx = 132 if tab_active == 'own' else 360
        im[640:674, tab_cx - 60:tab_cx + 60] = (50, 210, 80)
        if ring_col is not None:
            cx = (88, 222, 356, 490, 625)[ring_col]
            im[755:825, cx - 55:cx - 45] = (40, 215, 70)
            im[755:825, cx + 45:cx + 55] = (40, 215, 70)
        if confirm_green:
            im[1050:1106, 280:432] = (50, 210, 80)
        tokens = [
            _tok('优俊少女名人堂', 132, 657),
            _tok('借用', 360, 656),
            _tok('活动', 588, 657),
            _tok('移除', 88, 777),
            _tok('显示因子', 86, 991),
            _tok('返回', 115, 1078),
            _tok('确定', 356, 1078),
            _tok('因子一览', 623, 1078),
        ]
        if ring_col is not None:
            cx = (88, 222, 356, 490, 625)[ring_col]
            tokens.append(_tok(score, cx, 845))
        if tab_active == 'borrow':
            tokens.extend([
                _tok(owner, 577, 350),
                _tok('今日剩余借用次数', 578, 382),
                _tok(rem, 577, 407),
            ])
        return Page(im, {'tokens': tokens})

    cfg = normalize_parent_rotation({
        'mode': 'borrow_then_own_resume',
        'primary': {
            'left': {'source': 'own', 'score': 11998, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight'},
            'right': {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight', 'owner_name': '雪'},
        },
        'fallback': {
            'right': {'source': 'own', 'score': 16667, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'},
        },
    })
    plan = {'name': '特别周', 'parent_rotation': cfg}

    # 1. 0/15 exhaustion on borrow tab -> use_fallback -> next frame switches to own tab (no loop)
    st = {}
    p_exhausted = _frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='0/15')
    d1 = evaluate_borrow_list_frame(p_exhausted, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert d1['action'] == 'use_fallback'
    assert st['parent_rotation_state']['active_role'] == 'fallback'

    d2 = evaluate_borrow_list_frame(p_exhausted, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert d2['action'] == 'switch_tab' and d2['tab'] == 'own'

    # 2. On own tab: select C -> confirm green 确定 -> or gray 确定 returns 返回 (already equipped)
    p_own_c = _frame(tab_active='own', ring_col=1, score='16,667', confirm_green=False)
    d3 = evaluate_borrow_list_frame(p_own_c, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert d3['action'] == 'select_parent_card' and d3['index'] == 1

    st['parent_fallback_card_tapped'] = True
    p_own_c_green = _frame(tab_active='own', ring_col=1, score='16,667', confirm_green=True)
    d4 = evaluate_borrow_list_frame(p_own_c_green, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert d4['action'] == 'confirm_parent_card' and d4['reason'] == 'confirm_fallback_own' and d4['point'] == (356, 1078)

    d4b = evaluate_borrow_list_frame(p_own_c, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert d4b['action'] == 'confirm_parent_card' and d4b['reason'] == 'confirm_fallback_already_equipped' and d4b['point'] == (115, 1078)

    # 3. Primary borrow B confirm flow (green 确定 and gray 确定 already equipped)
    st_b = {}
    p_b = _frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='3/15', confirm_green=False)
    db1 = evaluate_borrow_list_frame(p_b, plan, st_b, now_ts=_ts(2026, 12, 31, 12, 0))
    assert db1['action'] == 'candidate_matched'

    st_b['parent_borrow_card_tapped'] = True
    p_b_green = _frame(tab_active='borrow', ring_col=1, score='22,804', owner='雪', rem='3/15', confirm_green=True)
    db2 = evaluate_borrow_list_frame(p_b_green, plan, st_b, now_ts=_ts(2026, 12, 31, 12, 0))
    assert db2['action'] == 'confirm_parent_card' and db2['reason'] == 'confirm_borrow_card' and db2['point'] == (356, 1078)

    db2b = evaluate_borrow_list_frame(p_b, plan, st_b, now_ts=_ts(2026, 12, 31, 12, 0))
    assert db2b['action'] == 'confirm_parent_card' and db2b['reason'] == 'confirm_borrow_already_equipped' and db2b['point'] == (115, 1078)

    # 4. Post-confirm summary auto-continues when parent_rotation_match == 'matched'
    summary = SimpleNamespace(
        text='今日剩余借用次数 3/15',
        labels=[('更改', 180, 890), ('更改', 540, 890)],
        has=lambda pat, *args, **kwargs: pat in ('选择继承优俊少女|契合度', '因子一览'),
    )
    st_post = {'parent_rotation_match': 'matched', 'parent_rotation_state': st['parent_rotation_state']}
    ds = parent_rotation_opening_decision(summary, plan, st_post, now_ts=_ts(2026, 12, 31, 22, 0))
    assert ds['action'] == 'continue' and ds['point'] == (360, 1080)


def test_picker_bilateral_ring_factors_toggle_and_auto_scroll():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import (
        evaluate_borrow_list_frame, parse_selected_parent_from_picker,
    )

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    def _base(tab_active='own', factors_on=False, scores=()):
        im = np.full((1280, 720, 3), 245, dtype=np.uint8)
        tab_cx = 132 if tab_active == 'own' else 360
        im[640:674, tab_cx - 60:tab_cx + 60] = (50, 210, 80)
        if factors_on:
            im[965:1015, 25:220] = (50, 210, 80)
        tokens = [
            _tok('优俊少女名人堂', 132, 657),
            _tok('借用', 360, 656),
            _tok('活动', 588, 657),
            _tok('显示因子 开' if factors_on else '显示因子 关', 115, 991),
            _tok('返回', 115, 1078),
            _tok('确定', 356, 1078),
            _tok('因子一览', 623, 1078),
        ]
        for s, cx, y in scores:
            tokens.append(_tok(s, cx, y))
        if tab_active == 'borrow':
            tokens.extend([
                _tok('今日剩余借用次数', 578, 382),
                _tok('3/15', 577, 407),
            ])
        return im, tokens

    # 1. Top-left green marker alone (no right-side arc) must NOT trigger card selection.
    im_marker, tok_marker = _base(tab_active='own', factors_on=False, scores=[('19,203', 222, 845)])
    im_marker[755:790, 222 - 55:222 - 25] = (40, 215, 70)
    assert parse_selected_parent_from_picker(Page(im_marker, {'tokens': tok_marker}), expected_source='own')['reason'] == 'no_card_selected'

    # 2. 显示因子 开: read-only capture reports factors_display_on; automation toggles it off.
    im_on, tok_on = _base(tab_active='own', factors_on=True, scores=[])
    im_on[755:825, 222 - 55:222 - 45] = (40, 215, 70)
    im_on[755:825, 222 + 45:222 + 55] = (40, 215, 70)
    p_on = Page(im_on, {'tokens': tok_on})
    assert parse_selected_parent_from_picker(p_on, expected_source='own')['reason'] == 'factors_display_on'

    cfg = normalize_parent_rotation({
        'mode': 'borrow_then_own_resume',
        'primary': {
            'left': {'source': 'own', 'score': 11998, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight'},
            'right': {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight', 'owner_name': '雪'},
        },
        'fallback': {
            'right': {'source': 'own', 'score': 16667, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'},
        },
    })
    plan = {'name': '特别周', 'parent_rotation': cfg}
    st_fb = {'parent_rotation_state': {'active_role': 'fallback'}}
    assert evaluate_borrow_list_frame(p_on, plan, st_fb)['action'] == 'toggle_factors_off'

    # 3. Target missing on current page -> scroll_parent_list; same sig next frame -> bottom stop.
    im_off, tok_off = _base(tab_active='own', factors_on=False, scores=[('30,680', 88, 845), ('31,458', 222, 845)])
    p_off = Page(im_off, {'tokens': tok_off})
    d_scroll = evaluate_borrow_list_frame(p_off, plan, st_fb)
    assert d_scroll['action'] == 'scroll_parent_list'
    assert d_scroll['gesture'] == (360, 910, 360, 725, 480)
    assert d_scroll['sig']

    st_fb['parent_list_scrolls'] = 1
    st_fb['parent_list_last_sig'] = d_scroll['sig']
    d_stop = evaluate_borrow_list_frame(p_off, plan, st_fb)
    assert d_stop['action'] == 'list_observed' and d_stop['reason'] == 'own_tab_target_not_found'

    # Borrow tab missing -> also scrolls down to search.
    im_b, tok_b = _base(tab_active='borrow', factors_on=False, scores=[('30,680', 88, 845), ('31,458', 222, 845)])
    p_b = Page(im_b, {'tokens': tok_b})
    db_scroll = evaluate_borrow_list_frame(p_b, plan, {})
    assert db_scroll['action'] == 'scroll_parent_list'
    assert db_scroll['gesture'] == (360, 910, 360, 725, 480)

    # 4. Bright-green clothes inside the portrait above (18,925) must NOT hijack the real ring (16,645).
    im_clothes, tok_clothes = _base(tab_active='own', factors_on=False, scores=[('18,925', 490, 766), ('16,645', 490, 923)])
    im_clothes[725:755, 490 - 30:490 + 30] = (40, 215, 70)  # inner green clothes above
    im_clothes[790:912, 490 - 55:490 - 45] = (40, 215, 70)  # real ring left arc
    im_clothes[790:912, 490 + 45:490 + 55] = (40, 215, 70)  # real ring right arc
    res_clothes = parse_selected_parent_from_picker(Page(im_clothes, {'tokens': tok_clothes}), expected_source='own')
    assert res_clothes['ok'] is True
    assert res_clothes['target']['score'] == 16645


def test_panel_preferred_role_live_switch():
    import numpy as np
    from core.auto_trainer.parent_rotation import make_rotation_state, resolve_next_run
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import evaluate_borrow_list_frame

    base = {
        'mode': 'borrow_then_own_resume',
        'primary': {
            'left': {'source': 'own', 'score': 11998, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight'},
            'right': {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight', 'owner_name': '雪'},
        },
        'fallback': {
            'right': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
        },
    }
    cfg_primary = normalize_parent_rotation({**base, 'preferred_role': 'primary'})
    assert 'preferred_role' not in cfg_primary
    cfg_fb = normalize_parent_rotation({**base, 'preferred_role': 'fallback'})
    assert cfg_fb['preferred_role'] == 'fallback'

    st_fb = make_rotation_state(cfg_fb)
    assert st_fb['active_role'] == 'fallback'
    dec = resolve_next_run(cfg_fb, st_fb, now_ts=_ts(2026, 12, 31, 14, 0), observed_remaining=5)
    assert dec['action'] == 'use_fallback' and dec['reason'] == 'manual_fallback_selected'

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im[640:674, 360 - 60:360 + 60] = (50, 210, 80)  # active borrow tab
    tokens = [
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('活动', 588, 657),
        _tok('显示因子 关', 115, 991),
        _tok('确定', 356, 1078),
        _tok('今日剩余借用次数', 578, 382),
        _tok('5/15', 577, 407),
        _tok('雪', 577, 350),
        _tok('22,804', 222, 845),
    ]
    p_borrow = Page(im, {'tokens': tokens})

    # With preferred_role='fallback', immediately switch to own tab even with 5/15 remaining.
    obs_fb = evaluate_borrow_list_frame(p_borrow, {'parent_rotation': cfg_fb}, {}, now_ts=_ts(2026, 12, 31, 14, 0))
    assert obs_fb['action'] == 'switch_tab' and obs_fb['tab'] == 'own'

    # Clearing preferred_role restores normal borrow B matching.
    obs_b = evaluate_borrow_list_frame(p_borrow, {'parent_rotation': cfg_primary}, {}, now_ts=_ts(2026, 12, 31, 14, 0))
    assert obs_b['action'] == 'candidate_matched' and obs_b['index'] == 1


def test_ordinary_setup_and_library_save_parent_rotation():
    from scripts.larc_ordinary_setup import parse_ordinary_setup

    left_a = {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'}
    right_b = {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight', 'owner_name': '雪'}
    right_c = {'source': 'own', 'score': 19134, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'}

    # Partial draft (A + C without B) saves cleanly without blocking user edits
    partial = parse_ordinary_setup({
        'character_id': '106801',
        'character_name': '北部玄驹',
        'parent_selection': {'left': left_a},
        'parent_rotation': {
            'mode': 'borrow_then_own_resume',
            'preferred_role': 'fallback',
            'primary': {'left': left_a},
            'fallback': {'left': left_a, 'right': right_c},
        },
    })
    assert partial['parent_rotation']['mode'] == 'borrow_then_own_resume'
    assert partial['parent_rotation']['preferred_role'] == 'fallback'
    assert partial['parent_rotation']['fallback']['right']['score'] == 19134

    # Full A + B + C preserves friend owner_name and preferred_role
    full = parse_ordinary_setup({
        'character_id': '106801',
        'character_name': '北部玄驹',
        'parent_selection': {'left': left_a},
        'parent_rotation': {
            'mode': 'borrow_then_own_resume',
            'preferred_role': 'fallback',
            'primary': {'left': left_a, 'right': right_b},
            'fallback': {'left': left_a, 'right': right_c},
        },
    })
    assert full['parent_rotation']['primary']['right']['owner_name'] == '雪'
    assert full['parent_rotation']['preferred_role'] == 'fallback'


def test_both_slots_empty_fills_slot1_then_slot2():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import (
        _empty_slot_plus_point, evaluate_borrow_list_frame, parent_rotation_opening_decision,
    )

    plan = {
        'name': '北部玄驹',
        'parent_rotation': normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'primary': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'},
            },
            'fallback': {
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }

    # Both empty -> must tap slot 1 first (game ignores slot 2 while slot 1 is empty)
    both_empty = SimpleNamespace(
        text='选择继承优俊少女 请选择 因子一览',
        labels=[('请选择', 220, 770), ('请选择', 560, 770)],
        has=lambda pat, *args, **kwargs: pat in ('选择继承优俊少女|契合度', '因子一览', '请选择'),
    )
    d1 = parent_rotation_opening_decision(both_empty, plan, {}, now_ts=_ts(2026, 12, 31, 20, 10))
    assert d1['action'] == 'open_slot1' and d1['point'] == (112, 796)

    # Dynamic green '+' centroid detection on synthetic 1280x720 BGR image
    im_plus = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im_plus[788:809, 105:126] = (50, 210, 80)   # center (115, 798)
    im_plus[788:809, 444:465] = (50, 210, 80)   # center (454, 798)
    p_plus = SimpleNamespace(im=im_plus)
    assert _empty_slot_plus_point(p_plus, 'left') == (115, 798)
    assert _empty_slot_plus_point(p_plus, 'right') == (454, 798)

    # Inside picker with parent_picking_slot='left': select A (16,645) then confirm slot='left'
    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im[640:674, 132 - 60:132 + 60] = (50, 210, 80)  # own tab active
    tokens = [
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('显示因子 关', 115, 991),
        _tok('确定', 356, 1078),
        _tok('返回', 115, 1078),
        _tok('16,645', 490, 845),
    ]
    st_left = {'parent_picking_slot': 'left'}
    p_own = Page(im, {'tokens': tokens})
    obs_sel = evaluate_borrow_list_frame(p_own, plan, st_left)
    assert obs_sel['action'] == 'select_parent_card' and obs_sel['slot'] == 'left'

    im_green = im.copy()
    im_green[1050:1106, 280:432] = (50, 210, 80)
    st_left['parent_fallback_card_tapped'] = True
    obs_ok = evaluate_borrow_list_frame(Page(im_green, {'tokens': tokens}), plan, st_left)
    assert obs_ok['action'] == 'confirm_parent_card' and obs_ok['slot'] == 'left'

    # Once slot 1 is filled and slot 2 is empty -> open_slot2
    slot1_filled = SimpleNamespace(
        text='选择继承优俊少女 更改 请选择 因子一览',
        labels=[('更改', 180, 890), ('请选择', 560, 770)],
        has=lambda pat, *args, **kwargs: pat in ('选择继承优俊少女|契合度', '因子一览', '请选择'),
    )
    d2 = parent_rotation_opening_decision(slot1_filled, plan, {}, now_ts=_ts(2026, 12, 31, 20, 10))
    assert d2['action'] == 'open_slot2' and d2['point'] == (451, 796)


def test_borrow_tab_taps_score_candidate_to_verify_owner_before_scrolling():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import _picker_grid_sig, evaluate_borrow_list_frame

    plan = {
        'name': '北部玄驹',
        'parent_rotation': normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'fallback_on_borrow_missing': True,
            'primary': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'},
            },
            'fallback': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    base_im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    base_im[640:674, 360 - 60:360 + 60] = (50, 210, 80)  # borrow tab active
    base_tokens = [
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('剩余2次', 360, 632),
        _tok('显示因子 关', 115, 991),
        _tok('确定', 356, 1078),
        _tok('返回', 115, 1078),
        _tok('18,016', 356, 845),  # col 2, point=(356, 780)
    ]

    # 1. Score 18,016 visible without owner_name on panel -> must tap it to inspect owner name
    st1 = {}
    obs1 = evaluate_borrow_list_frame(Page(base_im, {'tokens': base_tokens}), plan, st1, now_ts=_ts(2026, 12, 31, 20, 30))
    assert obs1['action'] == 'probe_borrow_card'
    assert obs1['reason'] == 'inspect_borrow_score_candidate'
    assert obs1['point'][0] == 356
    assert obs1['tried_key'] == [2, 780 // 30]

    # 2. Next frame shows matching owner_name '阿帕茶切切号' and bright green 确定 -> confirm!
    im_confirm = base_im.copy()
    im_confirm[1050:1106, 280:432] = (50, 210, 80)
    tokens_match = base_tokens + [_tok('阿帕茶切切号', 575, 352)]
    st2 = {'parent_borrow_card_tapped': True, 'parent_borrow_tried_points': [obs1['tried_key']]}
    obs2 = evaluate_borrow_list_frame(Page(im_confirm, {'tokens': tokens_match}), plan, st2, now_ts=_ts(2026, 12, 31, 20, 30))
    assert obs2['action'] == 'confirm_parent_card' and obs2['reason'] == 'confirm_borrow_card'

    # 3. Different owner '路人甲' after tapping -> must NOT loop on card, must scroll down
    tokens_wrong = base_tokens + [_tok('路人甲', 575, 352)]
    st3 = {'parent_borrow_card_tapped': True, 'parent_borrow_tried_points': [obs1['tried_key']]}
    obs3 = evaluate_borrow_list_frame(Page(base_im, {'tokens': tokens_wrong}), plan, st3, now_ts=_ts(2026, 12, 31, 20, 30))
    assert obs3['action'] == 'scroll_parent_list'

    # 4. At bottom of list (sig matches parent_list_last_sig) and target not found -> use_fallback
    tokens_none = [t for t in base_tokens if t['text'] != '18,016'] + [_tok('15,000', 222, 845)]
    p_bottom = Page(base_im, {'tokens': tokens_none})
    st4 = {'parent_list_scrolls': 3, 'parent_list_last_sig': _picker_grid_sig(p_bottom)}
    obs4 = evaluate_borrow_list_frame(p_bottom, plan, st4, now_ts=_ts(2026, 12, 31, 20, 30))
    assert obs4['action'] == 'use_fallback'


def test_friend_borrow_confirm_modal_scoped_authorization():
    import numpy as np
    from core.career_runtime.portrait import _friend_borrow_authorized
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import parent_borrow_confirm_point

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 25, y - 12, x + 25, y + 12], 'confidence': 0.99}

    plan_friend = {
        'parent_rotation': normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'primary': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'},
            },
            'fallback': {
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }
    plan_own = {
        'parent_rotation': normalize_parent_rotation({
            'mode': 'own_only',
            'fallback': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }

    assert _friend_borrow_authorized(plan_friend, {}) is True
    assert _friend_borrow_authorized(plan_friend, {'entered': True}) is False
    assert _friend_borrow_authorized(plan_friend, {'parent_rotation_state': {'active_role': 'fallback'}}) is False
    assert _friend_borrow_authorized(plan_own, {}) is False

    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im[820:880, 440:600] = (50, 210, 80)  # bright green confirm button at (520, 850)
    modal_ok = Page(im, {'tokens': [_tok('借用确认', 360, 380), _tok('取消', 200, 850), _tok('确定', 520, 850)]})
    assert parent_borrow_confirm_point(modal_ok, plan_friend, {}) == (520, 850)
    assert parent_borrow_confirm_point(modal_ok, plan_own, {}) is None

    modal_pay = Page(im, {'tokens': [_tok('借用确认', 360, 380), _tok('购买宝石', 360, 560), _tok('取消', 200, 850), _tok('确定', 520, 850)]})
    assert parent_borrow_confirm_point(modal_pay, plan_friend, {}) is None


def test_uaf_acupuncture_policy_and_followup():
    from core.uaf_cn.events import _uaf_acupuncture_choice

    p_dummy = SimpleNamespace(im=None, text='')
    # Default -> decline (5)
    assert _uaf_acupuncture_choice(p_dummy, {}, {}) == (5, '针灸 · 默认拒绝')
    # Fixed -> choice 2
    plan_fixed = {'acupuncture_policy': {'mode': 'fixed', 'fixed_choice': 2, 'rules': []}}
    assert _uaf_acupuncture_choice(p_dummy, plan_fixed, {}) == (2, '针灸 · 固定选项')
    # Legacy acupuncture_choice -> fixed 3
    assert _uaf_acupuncture_choice(p_dummy, {'acupuncture_choice': 3}, {}) == (3, '针灸 · 固定选项')

    # Verify NEEDLE_PROCEED vs NEEDLE_REFUSE option ordering helper behavior
    from core.auto_trainer.larc_scenario_events import NEEDLE_PROCEED, NEEDLE_REFUSE, acupuncture_followup_options
    assert acupuncture_followup_options(NEEDLE_PROCEED) == NEEDLE_PROCEED
    assert acupuncture_followup_options(NEEDLE_REFUSE) == NEEDLE_REFUSE


def test_borrow_wait_refresh_ignores_left_only_fallback_draft():
    own_a = {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'}
    friend_b = {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'}
    cfg = normalize_parent_rotation({
        'mode': 'borrow_wait_refresh',
        'primary': {'left': own_a, 'right': friend_b},
        'fallback': {'left': own_a},
    })
    assert cfg['mode'] == 'borrow_wait_refresh'
    assert 'fallback' not in cfg
    assert cfg['fallback_on_borrow_missing'] is False
    # borrow_then_own_resume still requires fallback.right
    with pytest.raises(ValueError, match='备用亲代方案必须同时指定左、右两匹自有种马'):
        normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'primary': {'left': own_a, 'right': friend_b},
            'fallback': {'left': own_a},
        })


def test_borrow_then_pause_ignores_stale_or_partial_fallback_draft():
    own_a = {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'}
    own_c = {'source': 'own', 'score': 19000, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'}
    friend_b = {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'}
    for fb in ({'left': own_a}, {'left': own_a, 'right': own_c}):
        cfg = normalize_parent_rotation({
            'mode': 'borrow_then_pause',
            'primary': {'left': own_a, 'right': friend_b},
            'fallback': fb,
        })
        assert cfg['mode'] == 'borrow_then_pause'
        assert 'fallback' not in cfg
        assert cfg['fallback_on_borrow_missing'] is False


def test_summary_zero_remaining_does_not_loop_when_already_on_fallback():
    from core.uaf_cn.opening import parent_rotation_opening_decision

    cfg = _rotation_cfg(mode='borrow_then_own_resume')
    plan = {'name': '特别周', 'parent_rotation': cfg}
    summary = SimpleNamespace(
        text='今日剩余借用次数 0/15 请选择',
        labels=[('更改', 180, 890), ('请选择', 560, 770)],
        has=lambda pat, *args, **kwargs: pat in ('选择继承优俊少女|契合度', '因子一览', '请选择'),
    )
    st = {'parent_rotation_state': {'active_role': 'fallback', 'exhausted_game_day': '2026-12-31'}}
    dec = parent_rotation_opening_decision(summary, plan, st, now_ts=_ts(2026, 12, 31, 22, 0))
    assert dec['action'] == 'open_slot2'
    assert dec['reason'] == 'empty_slot_not_exhausted'


def test_authorized_borrow_confirm_modal_waits_while_settling_and_spend_pauses():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import evaluate_borrow_list_frame

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 25, y - 12, x + 25, y + 12], 'confidence': 0.99}

    plan_friend = {
        'parent_rotation': normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'primary': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'friend', 'score': 18016, 'preferred_slot_index': 2, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'},
            },
            'fallback': {
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }
    plan_own = {
        'parent_rotation': normalize_parent_rotation({
            'mode': 'own_only',
            'fallback': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'own', 'score': 20235, 'preferred_slot_index': 0, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }
    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    settling_modal = Page(im, {'tokens': [
        _tok('借用确认', 360, 380),
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('取消', 200, 850),
        _tok('确定', 520, 850),
    ]})
    obs_wait = evaluate_borrow_list_frame(settling_modal, plan_friend, {})
    assert obs_wait['action'] == 'wait' and obs_wait['reason'] == 'borrow_confirm_modal_settling'

    # Unauthorized (own_only) must still pause
    obs_unauth = evaluate_borrow_list_frame(settling_modal, plan_own, {})
    assert obs_unauth['action'] == 'pause' and obs_unauth['reason'] == 'parent_spend_prompt_unverified'

    # Spend prompt must still pause even when friend borrow is authorized
    spend_modal = Page(im, {'tokens': [
        _tok('借用确认', 360, 380),
        _tok('购买宝石', 360, 560),
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
    ]})
    obs_spend = evaluate_borrow_list_frame(spend_modal, plan_friend, {})
    assert obs_spend['action'] == 'pause' and obs_spend['reason'] == 'parent_spend_prompt_unverified'


def test_already_equipped_borrow_owner_name_ignores_whitespace():
    import numpy as np
    from core.career_runtime.screen import Page
    from core.uaf_cn.opening import evaluate_borrow_list_frame

    def _tok(text, x, y):
        return {'text': text, 'bbox': [x - 20, y - 10, x + 20, y + 10], 'confidence': 0.99}

    im = np.full((1280, 720, 3), 245, dtype=np.uint8)
    im[640:674, 360 - 60:360 + 60] = (50, 210, 80)  # borrow tab active
    cx = 222
    im[755:825, cx - 55:cx - 45] = (40, 215, 70)
    im[755:825, cx + 45:cx + 55] = (40, 215, 70)
    page = Page(im, {'tokens': [
        _tok('优俊少女名人堂', 132, 657),
        _tok('借用', 360, 656),
        _tok('显示因子 关', 115, 991),
        _tok('返回', 115, 1078),
        _tok('确定', 356, 1078),
        _tok('22,804', cx, 845),
        _tok('阿帕茶 切切号', 575, 352),
        _tok('今日剩余借用次数', 578, 382),
        _tok('3/15', 577, 407),
    ]})
    plan = {
        'name': '特别周',
        'parent_rotation': normalize_parent_rotation({
            'mode': 'borrow_then_own_resume',
            'primary': {
                'left': {'source': 'own', 'score': 16645, 'preferred_slot_index': 3, 'capture_mode': 'picker_lightweight'},
                'right': {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight', 'owner_name': '阿帕茶切切号'},
            },
            'fallback': {
                'right': {'source': 'own', 'score': 16667, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'},
            },
        }),
    }
    st = {'parent_borrow_card_tapped': True}
    obs = evaluate_borrow_list_frame(page, plan, st, now_ts=_ts(2026, 12, 31, 12, 0))
    assert obs['action'] == 'confirm_parent_card'
    assert obs['reason'] == 'confirm_borrow_already_equipped'
    assert obs['point'] == (115, 1078)


def test_wait_refresh_exception_persists_and_resumes_after_0500(tmp_path, monkeypatch):
    from core.career_runtime.screen import WaitRefresh

    cfg = _rotation_cfg(mode='borrow_wait_refresh')
    plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'wait_batch')
    t_exhaust = _ts(2026, 12, 31, 1, 0, 0)
    t_after = _ts(2026, 12, 31, 5, 0, 1)
    monkeypatch.setattr('time.time', lambda: t_exhaust)

    called = []

    def _play(root, _plan, _fresh, n):
        called.append(n)
        if len(called) == 1:
            rot_st = make_rotation_state(cfg, now_ts=t_exhaust)
            dec = resolve_next_run(cfg, rot_st, now_ts=t_exhaust, observed_remaining=0)
            assert dec['action'] == 'wait_refresh'
            (root / 'state.json').write_text(json.dumps({
                'entered': False,
                'entry_pending': False,
                'done': False,
                'parent_rotation_state': rot_st,
            }), encoding='utf-8')
            raise WaitRefresh(dec['message'], rotation_state=rot_st)
        st = dict(done=True, final_page='home', endpoint='emu-1', owner_plan_key=series.key, key=f'k-{n}')
        (root / 'state.json').write_text(json.dumps(st), encoding='utf-8')
        return st

    series = PortraitSeries(log, 'emu-1', plan, _play, resume=False)
    out, code = drive_series(series)
    assert code == 0 and out['status'] == 'waiting_refresh'
    assert series.batch['completed'] == 0 and series.batch['started'] == 1
    assert series.parent_rotation['waiting_refresh_until'] == _ts(2026, 12, 31, 5, 0, 0)
    assert not (series.root / 'round-0002').exists()

    # Before 05:00: cannot resume
    assert series.check_refresh_resume(now_ts=_ts(2026, 12, 31, 4, 59, 59))[0] is False

    # After 05:00: resumes cleanly into round 1 without creating duplicate round-0002
    monkeypatch.setattr('time.time', lambda: t_after)
    resumed = PortraitSeries(log, 'emu-1', plan, _play, resume=True)
    resumed.prepare()
    assert resumed.parent_rotation['waiting_refresh_until'] is None
    assert resumed.batch['started'] == 1
    assert not (resumed.root / 'round-0002').exists()


def test_finish_propagates_round_rotation_state_to_series(tmp_path):
    today = beijing_game_day()
    cfg = _rotation_cfg(mode='borrow_then_own_resume')
    plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'prop_batch')

    def _play(root, _plan, _fresh, n):
        rot_st = make_rotation_state(cfg)
        rot_st.update(
            exhausted_game_day=today,
            active_role='fallback',
            last_observed_remaining=0,
            preferred_friend_index=4,
            notified_keys=[f'{today}:exhausted_fallback'],
            transitions=[{'game_day': today, 'role': 'fallback', 'reason': 'exhausted_fallback'}],
        )
        st = dict(
            done=True, final_page='home', endpoint='emu-1',
            owner_plan_key=series.key, key=f'k-{n}',
            parent_rotation_state=rot_st,
            parent_borrow_outcome={'used_borrow': True, 'observed_remaining_after': 0},
        )
        (root / 'state.json').write_text(json.dumps(st), encoding='utf-8')
        return st

    series = PortraitSeries(log, 'emu-1', plan, _play, resume=False)
    report1, code1 = series.run(series._folder(1))
    assert code1 == 0
    series.finish(report1)
    assert series.parent_rotation['exhausted_game_day'] == today
    assert series.parent_rotation['active_role'] == 'fallback'
    assert series.parent_rotation['last_observed_remaining'] == 0
    assert series.parent_rotation['preferred_friend_index'] == 4
    assert f'{today}:exhausted_fallback' in series.parent_rotation['notified_keys']
    assert len(series.parent_rotation['transitions']) == 1


def test_parent_reuse_fast_path_and_support_filter_cache_persistence(tmp_path):
    from core.uaf_cn.opening import parent_rotation_opening_decision

    cfg = _rotation_cfg(mode='borrow_then_own_resume')
    plan = {'name': '特别周', 'parent_rotation': cfg}
    summary = SimpleNamespace(
        text='选择继承优俊少女 更改 更改 因子一览',
        labels=[('更改', 180, 890), ('更改', 540, 890)],
        has=lambda pat, *args, **kwargs: pat in ('选择继承优俊少女|契合度', '因子一览'),
    )

    # Verified primary role with remaining > 1 -> fast-path continue without re-opening Slot 2
    st_fast = {'parent_rotation_state': {'active_role': 'primary', 'last_verified_role': 'primary', 'last_observed_remaining': 5}}
    dec_fast = parent_rotation_opening_decision(summary, plan, st_fast, now_ts=_ts(2026, 12, 31, 12, 0))
    assert dec_fast['action'] == 'continue' and dec_fast['reason'] == 'verified_role_reused_keep'

    # Remaining == 1 -> do NOT fast-path, verify Slot 2
    st_last = {'parent_rotation_state': {'active_role': 'primary', 'last_verified_role': 'primary', 'last_observed_remaining': 1}}
    dec_last = parent_rotation_opening_decision(summary, plan, st_last, now_ts=_ts(2026, 12, 31, 12, 0))
    assert dec_last['action'] == 'needs_verify_current'

    # Role switched -> do NOT fast-path
    st_switch = {'parent_rotation_state': {'active_role': 'fallback', 'last_verified_role': 'primary', 'last_observed_remaining': 5}}
    dec_switch = parent_rotation_opening_decision(summary, plan, st_switch, now_ts=_ts(2026, 12, 31, 12, 0))
    assert dec_switch['action'] == 'needs_verify_current'

    # Verified fallback role reuses directly even when remaining is 0
    st_fb = {'parent_rotation_state': {'active_role': 'fallback', 'last_verified_role': 'fallback', 'last_observed_remaining': 0}}
    dec_fb = parent_rotation_opening_decision(summary, plan, st_fb, now_ts=_ts(2026, 12, 31, 22, 0))
    assert dec_fb['action'] == 'continue' and dec_fb['reason'] == 'verified_role_reused_keep'

    # PortraitSeries persists verified support_filter_cache and last_verified_role
    series_plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 2}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'reuse_batch')

    def _play(root, _plan, _fresh, n):
        rot_st = make_rotation_state(cfg, now_ts=_ts(2026, 12, 31, 12, 0))
        rot_st['last_verified_role'] = 'primary'
        st = dict(
            done=True, final_page='home', endpoint='emu-1',
            owner_plan_key=series.key, key=f'k-{n}',
            parent_rotation_state=rot_st,
            support_filter_cache={'verified': True, 'signature': '{"borrow_card_id":30188}'},
        )
        (root / 'state.json').write_text(json.dumps(st), encoding='utf-8')
        return st

    series = PortraitSeries(log, 'emu-1', series_plan, _play, resume=False)
    rep1, code1 = series.run(series._folder(1))
    assert code1 == 0
    series.finish(rep1)
    assert series.parent_rotation['last_verified_role'] == 'primary'
    assert series.support_filter_cache == {'verified': True, 'signature': '{"borrow_card_id":30188}'}

    reloaded = PortraitSeries(log, 'emu-1', series_plan, _play, resume=True)
    assert reloaded.support_filter_cache == {'verified': True, 'signature': '{"borrow_card_id":30188}'}
    assert reloaded.parent_rotation['last_verified_role'] == 'primary'


def test_waiting_refresh_clears_after_0500_and_resets_probe_flags(tmp_path):
    """After Beijing 05:00 refresh, career_session resets stale picker probe flags."""
    from core.career_runtime.series import PortraitSeries

    cfg = normalize_parent_rotation({
        'mode': 'borrow_wait_refresh',
        'primary': {
            'right': {'source': 'friend', 'score': 22804, 'preferred_slot_index': 1, 'capture_mode': 'picker_lightweight'},
        },
    })
    plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'wait_refresh')
    wait_until = _ts(2027, 1, 1, 5, 0)
    series = PortraitSeries(log, 'emu-1', plan, lambda *a: {}, resume=False)
    series.parent_rotation = {
        'mode': 'borrow_wait_refresh',
        'active_role': 'waiting_refresh',
        'exhausted_game_day': '2026-12-31',
        'last_observed_remaining': 0,
        'waiting_refresh_until': wait_until,
        'waiting_refresh_game_day': '2026-12-31',
    }
    series._save()

    # Before 05:00 -> still waiting
    ok_before, reason_before = series.check_refresh_resume(now_ts=_ts(2027, 1, 1, 4, 59), paused=False, connected=True)
    assert ok_before is False and reason_before == 'before_refresh_time'

    # At 05:00 -> resumes and clears waiting_refresh_until
    ok_after, _ = series.check_refresh_resume(now_ts=_ts(2027, 1, 1, 5, 0), paused=False, connected=True)
    assert ok_after is True
    assert not series.parent_rotation.get('waiting_refresh_until')

    # Verify career_session.py clears stale probe flags when waiting_refresh_until transitions to cleared
    cs_text = (PACER / 'scripts' / 'career_session.py').read_text(encoding='utf-8')
    assert 'parent_borrow_probed=False' in cs_text
    assert 'parent_picking_slot=None' in cs_text
    assert "if cur_rot.get('waiting_refresh_until') and not owner.parent_rotation.get('waiting_refresh_until'):" in cs_text


def test_waiting_refresh_disconnect_preserves_marker(tmp_path):
    """If 05:00 wake fails to connect before any game input, waiting_refresh_until must stay saved."""
    from unittest.mock import patch
    from core.career_runtime.screen import ConnectionUnavailable, Hold, WaitRefresh

    t0 = _ts(2026, 12, 31, 23, 15, 0)
    t1 = _ts(2027, 1, 1, 5, 0, 0)
    cfg = _rotation_cfg(mode='borrow_wait_refresh')
    plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'dc_wait')
    r = make_rotation_state(cfg, now_ts=t0)

    def _first(root, *_a):
        d = resolve_next_run(cfg, r, now_ts=t0, observed_remaining=0)
        (root / 'state.json').write_text(json.dumps(dict(
            entered=False, entry_pending=False, done=False,
            parent_borrow_probed=True, parent_rotation_match='matched',
            parent_rotation_state=r,
        )), encoding='utf-8')
        raise WaitRefresh(d['message'], rotation_state=r)

    with patch('time.time', return_value=t0):
        owner = PortraitSeries(log, 'emu-1', plan, _first, resume=False)
        res, code = drive_series(owner)
        assert code == 0 and res['status'] == 'waiting_refresh'
        assert owner.parent_rotation['waiting_refresh_until'] == t1

    # Case A: ready_check reports disconnected -> prepare() keeps marker without calling play()
    called = []
    def _should_not_run(*_a):
        called.append(True)
        raise Hold('should not be called')

    with patch('time.time', return_value=t1):
        reopened = PortraitSeries(log, 'emu-1', plan, _should_not_run, resume=True,
                                  ready_check=lambda: False, action_counter=lambda: 0)
        res2, code2 = drive_series(reopened)
        assert code2 == 0 and res2['status'] == 'waiting_refresh' and not called
        assert log.load('series.json')['parent_rotation']['waiting_refresh_until'] == t1

    # Case B: ready_check passes, then play() fails before any game input -> drive_series restores marker
    def _disconnect(_root, *_a):
        called.append('dc')
        raise ConnectionUnavailable('offline fixture: disconnected before opening input')

    with patch('time.time', return_value=t1):
        reopened2 = PortraitSeries(log, 'emu-1', plan, _disconnect, resume=True,
                                   ready_check=lambda: True, action_counter=lambda: 0)
        with pytest.raises(Hold):
            drive_series(reopened2)
        saved = log.load('series.json')
        assert called == ['dc']
        assert saved['parent_rotation']['waiting_refresh_until'] == t1


def test_waiting_refresh_pause_flag_blocks_wake(tmp_path):
    """When pause.flag exists at 05:00, drive_series stays in waiting_refresh and never deletes pause.flag."""
    from unittest.mock import patch

    t1 = _ts(2027, 1, 1, 5, 0, 0)
    cfg = _rotation_cfg(mode='borrow_wait_refresh')
    plan = dict(schema='maauma.uaf.plan.v1', career_batch={'max_careers': 3}, parent_rotation=cfg)
    log = _MemLog(tmp_path / 'pause_wait')
    owner = PortraitSeries(log, 'emu-1', plan, lambda *a: (_ for _ in ()).throw(AssertionError('must not run')), resume=False)
    owner.parent_rotation = {
        'mode': 'borrow_wait_refresh',
        'active_role': 'waiting_refresh',
        'exhausted_game_day': '2026-12-31',
        'last_observed_remaining': 0,
        'waiting_refresh_until': t1,
        'waiting_refresh_game_day': '2026-12-31',
    }
    owner._save()
    pause_flag = owner.root / 'pause.flag'
    pause_flag.write_text('user', encoding='utf-8')

    with patch('time.time', return_value=t1):
        res, code = drive_series(owner)
        assert code == 0 and res['status'] == 'waiting_refresh'
        assert pause_flag.is_file()
        assert log.load('series.json')['parent_rotation']['waiting_refresh_until'] == t1


def test_waiting_refresh_cross_day_clears_stale_parent_match():
    """Cross-day reset clears stale parent_rotation_match/observed_parents so summary page re-verifies."""
    import ast
    from unittest.mock import patch
    from core.uaf_cn.opening import parent_rotation_opening_decision

    cs_path = PACER / 'scripts' / 'career_session.py'
    tree = ast.parse(cs_path.read_text(encoding='utf-8'))
    target_if = None
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and 'waiting_refresh_until' in ast.unparse(node.test) and 'extra_reset' in ast.unparse(node):
            target_if = node
            break
    assert target_if is not None, 'cross-day reset branch not found in career_session.py'

    t1 = _ts(2027, 1, 1, 5, 0, 0)
    st = {
        'parent_borrow_probed': True,
        'parent_picking_slot': 'right',
        'parent_borrow_tried_points': [[124, 200]],
        'parent_rotation_match': 'matched',
        'observed_parents': {'left': {'score': 16645}, 'right': {'score': 22804}},
        'active_parent_selection': {'right': {'score': 22804}},
        'parent_borrow_outcome': {'used_borrow': True, 'observed_remaining_after': 0},
        'parent_rotation_state': {'waiting_refresh_until': t1, 'active_role': 'waiting_refresh'},
    }
    owner = SimpleNamespace(parent_rotation={'waiting_refresh_until': None, 'active_role': 'primary'})
    runner = SimpleNamespace(state=st, save=lambda **kw: st.update(kw))
    exec(
        compile(ast.Module(body=[target_if], type_ignores=[]), 'reset-branch', 'exec'),
        dict(owner=owner, runner=runner, fresh=False, deepcopy=deepcopy, cur_rot=dict(st['parent_rotation_state'])),
    )
    for k in ('parent_borrow_probed', 'parent_picking_slot', 'parent_rotation_match',
              'observed_parents', 'active_parent_selection', 'parent_borrow_outcome'):
        assert not st.get(k), f'expected {k} cleared, got {st.get(k)!r}'

    cfg = _rotation_cfg(mode='borrow_wait_refresh')
    plan = dict(schema='maauma.uaf.plan.v1', parent_rotation=cfg)

    class _Summary:
        labels = [('更改', 139, 890), ('更改', 529, 890)]
        text = ''
        def has(self, *_a):
            return False

    with patch('core.uaf_cn.opening.inheritance_summary_visible', return_value=True):
        dec = parent_rotation_opening_decision(_Summary(), plan, st, now_ts=t1)
        assert dec['reason'] != 'already_matched_keep'


def test_career_session_auto_wake_flag_checks():
    """Verify career_session.py validates --auto-refresh-wake binding and never removes pause.flag."""
    cs_text = (PACER / 'scripts' / 'career_session.py').read_text(encoding='utf-8')
    assert "'--auto-refresh-wake'" in cs_text
    assert "'--expected-refresh-until'" in cs_text
    assert "'--expected-plan-key'" in cs_text
    assert "auto-wake-skipped" in cs_text
    assert "pause.flag" in cs_text
    assert ".unlink(" not in cs_text and "os.remove(" not in cs_text


@pytest.mark.parametrize("error", ["halt","manual","unknown","sent","paused","disconnected"])
def test_wake_retries_only_a_connection_probe_before_input(tmp_path,monkeypatch,error):
    from core.career_runtime.screen import ConnectionUnavailable, Halt, Hold
    now = _ts(2027,1,1,5,0)
    cfg = _rotation_cfg("borrow_wait_refresh")
    plan = dict(career_batch={"max_careers":2},parent_rotation=cfg)
    log = _MemLog(tmp_path/"test")
    checks,inputs=[],[]
    def play(*_):
        if error=="sent": inputs.append("tap")
        if error=="paused": (log.root/"pause.flag").write_text("manual")
        raise {"halt":Halt,"manual":Hold,"unknown":ValueError}.get(error,ConnectionUnavailable)("fixture")
    owner=PortraitSeries(log,"offline",plan,play,resume=False,
                         ready_check=lambda: checks.append(1) or True, action_counter=lambda:len(inputs))
    owner.resolve_parent_rotation(now_ts=now-120,observed_remaining=0)
    monkeypatch.setattr("time.time",lambda:now-1)
    assert drive_series(owner)[0]["status"]=="waiting_refresh" and not checks
    monkeypatch.setattr("time.time",lambda:now)
    with pytest.raises((Hold,ValueError),match="fixture"):
        drive_series(owner)
    saved=log.load("series.json")
    assert (saved["parent_rotation"]["waiting_refresh_until"]==now)==(error=="disconnected")
    assert checks==[1] and saved["career_batch"]["started"]==1


def test_automatic_wake_requires_plan_key_before_loading_any_run(monkeypatch):
    from scripts import career_session
    monkeypatch.setattr(career_session, "target", lambda *_:pytest.fail("accepted unbound wake"))
    assert career_session.main(["--scenario","uaf","--run","unused","--resume",
         "--serial","offline","--auto-refresh-wake","--expected-refresh-until","1798750800"])==2


def _borrow_summary():
    import numpy as np
    from core.career_runtime.screen import Page
    img=np.zeros((1280,720,3),dtype=np.uint8)
    img[660:870,:,0]=134
    img[660:870,:,2]=240
    labels=[("选择继承优俊少女",105,177),("因子一览",607,1077),("出借",452,835),
            ("更改",190,891),("更改",530,891),("继续",360,1080)]
    return Page(img,{"tokens":[dict(text=t,confidence=.99,bbox=[x-10,y-10,x+10,y+10]) for t,x,y in labels]})


def test_last_verified_rental_waits_at_home_and_reuses_without_picker(tmp_path,monkeypatch):
    from core.uaf_cn import pilot, opening
    now=_ts(2027,1,1,5,0)
    monkeypatch.setattr("time.time",lambda:now-3600)
    monkeypatch.setattr(PortraitSeries,"_notify_completion",lambda *_:None)
    monkeypatch.setattr(pilot,"setup_action",lambda *_:None)
    summary=_borrow_summary()
    plan=dict(career_batch={"max_careers":3},parent_rotation=_rotation_cfg("borrow_wait_refresh"))
    log=_MemLog(tmp_path/"batch")
    opened=[]; taps=[]
    def play(root,frozen,fresh,n):
        opened.append(n)
        root.mkdir(exist_ok=True)
        owner.resolve_parent_rotation(observed_remaining=2 if n==1 else None)
        st=dict(parent_rotation_state=deepcopy(owner.parent_rotation))
        if n==1:
            st["parent_rotation_match"]="matched"
            st["parent_rotation_state"]["last_verified_role"]="primary"
        actor=SimpleNamespace(plan=frozen,state=st,save=st.update,assets=None,
                              tap=lambda tag,*a,**kw:taps.append(tag),log=SimpleNamespace(wait=lambda *_:None))
        assert pilot.Pilot.entry(actor,summary,True) is True
        assert taps[-1]=="parents"
        assert st["parent_borrow_outcome"]["observed_remaining_before"]=={1:2,2:1,3:None}[n]
        st.update(done=True,entered=True,final_page="home",endpoint="offline",owner_plan_key=owner.key,key=f"r-{n}")
        (root/"state.json").write_text(json.dumps(st),encoding="utf-8")
        return st
    owner=PortraitSeries(log,"offline",plan,play,resume=False)
    assert drive_series(owner)[0]["status"]=="waiting_refresh"
    assert opened==[1,2] and not (log.root/"round-0003").exists()
    assert log.load("series.json")["parent_rotation"]["waiting_refresh_until"]==now
    owner=PortraitSeries(log,"offline",plan,play,resume=True)
    monkeypatch.setattr("time.time",lambda:now-1)
    assert drive_series(owner)[0]["status"]=="waiting_refresh" and taps==["parents"]*2
    monkeypatch.setattr("time.time",lambda:now)
    owner.prepare()
    state=dict(parent_rotation_state=deepcopy(owner.parent_rotation))
    for index in range(6):
        changed=deepcopy(state)
        changed["parent_rotation_state"]["completed_borrow"]["summary_sig"][index]="00"*192
        assert opening.parent_rotation_opening_decision(summary,plan,changed)["action"]=="needs_verify_current"
    missing=_borrow_summary()
    missing.labels=[row for row in missing.labels if row[0]!="出借"]
    assert opening.parent_rotation_opening_decision(missing,plan,deepcopy(state))["action"]=="needs_verify_current"
    assert drive_series(owner)[0]["status"]=="completed"
    assert opened==[1,2,3] and taps==["parents"]*3


def test_rental_started_before_refresh_does_not_exhaust_new_day(tmp_path,monkeypatch):
    now=_ts(2027,1,1,5,0)
    monkeypatch.setattr("time.time",lambda:now+60)
    monkeypatch.setattr(PortraitSeries,"_notify_completion",lambda *_:None)
    log=_MemLog(tmp_path/"overnight")
    plan=dict(career_batch={"max_careers":2},parent_rotation=_rotation_cfg("borrow_wait_refresh"))
    def play(root,*_):
        st=dict(done=True,entered=True,final_page="home",endpoint="offline",owner_plan_key=owner.key,key="one",
                parent_borrow_outcome=dict(used_borrow=True,borrow_day=beijing_game_day(now-60),observed_remaining_before=1))
        log.save("state.json",st)
        return st
    owner=PortraitSeries(log,"offline",plan,play,resume=False)
    owner.finish(owner.run(owner.root)[0])
    assert owner.parent_rotation["waiting_refresh_until"] is None
    assert owner.parent_rotation["exhausted_game_day"] is None


@pytest.mark.parametrize("text,allowed",[
    ("确认支付2,000金币进行借用",True),("支付金币×2000",True),("消耗金币",True),
    ("确认支付10萝卜",False),("支付金币×2000并购买宝石",False),("确认支付",False),("支付2000金币并支付其他费用",False)])
def test_coin_rental_prompt_and_page_guard_agree(text,allowed):
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt
    from core.uaf_cn.opening import parent_borrow_confirm_point
    import numpy as np
    im=np.full((1280,720,3),245,np.uint8)
    im[820:880,440:600]=(50,210,80)
    data={"tokens":[dict(text=t,confidence=.99,bbox=[x-8,y-7,x+8,y+7]) for t,x,y in
                     [("借用确认",350,380),(text,360,540),("确定",520,850),("取消",200,850)]]}
    plan=dict(parent_rotation=_rotation_cfg("borrow_wait_refresh"))
    actor=SimpleNamespace(log=SimpleNamespace(check=lambda:None),plan=plan,state={},eyes=SimpleNamespace(scan=lambda *_:data))
    if allowed:
        page=PortraitCareer._read_page(actor,im)
        assert parent_borrow_confirm_point(page,plan,{})==(520,850)
        assert parent_borrow_confirm_point(page,plan,{"active_parent_selection":{"right":{}}}) is None
    else:
        with pytest.raises(Halt): PortraitCareer._read_page(actor,im)
