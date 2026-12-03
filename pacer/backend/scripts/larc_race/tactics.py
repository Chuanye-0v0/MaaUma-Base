"""Tactics for the L'Arc race route."""

import hashlib
import json
from pathlib import Path
from core.frame_io import io_path
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json


def _file_sha256(path: Path | str) -> str:
    return hashlib.sha256(io_path(path).read_bytes()).hexdigest()


def _race_tactic_state_path(run_root: Path) -> Path:
    return Path(run_root) / "session" / "larc_race_tactic_state.json"


def _load_race_tactic_state(run_root: Path, run_id: str) -> dict:
    path = _race_tactic_state_path(run_root)
    default = {
        "schema_version": "uma.larc_race_tactic_state.v1",
        "run_session_id": run_id,
        "solo_leader_restore_style": None,
        "front_aptitude_rejected": False,
        "observed_front_aptitude": None,
    }
    if not path.is_file():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
    if not isinstance(data, dict) or data.get("run_session_id") != run_id:
        return default
    return {
        **default,
        "solo_leader_restore_style": data.get("solo_leader_restore_style")
        if data.get("solo_leader_restore_style") in {"leader"}
        else None,
        "front_aptitude_rejected": bool(data.get("front_aptitude_rejected")),
        "observed_front_aptitude": data.get("observed_front_aptitude"),
    }


def _save_race_tactic_state(run_root: Path, state: dict) -> None:
    _atomic_write_json(_race_tactic_state_path(run_root), state)
