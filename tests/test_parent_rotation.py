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
