"""Offline capture/selection checks. No emulator or real transaction."""
from unittest.mock import Mock

import numpy as np
import pytest
from pathlib import Path
from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True, params=["backend", "pacer/backend/bridges/skills/backend"])
def selected_backend(request):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
        with backend_imports(Path(__file__).resolve().parents[1] / request.param):
            yield


@pytest.mark.parametrize("pages, expected", [
    (["skill_confirmation"], "issued"),
    (["skills", "loading", "skill_confirmation"], "issued"),
    (["skills", "skills", "skills"], "confirmation_modal_unrecognized"),
    (["home"], "confirmation_modal_unrecognized"),
])
def test_delayed_dialog_reads_only(monkeypatch, tmp_path, pages, expected):
    from core.autonomous_training import harvest_skills as skills

    capture = Mock(side_effect=[
        dict(page=page, screenshot_path=page, captured_at_unix_ms=1234)
        for page in pages
    ])
    issue = Mock(return_value=dict(stop_reason="issued"))
    sleep = Mock()
    monkeypatch.setattr(skills.time, "sleep", sleep)
    monkeypatch.setattr(skills, "_read_mapping", lambda path: {})
    monkeypatch.setattr(skills, "_expected_rows", lambda *args: ([], None))
    monkeypatch.setattr(skills, "read_image", lambda path, *args: path)
    monkeypatch.setattr(skills, "inspect_verified_selection_confirmation",
                        lambda frame: dict(accepted=frame == "skill_confirmation"))
    monkeypatch.setattr(skills, "issue_final_confirmation_artifacts", issue)

    result = skills._issue_final_confirmation(
        Mock(capture=capture), tmp_path,
        dict(selection_ledger_path="ledger", selection_ledger_frame_path="frame"))
    assert result["stop_reason"] == expected
    assert capture.call_count == len(pages) == result["confirmation_capture_count"]
    assert sleep.call_count == len(pages) - 1
    assert issue.call_count == int(expected == "issued")


def test_net_price_and_badge_during_preselection():
    from core import skill_purchase_live_adapter as adapter

    name = "热度飙升！"
    review = dict(
        item_id="cn:" + name, observed_name=name, required_description_token="速度提升",
        observed_final_cost=252, rarity_or_icon_type="gold", discount_percent=30,
        current_run_scope_only=True, source_report_sha256="a" * 64)
    row = dict(
        name=name, cost=252, rarity="gold", discount_percent=None,
        acquired=False, plus_available=True, description="比赛中盘速度提升",
        field_confidence={"cost": .99}, unknown_reason=[],
        ocr_raw={"name_candidates": [{"text": name, "confidence": .96}]})

    def match(**update):
        return adapter._semantic_review_match_confidence(
            {**row, **update}, review, allow_partial=False)

    assert match() == .96
    assert match(cost=360) is None
    assert match(discount_percent=20) is None
    assert match(ocr_raw={"name_candidates": []}) is None


def test_overlaid_badge_and_unrelated_names(monkeypatch):
    from core import skill_acquisition_parser as parser

    assert parser._normalize_ocr_text("达成进化条件 热度飙升！") == "热度飙升"
    assert parser._normalize_ocr_text("紫电一闪 可进化") == "紫电一闪"
    assert parser._normalize_ocr_text("直线加速") == "直线加速"

    def read(crop, **options):
        return ("达成进化条件 热度飙升！" if crop.shape[1] == 192 else "热度飙升", .99)

    monkeypatch.setattr(parser, "_rapidocr_ocr_data", read)
    monkeypatch.setattr(parser, "_rapidocr_join_text", lambda data: data)
    result = parser._read_name_rapidocr(np.zeros((48, 192, 3), dtype=np.uint8))
    assert result["text"] == "热度飙升"
    assert any(item["variant"].startswith("rapidocr_badge_cleared") for item in result["candidates"])


def test_missing_hint_does_not_replace_net_price():
    from core import skill_name_resolver as resolver

    row = dict(name="紫电一闪", cost=212, rarity="gold", description="直线上速度提升")
    skill = dict(name="紫电一闪", skill_id="cn:紫电一闪", base_cost=360,
                 description=row["description"], rarity="gold", icon_color="yellow")
    result = resolver._score_candidate(row, skill, None)
    assert not result["hard_conflicts"]
    assert "cost" not in result["evidence"]
    assert result["score"] == 1.0


