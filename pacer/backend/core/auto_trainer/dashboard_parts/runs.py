"""Build run snapshots, select featured runs and format calendar titles."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def build_dashboard_snapshot(
    hooks,
    runs_root: str | Path,
    *,
    workspace_root: str | Path,
    limit: int,
) -> dict[str, Any]:
    root = hooks.Path(runs_root)
    workspace = hooks.Path(workspace_root)
    run_dirs = [p for p in root.iterdir() if p.is_dir()] if root.exists() else []
    run_dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    selected_run_dirs = list(run_dirs[:limit])
    featured = [
        path
        for path in run_dirs[limit : limit + hooks.DASHBOARD_FEATURE_SCAN_LIMIT]
        if hooks._has_multiple_turn_records(path)
    ][:hooks.DASHBOARD_FEATURED_RUN_LIMIT]
    selected_run_dirs.extend(featured)
    runs = [
        hooks.summarize_run(path, workspace_root=workspace, turn_limit=hooks.DASHBOARD_TURN_LOAD_LIMIT)
        for path in selected_run_dirs
    ]
    return {
        "schema_version": "ug_parent_dashboard.v1",
        "runs_root": hooks._rel(root, workspace),
        "run_count": len(runs),
        "total_run_count": len(run_dirs),
        "runs": runs,
    }


def _has_multiple_turn_records(hooks, path: Path) -> bool:
    candidates = path / "turns"
    search_root = candidates if candidates.is_dir() else path
    found = 0
    try:
        for child in search_root.iterdir():
            if not child.is_dir():
                continue
            if search_root == candidates:
                is_turn = child.name.startswith("turn_")
            else:
                is_turn = "_turn_" in child.name or child.name.startswith("turn_") or hooks._looks_like_turn_dir(child)
            if not is_turn:
                continue
            found += 1
            if found >= 2:
                return True
    except OSError:
        return False
    return False


def summarize_run(
    hooks,
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
    turn_limit: int | None = None,
) -> dict[str, Any]:
    path = hooks.Path(run_dir)
    workspace = hooks.Path(workspace_root)
    turn_dirs = [
        p
        for p in path.iterdir()
        if p.is_dir() and ("_turn_" in p.name or p.name.startswith("turn_") or hooks._looks_like_turn_dir(p))
    ] if path.exists() else []
    live_loop_turns = path / "turns"
    if live_loop_turns.is_dir():
        turn_dirs.extend(p for p in live_loop_turns.iterdir() if p.is_dir() and p.name.startswith("turn_"))
    if path.exists() and not turn_dirs and hooks._looks_like_turn_dir(path):
        turn_dirs = [path]
    turn_dirs.sort(key=hooks._turn_sort_key)
    total_turn_count = len(turn_dirs)
    if turn_limit is not None:
        turn_dirs = turn_dirs[-max(0, turn_limit) :]
    turns = [hooks.summarize_turn(turn, workspace_root=workspace) for turn in turn_dirs]
    standalone = hooks._summarize_standalone_run(path, workspace)
    recent_logs = hooks._summarize_recent_logs(path)
    display_title, display_subtitle = hooks._run_display_text(
        path.name,
        turns,
        standalone,
        recent_logs,
        total_turn_count=total_turn_count,
    )
    return {
        "run_id": path.name,
        "display_title": display_title,
        "display_subtitle": display_subtitle,
        "path": hooks._rel(path, workspace),
        "last_modified": path.stat().st_mtime if path.exists() else None,
        "turn_count": total_turn_count,
        "loaded_turn_count": len(turns),
        "turns": turns,
        "standalone": standalone,
        "recent_logs": recent_logs,
    }


def _run_display_text(
    hooks,
    run_id: str,
    turns: list[dict[str, Any]],
    standalone: dict[str, Any],
    recent_logs: list[dict[str, Any]],
    total_turn_count: int | None = None,
) -> tuple[str, str]:
    if turns:
        latest = turns[-1]
        title = latest.get("display_title") or hooks._calendar_display_title(latest.get("game_state") or {})
        record_count = total_turn_count if total_turn_count is not None else len(turns)
        if not title:
            title = f"训练运行 · {record_count}条记录"
        return title, f"{run_id} · {record_count}条记录"

    return hooks._standalone_display_title(run_id, standalone, recent_logs), run_id


def _calendar_display_title(hooks, game_state: dict[str, Any]) -> str:
    period = hooks._calendar_period_text(game_state.get("game_calendar")) or hooks._calendar_period_text(
        game_state.get("period_text")
    )
    turn = hooks._int_or_none(game_state.get("turn"))
    if turn is None:
        turn = hooks._int_or_none(game_state.get("turn_index"))
    parts = []
    if period:
        parts.append(period)
    if turn is not None:
        parts.append(f"第{turn}回合")
    return " · ".join(parts)


def _calendar_period_text(hooks, value: Any) -> str:
    if isinstance(value, dict):
        return hooks._calendar_period_from_dict(value)
    if not value:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    formatted = hooks._format_period_id(text)
    if formatted:
        return formatted
    if "_" in text and text.isascii():
        return ""
    return text


def _format_period_id(hooks, text: str) -> str:
    parts = text.split("_")
    if len(parts) < 2:
        return ""

    year_key = "_".join(parts[:2])
    year_label = {
        "junior_year": "初级级",
        "classic_year": "经典级",
        "senior_year": "高级级",
    }.get(year_key)
    if not year_label:
        return ""

    rest = parts[2:]
    month_label = ""
    if rest:
        month_label = hooks._month_label(rest[0])
        if month_label:
            rest = rest[1:]

    half_label = {
        "early": "上半",
        "late": "下半",
        "first_half": "上半",
        "second_half": "下半",
    }.get("_".join(rest), "")

    date_label = f"{month_label}{half_label}" if month_label or half_label else ""
    return f"{year_label} {date_label}".strip()


def _month_label(value: str) -> str:
    if value.isdigit():
        month = int(value)
        return f"{month}月" if 1 <= month <= 12 else ""
    return {
        "january": "1月",
        "february": "2月",
        "march": "3月",
        "april": "4月",
        "may": "5月",
        "june": "6月",
        "july": "7月",
        "august": "8月",
        "september": "9月",
        "october": "10月",
        "november": "11月",
        "december": "12月",
    }.get(value, "")


def _calendar_period_from_dict(hooks, value: dict[str, Any]) -> str:
    for key in ("display_text", "label", "period_text", "period", "id"):
        text = hooks._calendar_period_text(value.get(key))
        if text:
            return text

    year_label = hooks._year_label(value.get("year") or value.get("grade") or value.get("class"))
    month = value.get("month")
    month_label = hooks._month_label(str(month)) if month is not None else ""
    half_label = hooks._half_label(value.get("half") or value.get("phase"))
    date_label = f"{month_label}{half_label}" if month_label or half_label else ""
    return f"{year_label} {date_label}".strip()


def _year_label(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return {
        "junior": "初级级",
        "junior_year": "初级级",
        "classic": "经典级",
        "classic_year": "经典级",
        "senior": "高级级",
        "senior_year": "高级级",
        "初级级": "初级级",
        "经典级": "经典级",
        "高级级": "高级级",
    }.get(text, text if not text.isascii() else "")


def _half_label(value: Any) -> str:
    text = str(value or "").strip()
    return {
        "early": "上半",
        "late": "下半",
        "first_half": "上半",
        "second_half": "下半",
        "first": "上半",
        "second": "下半",
        "upper": "上半",
        "lower": "下半",
        "上半": "上半",
        "下半": "下半",
        "上半月": "上半月",
        "下半月": "下半月",
    }.get(text, "")


def _standalone_display_title(
    hooks,
    run_id: str,
    standalone: dict[str, Any],
    recent_logs: list[dict[str, Any]],
) -> str:
    screenshot_count = hooks._int_or_none(standalone.get("screenshot_count")) or 0
    if screenshot_count:
        evidence = f"{screenshot_count}张截图"
    else:
        evidence = f"{len(recent_logs)}条记录"
    return f"{hooks._standalone_kind(run_id)} · {evidence}"


def _standalone_kind(run_id: str) -> str:
    name = run_id.lower()
    if "probe" in name:
        return "探针截图"
    if "safe_advance" in name:
        return "安全推进"
    if "race_route" in name or "target_race" in name:
        return "赛事路线"
    if "event_choice" in name:
        return "事件选择"
    if "speed_toggle" in name:
        return "加速确认"
    if any(token in name for token in ("supervised", "auto_trainer", "one_turn", "training")):
        return "训练运行"
    return "独立运行"


def _summarize_standalone_run(hooks, run_dir: Path, workspace: Path) -> dict[str, Any]:
    if not run_dir.exists():
        return {"screenshot_count": 0, "last_screenshot": None, "screenshots": []}
    screenshots = sorted(run_dir.glob("*.png"))
    return {
        "screenshot_count": len(screenshots),
        "last_screenshot": hooks._rel(screenshots[-1], workspace) if screenshots else None,
        "screenshots": [hooks._rel(path, workspace) for path in screenshots[-12:]],
    }


def _summarize_recent_logs(run_dir: Path, *, max_lines: int = 80) -> list[dict[str, Any]]:
    logs: list[dict[str, Any]] = []
    if not run_dir.exists():
        return logs
    patterns = ("*_stdout.log", "*_stderr.log", "*.log")
    seen: set[Path] = set()
    for pattern in patterns:
        for path in sorted(run_dir.glob(pattern), key=lambda item: item.stat().st_mtime, reverse=True):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            logs.append(
                {
                    "name": path.name,
                    "lines": lines[-max_lines:],
                    "line_count": len(lines),
                }
            )
            if len(logs) >= 4:
                return logs
    return logs
