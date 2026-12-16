"""Guard the byte-level contract between the public backend and Pacer's skill bridge."""
from hashlib import sha256
import importlib
from pathlib import Path
import runpy
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
BRIDGE = REPO / "pacer/backend/bridges/skills/backend"

INTENTIONAL_BRIDGE_DIVERGENCE = {
    "config/__init__.py": "Extends config.__path__ to the bundled Pacer settings package.",
    "config/settings.py": "Loads Pacer controller settings and binds the selected endpoint for the skill worker.",
    "core/__init__.py": "Extends core.__path__ to resolve Pacer-only modules inside the standalone backend.",
    "core/adb.py": "Re-exports Pacer's ADB implementation with its capture and input transport.",
    "core/autonomous_training/confirmation.py": "Requires both action-frame hashes and reports observation flags for final confirmation.",
    "core/autonomous_training/harvest.py": "Authorizes skill-evolution settlement actions and verifies their page transitions.",
    "core/autonomous_training/harvest_observer.py": "Recognizes the skill-evolution selection, confirmation and animation pages.",
    "core/autonomous_training/harvest_skills.py": "Allows a bounded delayed recapture while the skill confirmation modal opens.",
    "core/autonomous_training/live.py": "Carries the current evolution policy and the focus of a successful in-game scroll across captures.",
    "core/autonomous_training/observer.py": "Forwards the evolution policy and scroll focus and widens the terminal betweener label crop.",
    "core/autonomous_training/return_after_learning.py": "Binds the verified skill balance to the actual return input's source frame.",
    "core/autonomous_training/success_close.py": "Binds the success-close receipt to frames captured around the input.",
    "core/autonomous_training/trainee.py": "Resolves portrait art from Pacer's packaged resource layouts.",
    "core/champions_race/observer.py": "Recognizes a blinking result banner when the current match has an owned submission.",
    "core/coordinates.py": "Uses Pacer's coordinate configuration and verification root.",
    "core/skill_acquisition_parser.py": "Discovers bundled Chinese Tesseract data and removes evolution-badge OCR noise.",
    "core/skill_batch_purchase_executor.py": "Reobserves selection and confirmation controls and handles missing discount OCR.",
    "core/skill_planner/__init__.py": "Exports Pacer's planner package interface to skill-worker imports.",
    "core/skill_planner/candidate_set.py": "Uses Pacer's candidate aggregation and capture-provenance rules.",
    "core/skill_planner/catalog.py": "Loads Pacer's skill catalog and upgrade relations.",
    "core/skill_planner/models.py": "Uses Pacer's planner model classes so plans and evidence share types.",
    "core/skill_planner/planner.py": "Delegates purchases to Pacer's skill planner and optimizer.",
    "core/skill_planner/preference_rules.py": "Uses Pacer's preference-rule resolution when scoring purchases.",
    "core/skill_planner/preferences.py": "Loads Pacer's skill preference profiles and policy defaults.",
    "core/skill_planner/replay.py": "Uses Pacer's replay and capture-binding implementation.",
    "core/skill_planner/scoring.py": "Uses Pacer's eligibility and scoring rules.",
    "core/skill_planner/semantics.py": "Loads Pacer's skill mechanics and semantic provenance types.",
    "core/skill_purchase_atomic_navigation.py": "Validates replay and handles parser abstention before atomic navigation.",
    "core/skill_purchase_dialog.py": "Verifies the reviewed name exactly and recognizes Pacer's terminal dialog layouts.",
    "core/skill_purchase_executor.py": "Handles parser abstention and binds action evidence across staged skill purchases.",
    "core/skill_purchase_live_adapter.py": "Recognizes both return-button positions and corroborates flickering discount OCR.",
    "core/skill_purchase_plan_promotion.py": "Uses Pacer's plan promotion and row-binding implementation.",
    "core/support_library/art_matcher.py": "Uses Pacer's support-card artwork matcher.",
    "core/support_library/live.py": "Owns the MuMu IPC frame source and falls back to ADB for capture.",
    "desktop/__init__.py": "Extends desktop.__path__ to resolve Pacer's bundled desktop modules.",
    "desktop/mfa_backend.py": "Dispatches only task owners packaged with the Pacer bridge.",
    "desktop/mfa_plant_resume.py": "Checks the original plant dispatch receipts before accepting a continuation.",
    "desktop/mfa_restart_resume.py": "Binds same-account restart verification to Pacer's observed trainer ID.",
    "desktop/umaa_public_context.py": "Advertises and dry-runs only tasks packaged with the Pacer bridge.",
    "scripts/ug_parent_skill_purchase_atomic.py": "Binds atomic purchase reports and closure proofs to the frames used for input.",
    "scripts/ug_parent_skill_purchase_batch.py": "Uses the worker's OpenCV image loader and a one-second post-selection settle.",
    "scripts/ug_parent_skill_purchase_batch_final_confirm.py": "Resolves Pacer run artifacts and binds final confirmation to the review and action frames.",
}


def test_mirrored_python_sources():
    outer = {path.relative_to(BACKEND) for path in BACKEND.rglob("*.py")}
    bridge = {path.relative_to(BRIDGE) for path in BRIDGE.rglob("*.py")}
    mirrored = outer & bridge
    assert mirrored, "No mirrored Python sources found"
    different = {
        path.as_posix() for path in mirrored
        if sha256((BACKEND / path).read_bytes()).digest() != sha256((BRIDGE / path).read_bytes()).digest()
    }
    unexpected = sorted(different - INTENTIONAL_BRIDGE_DIVERGENCE.keys())
    stale = sorted(INTENTIONAL_BRIDGE_DIVERGENCE.keys() - different)
    assert not (unexpected or stale), f"Undocumented bridge differences: {unexpected}\nStale exceptions: {stale}"


def test_standalone_worker_imports(tmp_path):
    # A checkout-wide PYTHONPATH or modules cached by another test can mask a missing dependency.
    subprocess.run([sys.executable, "-IB", __file__], cwd=tmp_path, check=True)


if __name__ == "__main__":
    pacer = BRIDGE.parents[2]
    worker = runpy.run_path(str(pacer / "scripts/larc_d1_skill_worker.py"))
    api = worker["_load_d1"](BRIDGE, endpoint="127.0.0.1:65535")
    worker["_load_race_api"](api)
    # These owners have imports that run only when their task is selected.
    for name in (
        "core.daily_tasks.live", "core.champions_registration.observer", "core.racing_carnival.observer",
        "core.story_event.cycle", "desktop.mfa_harvest_factor_handoff", "desktop.umaa_plant_setup_resume",
    ):
        importlib.import_module(name)
    for name, module in sys.modules.copy().items():
        if name.partition(".")[0] in {"config", "core", "desktop", "scripts"} or name.startswith("_main_"):
            origin = getattr(module, "__file__", None)
            if origin:
                assert Path(origin).resolve().is_relative_to(pacer), (name, origin)
