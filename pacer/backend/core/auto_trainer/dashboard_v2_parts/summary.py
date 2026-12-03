"""Build final and career setup summaries."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def build_final_summary_v2(hooks, run_dir: str | Path, *, workspace_root: str | Path) -> dict[str, Any]:
    del workspace_root
    run = hooks.Path(run_dir)
    source = hooks._load_json(run / "final_summary.json") or {}
    payload: dict[str, Any] = {"schema_version": "ug_parent_dashboard.v2.final_summary", "run_id": run.name}
    for section in hooks._FINAL_SECTIONS:
        value = source.get(section)
        payload[section] = value if isinstance(value, dict) else {"status": "unknown"}
    return payload


def build_career_setup_status_v2(
    hooks,
    run_dir: str | Path,
    *,
    deck_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    run = hooks.Path(run_dir)
    verified_support_deck = hooks.build_verified_deck_status(
        run,
        deck_manifest_path=deck_manifest_path or hooks._DEFAULT_DECK_MANIFEST,
    )
    try:
        roots = [
            path for path in run.iterdir()
            if path.is_dir() and path.name.startswith("career_setup")
        ]
        candidates = sorted(
            (
                path
                for root in roots
                for path in hooks._rglob(root, "career_setup_result.json")
                if hooks._io(path).is_file()
            ),
            key=lambda path: hooks._io(path).stat().st_mtime,
            reverse=True,
        )
    except OSError:
        candidates = []
    if not candidates:
        return {
            "schema_version": "ug_parent_dashboard.v2.career_setup",
            "status": "unknown",
            "verified_support_deck": verified_support_deck,
        }
    path = candidates[0]
    try:
        raw = hooks._io(path).read_bytes()
        source = hooks.json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, hooks.json.JSONDecodeError):
        source = None
        raw = b""
    if not isinstance(source, dict) or source.get("schema_version") != "uma.career_setup_cli.v1":
        return {
            "schema_version": "ug_parent_dashboard.v2.career_setup",
            "status": "conflict",
            "evidence_sha256": hooks.hashlib.sha256(raw).hexdigest(),
            "verified_support_deck": verified_support_deck,
        }
    packet = source.get("packet")
    session = source.get("session_after")
    execution = source.get("execution")
    if not isinstance(session, dict) or not isinstance(execution, dict):
        return {
            "schema_version": "ug_parent_dashboard.v2.career_setup",
            "status": "conflict",
            "evidence_sha256": hooks.hashlib.sha256(raw).hexdigest(),
            "verified_support_deck": verified_support_deck,
        }
    expected = session.get("expected_page_states")
    if not isinstance(expected, list) or any(not isinstance(item, str) for item in expected):
        return {
            "schema_version": "ug_parent_dashboard.v2.career_setup",
            "status": "conflict",
            "evidence_sha256": hooks.hashlib.sha256(raw).hexdigest(),
            "verified_support_deck": verified_support_deck,
        }
    payload: dict[str, Any] = {
        "schema_version": "ug_parent_dashboard.v2.career_setup",
        "status": "observed",
        "session_status": session.get("status"),
        "expected_page": expected[0] if len(expected) == 1 else expected,
        "last_action": {
            "tap_count": execution.get("tap_count"),
            "reason": execution.get("reason"),
        },
        "evidence_sha256": hooks.hashlib.sha256(raw).hexdigest(),
        "verified_support_deck": verified_support_deck,
    }
    if isinstance(packet, dict):
        identities = packet.get("identities")
        matches = packet.get("identity_matches")
        if not (
            isinstance(identities, list)
            and isinstance(matches, list)
            and len(identities) == len(matches)
            and all(type(item) is bool for item in matches)
            and all(isinstance(item, str) for item in identities)
        ):
            return {
                "schema_version": "ug_parent_dashboard.v2.career_setup",
                "status": "conflict",
                "evidence_sha256": hooks.hashlib.sha256(raw).hexdigest(),
                "verified_support_deck": verified_support_deck,
            }
        payload.update({
            "page_state": packet.get("page_state"),
            "source_sha256": packet.get("source_sha256"),
            "action_id": packet.get("action_id"),
            "allowlist_matches": matches,
            "allowlist_identities": [
                identity if matched else "未决"
                for identity, matched in zip(identities, matches, strict=True)
            ],
        })
    return payload
