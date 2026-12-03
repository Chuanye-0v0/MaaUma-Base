"""Record canonical turns and validate archived training images."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def record_dashboard_turn(
    hooks,
    run_dir: str | Path,
    source_turn_dir: str | Path,
    *,
    turn_index: int,
    workspace_root: str | Path,
    display_title: str,
    display_subtitle: str,
) -> dict[str, Any]:
    if not isinstance(turn_index, int) or isinstance(turn_index, bool) or turn_index < 1:
        raise ValueError("turn_index_invalid")
    run = hooks.Path(run_dir)
    source = hooks.Path(source_turn_dir)
    if not source.is_dir():
        raise ValueError("source_turn_dir_missing")
    run.mkdir(parents=True, exist_ok=True)
    manifest_path = run / "run_manifest.json"
    if not manifest_path.exists():
        manifest = {
            "schema_version": "ug_parent_dashboard.v2.run_manifest",
            "run_id": run.name,
            "display_title": str(display_title),
            "display_subtitle": str(display_subtitle),
            "status": "running",
            "phases": [
                {"id": phase_id, "label": label, "status": status}
                for phase_id, label, status in hooks._DEFAULT_RUN_PHASES
            ],
        }
        hooks._write_json_exclusive(manifest_path, manifest)
    if hooks._canonical_run_manifest(run) is None:
        raise ValueError("run_manifest_invalid")

    packet = hooks.canonical_turn_packet(source, workspace_root)
    packet["identity"] = {"run_id": run.name, "turn_index": turn_index}
    digest = hooks.packet_sha256(packet)
    wrapper = {
        "schema_version": "ug_parent_dashboard.v2.turn_packet",
        "packet": packet,
        "turn_packet_sha256": digest,
    }
    destination = run / "turns" / f"turn_{turn_index:03d}" / "turn_packet.json"
    if destination.exists():
        existing = hooks._load_json(destination)
        if existing != wrapper:
            raise ValueError("turn_packet_conflict")
    else:
        hooks._write_json_exclusive(destination, wrapper)
    training_archive_path = hooks._archive_training_images(
        destination.parent,
        packet,
        turn_packet_sha256=digest,
        workspace_root=workspace_root,
        source_turn_root=source,
    )
    return {
        "run_manifest_path": str(manifest_path),
        "turn_packet_path": str(destination),
        "turn_packet_sha256": digest,
        "training_evidence_archive_path": (
            str(training_archive_path) if training_archive_path is not None else None
        ),
    }


def archive_recorded_turn_training_evidence(
    hooks,
    run_dir: str | Path,
    *,
    turn_index: int,
    source_workspace_root: str | Path,
) -> dict[str, Any]:
    if not isinstance(turn_index, int) or isinstance(turn_index, bool) or turn_index < 1:
        raise ValueError("turn_index_invalid")
    run = hooks.Path(run_dir)
    turn_dir = run / "turns" / f"turn_{turn_index:03d}"
    stored = hooks._load_json(turn_dir / "turn_packet.json")
    packet = stored.get("packet") if isinstance(stored, dict) else None
    digest = stored.get("turn_packet_sha256") if isinstance(stored, dict) else None
    identity = packet.get("identity") if isinstance(packet, dict) else None
    if (
        not isinstance(stored, dict)
        or stored.get("schema_version") != "ug_parent_dashboard.v2.turn_packet"
        or not isinstance(packet, dict)
        or not isinstance(digest, str)
        or hooks.packet_sha256(packet) != digest
        or not isinstance(identity, dict)
        or identity.get("run_id") != run.name
        or identity.get("turn_index") != turn_index
    ):
        raise ValueError("dashboard_turn_packet_invalid")
    manifest_path = hooks._archive_training_images(
        turn_dir,
        packet,
        turn_packet_sha256=digest,
        workspace_root=source_workspace_root,
    )
    if manifest_path is None:
        raise ValueError("dashboard_training_options_missing")
    return {
        "turn_packet_sha256": digest,
        "training_evidence_archive_path": str(manifest_path),
        "training_evidence_archive_sha256": hooks.hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    }


def _write_json_exclusive(hooks, path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (hooks.json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    try:
        with path.open("xb") as handle:
            handle.write(encoded)
    except FileExistsError:
        raise ValueError("dashboard_artifact_already_exists") from None


def _archive_training_images(
    hooks,
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
    source_turn_root: str | Path | None = None,
) -> Path | None:
    capture = packet.get("capture") if isinstance(packet.get("capture"), dict) else {}
    options = capture.get("options")
    if not isinstance(options, list):
        return None
    by_type = {
        option.get("training_type"): option
        for option in options
        if isinstance(option, dict) and option.get("training_type") in hooks._TRAINING_TYPES
    }
    if len(options) != len(hooks._TRAINING_TYPES) or set(by_type) != set(hooks._TRAINING_TYPES):
        return None

    roots = [hooks.Path(workspace_root).resolve()]
    if source_turn_root is not None:
        roots.append(hooks.Path(source_turn_root).resolve(strict=True))
    cards = []
    for training_type in hooks._TRAINING_TYPES:
        option = by_type[training_type]
        packet_image_path = option.get("image_path")
        if not isinstance(packet_image_path, str) or not packet_image_path.strip():
            raise ValueError("dashboard_training_image_source_invalid")
        requested = hooks.Path(packet_image_path)
        source = (
            requested if requested.is_absolute() else roots[0] / requested
        ).resolve(strict=True)
        if not any(hooks._path_is_within(source, root) for root in roots):
            raise ValueError("dashboard_training_image_source_invalid") from None
        if not source.is_file():
            raise ValueError("dashboard_training_image_source_invalid")
        payload = source.read_bytes()
        digest = hooks.hashlib.sha256(payload).hexdigest()
        suffix = source.suffix.lower() if source.suffix else ".png"
        archived = turn_dir / "evidence" / "training" / f"{training_type}{suffix}"
        archived.parent.mkdir(parents=True, exist_ok=True)
        if archived.exists():
            if archived.read_bytes() != payload:
                raise ValueError("dashboard_training_archive_conflict")
        else:
            try:
                with archived.open("xb") as handle:
                    handle.write(payload)
            except FileExistsError:
                if archived.read_bytes() != payload:
                    raise ValueError("dashboard_training_archive_conflict") from None
        cards.append({
            "training_type": training_type,
            "packet_image_path": packet_image_path,
            "archive_path": archived.relative_to(turn_dir).as_posix(),
            "source_image_sha256": digest,
        })

    packet_path = turn_dir / "turn_packet.json"
    if not packet_path.is_file() or packet_path.is_symlink():
        raise ValueError("dashboard_turn_packet_invalid")
    manifest = {
        "schema_version": hooks._TRAINING_ARCHIVE_SCHEMA,
        "turn_packet_sha256": turn_packet_sha256,
        "turn_packet_bytes_sha256": hooks.hashlib.sha256(
            packet_path.read_bytes()
        ).hexdigest(),
        "cards": cards,
    }
    manifest_path = turn_dir / "training_evidence_archive.json"
    if manifest_path.exists():
        if hooks._load_json(manifest_path) != manifest:
            raise ValueError("dashboard_training_archive_manifest_conflict")
    else:
        hooks._write_json_exclusive(manifest_path, manifest)
    return manifest_path


def _path_is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _load_strict_training_archive(hooks, path: Path) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if not raw or len(raw) > hooks._MAX_TRAINING_ARCHIVE_BYTES:
        return None

    def reject_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate_key")
            value[key] = item
        return value

    try:
        archive = hooks.json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=reject_duplicates,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()),
        )
        canonical = (
            hooks.json.dumps(
                archive,
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
    except (UnicodeDecodeError, ValueError, hooks.json.JSONDecodeError):
        return None
    return archive if type(archive) is dict and raw == canonical else None


def _validate_training_archive_cards(
    hooks,
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
    manifest: dict[str, Any],
) -> dict[str, str]:
    if (
        frozenset(manifest) != hooks._TRAINING_ARCHIVE_KEYS
        or manifest.get("schema_version") != hooks._TRAINING_ARCHIVE_SCHEMA
        or manifest.get("turn_packet_sha256") != turn_packet_sha256
        or not hooks._is_sha256(manifest.get("turn_packet_bytes_sha256"))
        or type(manifest.get("cards")) is not list
        or len(manifest["cards"]) != len(hooks._TRAINING_TYPES)
    ):
        return {}
    capture = packet.get("capture") if isinstance(packet.get("capture"), dict) else {}
    options = capture.get("options") if isinstance(capture.get("options"), list) else []
    packet_paths = {
        option.get("training_type"): option.get("image_path")
        for option in options
        if (
            type(option) is dict
            and option.get("training_type") in hooks._TRAINING_TYPES
            and type(option.get("image_path")) is str
            and option["image_path"]
        )
    }
    if len(options) != len(hooks._TRAINING_TYPES) or frozenset(packet_paths) != frozenset(hooks._TRAINING_TYPES):
        return {}
    if [
        card.get("training_type") if type(card) is dict else None
        for card in manifest["cards"]
    ] != list(hooks._TRAINING_TYPES):
        return {}

    root = hooks.Path(workspace_root).resolve()
    turn_root = turn_dir.resolve()
    archived_paths: dict[str, str] = {}
    for card in manifest["cards"]:
        if type(card) is not dict or frozenset(card) != hooks._TRAINING_ARCHIVE_CARD_KEYS:
            return {}
        training_type = card.get("training_type")
        packet_image_path = card.get("packet_image_path")
        archive_path = card.get("archive_path")
        expected_sha = card.get("source_image_sha256")
        if (
            type(training_type) is not str
            or training_type not in hooks._TRAINING_TYPES
            or type(packet_image_path) is not str
            or not packet_image_path
            or packet_image_path != packet_paths.get(training_type)
            or type(archive_path) is not str
            or not archive_path
            or not hooks._is_sha256(expected_sha)
        ):
            return {}
        requested = hooks.Path(archive_path)
        if (
            requested.is_absolute()
            or requested.parent != hooks.Path("evidence") / "training"
            or requested.stem != training_type
        ):
            return {}
        candidate = turn_dir / requested
        if (
            candidate.is_symlink()
            or candidate.parent.is_symlink()
            or candidate.parent.parent.is_symlink()
        ):
            return {}
        try:
            archived = candidate.resolve(strict=True)
            archived.relative_to(turn_root)
            relative = archived.relative_to(root)
            raw_image = archived.read_bytes()
        except (OSError, ValueError):
            return {}
        if (
            not archived.is_file()
            or len(raw_image) > 25_000_000
            or hooks.hashlib.sha256(raw_image).hexdigest() != expected_sha
        ):
            return {}
        archived_paths[training_type] = relative.as_posix()
    return (
        archived_paths
        if frozenset(archived_paths) == frozenset(hooks._TRAINING_TYPES)
        else {}
    )


def _archived_training_image_paths(
    hooks,
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
) -> dict[str, str] | None:
    manifest_path = turn_dir / "training_evidence_archive.json"
    if not manifest_path.exists():
        return None
    manifest = hooks._load_strict_training_archive(manifest_path)
    if manifest is None:
        return {}
    return hooks._validate_training_archive_cards(
        turn_dir,
        packet,
        turn_packet_sha256=turn_packet_sha256,
        workspace_root=workspace_root,
        manifest=manifest,
    )
