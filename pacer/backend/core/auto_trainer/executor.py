from __future__ import annotations

import hashlib
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from core.auto_trainer.state import TRAINING_TYPES
from core.auto_trainer.frame_safety import (
    FormalActionSafetyGate,
    FrameSafetyAnalyzer,
)
from core.auto_trainer.dashboard_runner import (
    ControlledStop,
    CooperativeRunnerDriver,
    FreshFrameEvidence,
)
from core.coordinates import CoordinateConfig, CoordinateScaler
from core.main_menu_state import analyze_main_menu_state
from core.training_menu_precheck import TrainingMenuPrecheckResult
from core.execution_frames import tap_without_settle
from core.auto_trainer.runtime_control import turn_action, controlled_sleep
from core.auto_trainer.transition_wait import precheck_page_handoff, main_menu_page_handoff
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.executor_parts import (
    verification as _verification,
    training as _training,
    rest as _rest,
    clinic as _clinic,
    tap_plan as _tap_plan,
    frames as _frames,
)

# Each facade instance retains its own live patch points, including isolated imports.
_hooks = _ModuleHooks(globals())

REQUIRED_EXECUTION_TOKEN = "UG_PARENT_AUTOTRAINER_SANDBOX"
SKIP_BUTTON_POINT = (514, 2430)
SUPPORTED_EXECUTION_SCREEN_SIZES = {(720, 1280), (1440, 2560)}
PRECHECK_REFERENCE_SIZE = (1440, 2560)
CLINIC_POST_VERIFY_ATTEMPTS = 3
CLINIC_CONFIRM_TEMPLATE_SHA256 = (
    "e3b2850450ebeb78c0c9f0721df8b7437ed22831da2b740e7c0c44403e0cc554"
)
CLINIC_CONFIRM_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "auto_trainer"
    / "clinic_confirm"
    / "clinic_confirm.png"
)
# These fixed regions bind the confirmation to the medical-room dialog rather
# than to the generic green confirmation button shared by other modal flows.
CLINIC_CONFIRM_TEMPLATE_ANCHORS = (
    ("clinic_title", (20, 370, 700, 455), 0.92),
    ("clinic_illustration", (220, 470, 500, 725), 0.90),
    ("confirm_button", (370, 790, 665, 880), 0.985),
)
CLINIC_CONFIRM_TEMPLATE_SIZE = (720, 1280)


def validate_training_execution_gate(
    *,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
) -> tuple[bool, str]:
    return _verification.validate_training_execution_gate(
        _hooks, mode=mode, execute_training_confirm=execute_training_confirm,
        confirm_token=confirm_token, max_turns=max_turns,
    )


def analyze_clinic_confirm_modal(image_path: str | Path) -> dict[str, Any]:
    """Accept only the provenance-bound medical-room confirmation modal."""
    return _verification.analyze_clinic_confirm_modal(_hooks, image_path)


class DefaultTrainingExecutionVerifier:
    """Fail closed before clicking the final training confirmation button."""

    def __init__(self, *, scenario: str = "grand_masters") -> None:
        self.scenario = scenario

    def precheck(self, image_path: str | Path) -> Any:
        return self._check(image_path, expected_tab=None)

    def verify_target_tab(self, target: str, image_path: str | Path) -> Any:
        return self._check(image_path, expected_tab=target)

    def _check(self, image_path: str | Path, *, expected_tab: str | None) -> Any:
        from core.training_menu_precheck import TrainingMenuPrechecker

        image = Path(image_path)
        if not image.is_file():
            return TrainingMenuPrecheckResult(
                accepted=False,
                reason="cannot read image",
                selected_tab=None,
                evidence={"image": str(image)},
                failures=["image_read"],
            )
        return TrainingMenuPrechecker(scenario=self.scenario).check(
            self._precheck_image_path(image),
            expected_tab=expected_tab,
        )

    def _precheck_image_path(self, image_path: Path) -> Path:
        return image_path


def _precheck_requires_target_tab_normalization(
    precheck: Any,
    *,
    target: str,
) -> bool:
    """Repeat the harmless tab tap when independent selectors disagree."""
    return _verification._precheck_requires_target_tab_normalization(precheck, target=target)


def _ordinary_larc_training_visual_check(check, *, expected_tab=None):
    return _verification._ordinary_larc_training_visual_check(_hooks, check, expected_tab=expected_tab)


