"""Local stop-report evidence. Only explicit job/round references, never a screen grab."""
from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from core.task_failure_frame import MAX_JPEG, MAX_RAW, jpeg
from desktop.product_updates import contained, read_json

_UAF_RUN = re.compile(r"[0-9]{1,5}-[0-9]{8}-[0-9]{6}-[0-9]{3}")
_HOLD = re.compile(r"[0-9]{6}-hold\.jpg")
_SHA = re.compile(r"[0-9a-f]{64}")


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _uaf_prefix(run, number):
    if (not isinstance(run, str) or not _UAF_RUN.fullmatch(run)
            or not 1 <= int(run.split("-")[0]) <= 65535 or type(number) is not int or not 1 <= number <= 9999):
        raise ValueError("invalid_run")
    return "pacer/runs/uaf-cn/" + run + (f"/round-{number:04d}" if number > 1 else "")


def _trace(root, run, number):
    name = _uaf_prefix(run, number)
    path = contained(root, name + "/trace.jsonl")
    with path.open("rb") as stream:
        start = max(0, stream.seek(0, 2) - 65536)
        stream.seek(start)
        raw = stream.read(65536)
    lines = raw.splitlines()[-33:]
    if not lines or not raw.endswith(b"\n"):
        raise ValueError("incomplete_trace")
    # Never search backwards for a picture from a different stop or an earlier attempt.
    stop = json.loads(lines.pop())
    if not isinstance(stop, dict) or stop.get("kind") != "pause":
        raise ValueError("not_paused")
    return stop, lines, _digest(raw)


def uaf_failure(root, run, number, expected_at):
    stop, lines, digest = _trace(root, run, number)
    stamp = datetime.strptime(stop["at"], "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    if stamp != expected_at:
        raise ValueError("stop_changed")
    actions = []
    labels = {"decision": "回合决策", "event": "事件选择", "entered": "接管育成", "deck": "核对卡组",
              "training-verified": "确认训练", "meet-result": "大会结果", "evolution-page": "技能进化",
              "scenario-evolution-page": "剧本进化", "goal-variant": "核对目标赛程", "tap": "点击", "swipe": "滑动"}
    for line in lines:
        try:
            ev = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(ev, dict):
            continue
        kind = ev.get("kind")
        if not isinstance(kind, str):
            continue
        if kind in ("pause", "return"):
            actions.clear()
        elif kind in labels:
            turn, choice = ev.get("turn"), ev.get("chosen")
            label = labels[kind]
            if type(turn) is int and 0 <= turn <= 99:
                label += f"（回合序号 {turn}）"
            if isinstance(choice, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,48}", choice):
                label += " " + choice
            if not actions or actions[-1] != label:
                actions.append(label)
    return {"run": run, "round": number, "trace_sha256": digest, "at": stamp}, stop.get("message"), actions[-8:]


def image_for(root, report):
    """Return a bounded image for the same immutable failure, or no image."""
    root = Path(root).resolve(strict=True)
    try:
        if "task_failure" in report:
            failure = report["task_failure"]
            job = failure.get("job_id")
            if not isinstance(job, str) or not re.fullmatch(r"job-[A-Za-z0-9_-]{1,128}", job):
                return None
            prefix = "runs/jobs/" + job
            result = read_json(contained(root, prefix + "/result.json"))
            info = result.get("failure_frame") or {}
            if (result.get("ok") is not False or info.get("job_id") != job
                    or info.get("sha256") != failure.get("frame_sha256")
                    or not _SHA.fullmatch(str(info.get("sha256", "")))):
                return None
            with contained(root, prefix + "/failure.jpg").open("rb") as stream:
                raw = stream.read(MAX_JPEG + 1)
            if len(raw) > MAX_JPEG or _digest(raw) != info["sha256"]:
                return None
            width, height = info["width"], info["height"]
            if not all(type(v) is int and 0 < v <= 1600 for v in (width, height)):
                return None
            at = datetime.fromisoformat(info["captured_at"]).isoformat()
        elif "uaf_failure" in report:
            info = report["uaf_failure"]
            run, number = info["run"], info["round"]
            stop, _, digest = _trace(root, run, number)
            name = stop.get("frame")
            if (digest != info["trace_sha256"] or stop.get("at") != info["at"]
                    or not isinstance(name, str) or not _HOLD.fullmatch(name)):
                return None
            path = contained(root, _uaf_prefix(run, number) + "/frames/" + name)
            with path.open("rb") as stream:
                raw, width, height = jpeg(stream.read(MAX_RAW + 1))
            at = None  # UAF records the pause time, not the exact capture time.
        else:
            return None
        if not raw.startswith(b"\xff\xd8\xff") or not raw.endswith(b"\xff\xd9"):
            return None
        return dict(media_type="image/jpeg", width=width, height=height, captured_at=at,
                    sha256=_digest(raw), data_base64=base64.b64encode(raw).decode("ascii"))
    except Exception:
        # An expired file, bad image or unreadable decoder never blocks a text-only report.
        return None
