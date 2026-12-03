"""Coordinate the scenario-specific perception passes for one training screenshot."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from core.training_parser import TrainingData


def bind_larc_capture(self, source: dict[str, Any]) -> None:
    """Called with the capture manifest's run, turn and raw-frame binding."""
    self._larc_capture_source = None
    run_id = source.get("run_session_id")
    if not isinstance(run_id, str) or not run_id:
        return  # Legacy/unbound parses still report anonymous observations.
    self.get_larc_roster(run_id)
    self._larc_capture_source = dict(source)


def get_larc_roster(hooks, self, run_session_id: str):
    from core.larc_member_roster import LarcMemberRoster

    if self._larc_roster is None or self._larc_roster.run_session_id != run_session_id:
        if self._larc_roster_path is not None and self._larc_roster_path.exists():
            payload = hooks.json.loads(self._larc_roster_path.read_text(encoding="utf-8"))
            self._larc_roster = LarcMemberRoster.from_dict(payload, run_session_id=run_session_id)
        else:
            self._larc_roster = LarcMemberRoster(run_session_id)
    return self._larc_roster


def refresh_larc_roster(self, run_session_id: str) -> bool:
    """Observe an explicit same-run portrait relocation by image cleanup."""
    if (self._larc_roster is None or self._larc_roster.run_session_id != run_session_id
            or self._larc_roster_path is None or not self._larc_roster_path.is_file()):
        return False
    self._larc_roster = None
    self.get_larc_roster(run_session_id)
    return True


def record_larc_ss_execution(self, receipt: dict[str, Any]) -> bool:
    roster = self.get_larc_roster(receipt["run_session_id"])
    changed = roster.record_ss_execution(receipt)
    if changed and self._larc_roster_path is not None:
        roster.save(self._larc_roster_path)
    return changed


def parse_for_scenario(hooks, self, image_path: str | Path, *, scenario: str | None) -> TrainingData:
    path = hooks.Path(image_path)
    img = hooks.read_image_compat(path)
    if img is None:
        raise ValueError(f"无法读取图片: {path}")

    result = hooks.TrainingData()
    filename_type = hooks.infer_training_type_from_filename(image_path)
    if filename_type:
        result.training_type = filename_type

    canonical_720 = (
        hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
        if img.shape[:2] == (2560, 1440)
        else None
    )

    # --- OpenCV 部分（本地，快速，可靠） ---
    support_slots_ok = scenario == "larc" or self._recognize_support_slots(path, img, result)
    if not support_slots_ok:
        self._detect_support_count(img, result)
        # 友情检测由 mimo 兜底，OpenCV 无法可靠区分
        result.friendship = None
    if scenario == "grand_masters":
        self._detect_fragment_color(img, result)
    self._detect_failure_rate(img, result, scenario=scenario, _canonical_720=canonical_720)
    self._detect_vitality(img, result)
    if not support_slots_ok:
        self._detect_hint_count_conservative(img, result)
    if scenario == "larc":
        from core.larc_support_reader import LarcSupportReader

        if self._larc_support_reader is None:
            self._larc_support_reader = LarcSupportReader()
        participants = self._larc_support_reader.read(img)
        source = self._larc_capture_source
        if source is not None and hooks.os.path.normcase(hooks.os.path.abspath(source["absolute_path"])) == hooks.os.path.normcase(hooks.os.path.abspath(path)):
            participants = self._larc_roster.observe_training(img, participants, source=source)
            if self._larc_roster_path is not None and participants["status"] == "accepted":
                self._larc_roster.save(self._larc_roster_path)
        result.scenario_mechanics["larc"] = {"training_participants": participants}
        result.support_slots_source = "larc_fixed_training_lane"
        if participants["status"] == "accepted":
            result.support_count = result.visible_portrait_count = participants["visible_portrait_count"]
            result.hint_count = participants["summary"]["training_hint_count"]
            # Below-orange bond bars cannot trigger support friendship.
            # Orange/MAX alone does not prove an active rainbow training.
            if all(p["bond"]["status"] in {"accepted", "not_visible"}
                   and p["bond"]["color"] in {None, "empty", "cyan", "green"}
                   for p in participants["participants"]):
                result.friendship = False
            result.support_slots = [dict(
                person, hint_badge=person["training_hint"]["present"],
                bond_bar=person["bond"],
            ) for person in participants["participants"]]
            known = [p for p in participants["participants"] if p["identity"].get("status") == "known"]
            result.unresolved_portrait_count = result.support_count - len(known)
            # Unknown identities are not evidence of zero support cards.
            if result.unresolved_portrait_count == 0:
                result.effective_support_count = sum(bool(p["identity"].get("matched_card_id")) for p in known)
                result.non_support_npc_count = len(known) - result.effective_support_count
        if result.hint_count is None:
            result.unknown_fields.append("hint_detection_unreliable")

    # --- 增益数值提取 ---
    mode = self._recognition_mode

    gain_img = canonical_720 if canonical_720 is not None else img
    if mode == "template":
        # 本地模板 OCR（默认，不依赖 MIMO）
        self._extract_via_local_template(str(path), result, image=img)
    elif mode == "local":
        # 本地 OCR（本地模板安全回退）
        self._extract_via_local_ocr(str(path), result, image=img)
    elif mode == "lightweight":
        # Lightweight mode always uses self-owned V4 template kernel without
        # falling back to PP-OCRv5 or legacy 1440p template re-reads.
        self._extract_via_dynamic_ocr(gain_img, result, lightweight=True, scenario=scenario)
    elif mode == "dynamic":
        dynamic_ok = self._extract_via_dynamic_ocr(gain_img, result)
        if not dynamic_ok:
            self._extract_via_local_template(str(path), result, image=img)
    elif mode == "mimo":
        # 显式 MIMO
        if self._use_mimo:
            self._extract_via_mimo(str(path), result)
    elif mode == "auto":
        # 先模板，不足则 MIMO fallback
        template_ok = self._extract_via_local_template(str(path), result, image=img)
        if not template_ok and self._use_mimo:
            hooks.logger.info("模板识别不足，回退 MIMO")
            self._extract_via_mimo(str(path), result)

    # --- 训练类型推断（如果还没推断出来） ---
    if result.training_type == "unknown" and filename_type:
        result.training_type = filename_type

    result.confidence = self._calc_confidence(result)
    # 合并 _validate_gains 写入的 suspicious 标记与 _collect_unknowns 的结果
    collected = self._collect_unknowns(result)
    if scenario != "grand_masters":
        collected = [field for field in collected if field != "fragment_color"]
    merged = list(dict.fromkeys(result.unknown_fields + collected))  # 去重保序
    result.unknown_fields = merged
    self._populate_field_reliability(result)
    if scenario != "grand_masters":
        result.field_reliability.pop("fragment", None)

    return result