@pytest.mark.parametrize("first_cost, badge, expected", [
    (252, None, "confirmation_opened"),
    (360, None, "planned_row_price_mismatch:s"),
    (252, 10, "planned_row_discount_mismatch:s"),
])
def test_selected_rows_and_green_button_settle_without_double_tap(
        monkeypatch, first_cost, badge, expected):
    from core import skill_batch_purchase_executor as batch

    common = dict(fresh=True, page_kind="skill_acquisition", screen_kind="skill_acquisition",
                  currency_scope="skill_points_only", dangerous_resource_flags=[])
    candidate = dict(item_id="s", observed_final_cost=first_cost,
                     observed_discount_percent=badge, selected=False, plus_available=True,
                     plus_control=dict(x=655, y=521), row_index=0)
    start = dict(common, current_skill_points=500, rows=[candidate])
    done = dict(common, current_skill_points=248, selected_item_ids=["s"],
                remaining_skill_points=248, remaining_points_semantics="post_selection",
                selected_total=252, rows=[dict(item_id="s", selected=True)])
    frames = ([start, dict(done, selected_item_ids=[]), done,
               dict(done, green_confirm_control=dict(x=360, y=1090))]
              if expected == "confirmation_opened" else [start, start])
    adapter = Mock(spec=["rewind_to_top", "capture_page", "persist_checkpoint",
                         "tap_plus", "open_confirmation"])
    adapter.rewind_to_top.return_value = True
    adapter.capture_page.side_effect = [
        dict(frame, frame_sha256=str(i) * 64) for i, frame in enumerate(frames, start=1)]
    item = dict(action_id="s", display_cost=252, observed_discount_percent=30)
    plan = dict(initial_skill_points=500, selected_action_ids=["s"], plan_sha256="a" * 64,
                page_groups=[dict(page_index=0, items=[item])])
    executor = batch.SkillBatchPurchaseExecutor(
        adapter=adapter, plan=plan, inventory=dict(packet_sha256="b" * 64))
    monkeypatch.setattr(batch, "skill_selection_groups", lambda p: p["page_groups"])
    monkeypatch.setattr(executor, "_validate_gate", lambda: None)
    monkeypatch.setattr(batch.time, "sleep", lambda _: None)
    result = executor.run_selection()
    assert result.stop_reason == expected
    count = int(expected == "confirmation_opened")
    assert adapter.tap_plus.call_count == adapter.open_confirmation.call_count == count


def test_exam_badge_survives_scroll_with_same_name_price_and_description(monkeypatch):
    from core import skill_acquisition_parser as parser
    from core import skill_purchase_live_adapter as adapter

    assert parser._normalize_ocr_text("考试加成") == ""
    assert parser._normalize_ocr_text("考试 加成 保持步伐") == "保持步伐"
    assert parser._normalize_ocr_text("达成进化条件 全神贯注 考试加成") == "全神贯注"
    assert parser._normalize_ocr_text("考试加成全神贯注可进化") == "全神贯注"
    assert parser._normalize_ocr_text("保考试加成持") == "保考试加成持"
    assert parser._normalize_ocr_text("考试加速") == "考试加速"

    # The same row shifts up in the list between planning and selection.
    # The first crop contains the pink exam bonus label, the second does not.
    monkeypatch.setattr(parser, "_rapidocr_ocr_data", lambda crop, **kw: (
        "全神贯注 考试加成" if crop.shape[0] == 50 else
        "全神贯注" if crop.shape[1] == 370 else "神贯注", .99))
    monkeypatch.setattr(parser, "_rapidocr_join_text", lambda data: data)
    monkeypatch.setattr(parser, "active_harvest_ocr", lambda: {})
    first = parser._read_name_rapidocr(np.zeros((50, 370, 3), dtype=np.uint8))
    assert first["text"] == "全神贯注"
    assert all(item["text"] == first["text"] for item in first["candidates"])
    assert any("badge_cleared" in item["variant"] for item in first["candidates"])
    review = dict(
        item_id="cn:全神贯注", observed_name=first["text"], required_description_token="在最后冲刺阶段的关键时刻速度提升",
        observed_final_cost=323, rarity_or_icon_type="gold", discount_percent=10, hint_level=1,
        current_run_scope_only=True, source_report_sha256="a"*64)
    live = dict(
        name="全神贯注", cost=323, rarity="gold", discount_percent=10, hint_level=1,
        acquired=False, plus_available=True, description="在最后冲刺阶段的关键时刻速度提升",
        field_confidence={"cost": .95}, unknown_reason=[],
        ocr_raw={"name_candidates": [{"text": "全神贯注", "confidence": .99}]})

    def match(**override):
        return adapter._semantic_review_match_confidence(
            {**live, **override}, review, allow_partial=False)

    assert match() == .99
    assert match(cost=324) is None
    assert match(name="最后冲刺") is None
    assert match(discount_percent=20) is None
    assert match(unknown_reason=["row_partially_visible"]) is None
    assert match(description="其他说明") is None
    assert match(acquired=True) is None