class TrainingActionExecutor:
    def __init__(
        self,
        *,
        scenario: str = "grand_masters",
        adb_factory: Callable[[], Any] | None = None,
        outing_adb_factory: Callable[[], Any] | None = None,
        coordinate_config: CoordinateConfig | None = None,
        execution_verifier: Any | None = None,
        main_menu_analyzer: Callable[[bytes], dict[str, Any]] | None = None,
        frame_safety_analyzer: Any | None = None,
        action_safety_gate: Any | None = None,
        clinic_confirm_verifier: Callable[[str | Path], dict[str, Any]] | None = None,
        rest_confirm_planner: Callable[..., dict[str, Any]] | None = None,
        screenshot_dir: str | Path | None = None,
        sleep_fn: Callable[[float], None] = controlled_sleep,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        if scenario not in {"grand_masters", "larc"}:
            raise ValueError(f"unsupported_training_layout:{scenario}")
        self.scenario = scenario
        self.training_coordinate_section = "larc_training_menu" if scenario == "larc" else "training_menu"
        self.adb_factory = adb_factory or self._default_adb_factory
        self.outing_adb_factory = outing_adb_factory
        self.coordinates = coordinate_config or CoordinateConfig()
        self.execution_verifier = execution_verifier or DefaultTrainingExecutionVerifier(scenario=scenario)
        self.main_menu_analyzer = main_menu_analyzer or (
            lambda png: analyze_main_menu_state(png, scenario=scenario)
        )
        self.frame_safety_analyzer = frame_safety_analyzer or FrameSafetyAnalyzer()
        self.action_safety_gate = action_safety_gate or FormalActionSafetyGate()
        self.clinic_confirm_verifier = (
            clinic_confirm_verifier or analyze_clinic_confirm_modal
        )
        self.rest_confirm_planner = (
            rest_confirm_planner or self._default_rest_confirm_planner
        )
        self.screenshot_dir = (
            Path(screenshot_dir)
            if screenshot_dir is not None
            else Path(tempfile.gettempdir()) / "uma_auto_trainer_executor"
        )
        self.sleep_fn = sleep_fn
        self.wall_clock = wall_clock

    def _resolve_screen_size(
        self,
        adb: Any,
        *,
        max_retries: int = 2,
        retry_delay: float = 0.6,
    ) -> tuple[Any, ...]:
        """Resolve device screen size, retrying transient (None, None) ADB timeouts."""
        screen_size = adb.get_screen_size()
        attempts = 0
        while attempts < max_retries and (
            not isinstance(screen_size, tuple)
            or len(screen_size) != 2
            or screen_size[0] is None
            or screen_size[1] is None
        ):
            attempts += 1
            if retry_delay > 0:
                if self.sleep_fn is time.sleep:
                    controlled_sleep(retry_delay)
                else:
                    self.sleep_fn(retry_delay)
            connect_fn = getattr(adb, "connect", None)
            if callable(connect_fn):
                connect_fn()
            screen_size = adb.get_screen_size()
        return screen_size

    @turn_action
    def execute_training(
        self,
        *,
        target: str,
        mode: str,
        execute_training_confirm: bool,
        confirm_token: str | None,
        max_turns: int | None,
        post_action_skip_taps: int = 0,
        settle_seconds: float = 0.7,
        safety_screenshot_dir: str | Path | None = None,
        control_driver: CooperativeRunnerDriver | None = None,
        structured_action_guard: Any | None = None,
    ) -> dict[str, Any]:
        return _training.execute_training(
            _hooks, self, target=target, mode=mode, execute_training_confirm=execute_training_confirm,
            confirm_token=confirm_token, max_turns=max_turns,
            post_action_skip_taps=post_action_skip_taps, settle_seconds=settle_seconds,
            safety_screenshot_dir=safety_screenshot_dir, control_driver=control_driver,
            structured_action_guard=structured_action_guard,
        )

    @turn_action
    def execute_mei_outing(self, *, packet, mode, execute_training_confirm, confirm_token,
                           max_turns, safety_screenshot_dir, control_driver=None,
                           structured_action_guard=None):
        return _training.execute_mei_outing(
            self, packet=packet, mode=mode, execute_training_confirm=execute_training_confirm,
            confirm_token=confirm_token, max_turns=max_turns,
            safety_screenshot_dir=safety_screenshot_dir, control_driver=control_driver,
            structured_action_guard=structured_action_guard,
        )

    @turn_action
    def execute_rest(
        self,
        *,
        mode: str,
        execute_training_confirm: bool,
        confirm_token: str | None,
        max_turns: int | None,
        settle_seconds: float = 0.7,
        safety_screenshot_dir: str | Path | None = None,
        control_driver: CooperativeRunnerDriver | None = None,
        structured_action_guard: Any | None = None,
        recovery_kind: str = "rest",
    ) -> dict[str, Any]:
        return _rest.execute_rest(
            _hooks, self, mode=mode, execute_training_confirm=execute_training_confirm,
            confirm_token=confirm_token, max_turns=max_turns, settle_seconds=settle_seconds,
            safety_screenshot_dir=safety_screenshot_dir, control_driver=control_driver,
            structured_action_guard=structured_action_guard, recovery_kind=recovery_kind,
        )

    def _confirm_open_rest(
        self, *, adb: Any, screen_size: tuple[int, int],
        tap_plan: list[dict[str, Any]], safety_checks: list[dict[str, Any]],
        fresh_frames: list[FreshFrameEvidence],
        control_driver: CooperativeRunnerDriver | None,
        safety_screenshot_dir: str | Path | None, settle_seconds: float,
        expected_confirmation_pair: tuple[str, str] | None = None,
        opening_source: Path | None = None,
        _read_attempt: int = 0,
        recovery_kind: str = "rest",
    ) -> dict[str, Any]:
        """Confirm the rest modal after its caller has verified the opening stage."""
        return _rest._confirm_open_rest(
            _hooks, self, adb=adb, screen_size=screen_size, tap_plan=tap_plan,
            safety_checks=safety_checks, fresh_frames=fresh_frames, control_driver=control_driver,
            safety_screenshot_dir=safety_screenshot_dir, settle_seconds=settle_seconds,
            expected_confirmation_pair=expected_confirmation_pair, opening_source=opening_source,
            _read_attempt=_read_attempt, recovery_kind=recovery_kind,
        )

    @turn_action
    def execute_low_vitality_rest_from_main_menu(
        self,
        *,
        mode: str,
        execute_training_confirm: bool,
        confirm_token: str | None,
        max_turns: int | None,
        vitality_threshold: float = 35.0,
        capture_preflight: bool = False,
        settle_seconds: float = 0.7,
        safety_screenshot_dir: str | Path | None = None,
        control_driver: CooperativeRunnerDriver | None = None,
    ) -> dict[str, Any]:
        """Atomically rest from a freshly verified low-vitality main menu.

        This path deliberately has no training-menu back tap.  The main-menu
        analyzer, resource-text packet, action verdict, and executed tap are all
        derived from the same freshly captured frame.
        """
        return _rest.execute_low_vitality_rest_from_main_menu(
            _hooks, self, mode=mode, execute_training_confirm=execute_training_confirm,
            confirm_token=confirm_token, max_turns=max_turns, vitality_threshold=vitality_threshold,
            capture_preflight=capture_preflight, settle_seconds=settle_seconds,
            safety_screenshot_dir=safety_screenshot_dir, control_driver=control_driver,
        )

    @turn_action
    def execute_clinic(
        self,
        *,
        mode: str,
        execute_training_confirm: bool,
        confirm_token: str | None,
        max_turns: int | None,
        allow_clinic: bool,
        settle_seconds: float = 0.7,
        safety_screenshot_dir: str | Path | None = None,
        control_driver: CooperativeRunnerDriver | None = None,
        structured_action_guard: Any | None = None,
    ) -> dict[str, Any]:
        return _clinic.execute_clinic(
            _hooks, self, mode=mode, execute_training_confirm=execute_training_confirm,
            confirm_token=confirm_token, max_turns=max_turns, allow_clinic=allow_clinic,
            settle_seconds=settle_seconds, safety_screenshot_dir=safety_screenshot_dir,
            control_driver=control_driver, structured_action_guard=structured_action_guard,
        )

    def _tap_plan(self, target: str, post_action_skip_taps: int) -> list[dict[str, Any]]:
        return _tap_plan._tap_plan(_hooks, self, target, post_action_skip_taps)

    def _rest_tap_plan(self, recovery_kind="rest") -> list[dict[str, Any]]:
        return _tap_plan._rest_tap_plan(self, recovery_kind)

    def _clinic_tap_plan(self, *, verified: bool = False) -> list[dict[str, Any]]:
        return _tap_plan._clinic_tap_plan(self, verified=verified)

    def _tap_plan_with_device_points(
        self,
        tap_plan: list[dict[str, Any]],
        screen_size: tuple[int, int],
    ) -> list[dict[str, Any]]:
        return _tap_plan._tap_plan_with_device_points(_hooks, self, tap_plan, screen_size)

    def _execution_context(self, screen_size: tuple[int, int]) -> dict[str, Any]:
        return _tap_plan._execution_context(self, screen_size)

    @staticmethod
    def _size_record(size: tuple[int, int]) -> dict[str, int]:
        return _tap_plan._size_record(size)

    @staticmethod
    def _default_adb_factory() -> Any:
        return _tap_plan._default_adb_factory()

    def _default_rest_confirm_planner(
        self,
        image_path: str | Path,
        *,
        visible_text: str | None = None,
    ) -> dict[str, Any]:
        return _tap_plan._default_rest_confirm_planner(self, image_path, visible_text=visible_text)

    def _verified_clinic_confirm(
        self, image_path: Path
    ) -> tuple[bool, dict[str, Any] | None]:
        return _tap_plan._verified_clinic_confirm(self, image_path)

    def _perform_controlled_tap(
        self,
        *,
        adb: Any,
        tap: dict[str, Any],
        target: str,
        control_driver: CooperativeRunnerDriver | None,
        safety_screenshot_dir: str | Path | None,
        settle_seconds: float,
        structured_action_guard: Any | None = None,
    ) -> dict[str, Any] | None:
        return _frames._perform_controlled_tap(
            _hooks, self, adb=adb, tap=tap, target=target, control_driver=control_driver,
            safety_screenshot_dir=safety_screenshot_dir, settle_seconds=settle_seconds,
            structured_action_guard=structured_action_guard,
        )

    @classmethod
    def _tap_outcome_result(
        cls,
        outcome: dict[str, Any],
        *,
        target: str | None,
        tap_plan: list[dict[str, Any]],
        fresh_frames: list[FreshFrameEvidence],
        **extra: Any,
    ) -> dict[str, Any]:
        return _frames._tap_outcome_result(
            _hooks, cls, outcome, target=target, tap_plan=tap_plan, fresh_frames=fresh_frames, **extra,
        )

    @staticmethod
    def _append_structured_action_safety(
        safety_checks: list[dict[str, Any]],
        outcome: dict[str, Any] | None,
    ) -> None:
        return _frames._append_structured_action_safety(safety_checks, outcome)

    @staticmethod
    def _fresh_frame_record(evidence: FreshFrameEvidence) -> dict[str, Any]:
        return _frames._fresh_frame_record(evidence)

    @classmethod
    def _structured_post_action_frame_record(
        cls,
        outcome: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        return _frames._structured_post_action_frame_record(_hooks, cls, outcome)

    @staticmethod
    def _append_fresh_frame(
        fresh_frames: list[FreshFrameEvidence],
        outcome: dict[str, Any] | None,
    ) -> None:
        return _frames._append_fresh_frame(_hooks, fresh_frames, outcome)

    @classmethod
    def _fresh_frames_report(
        cls, fresh_frames: list[FreshFrameEvidence]
    ) -> dict[str, Any]:
        return _frames._fresh_frames_report(cls, fresh_frames)

    def _capture_safety_frame(
        self,
        adb: Any,
        label: str,
        target: str,
        *,
        safety_screenshot_dir: str | Path | None,
    ) -> Path:
        return _frames._capture_safety_frame(
            _hooks, self, adb, label, target, safety_screenshot_dir=safety_screenshot_dir,
        )

    @staticmethod
    def _verification_record(label: str, result: Any, image_path: Path) -> dict[str, Any]:
        return _frames._verification_record(label, result, image_path)

    def _main_menu_verification_record(self, image_path: Path) -> dict[str, Any]:
        return _frames._main_menu_verification_record(self, image_path)

    @staticmethod
    def _main_menu_vitality_percent(observation: Any) -> float | None:
        return _frames._main_menu_vitality_percent(observation)
