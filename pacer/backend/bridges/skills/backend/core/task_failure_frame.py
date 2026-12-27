"""One in-memory game observation, scoped to a single public worker invocation.

Never requests a screenshot. The ordinary no-archive retention policy still
applies to working PNGs. Only a failed job may keep a bounded local JPEG.
"""
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import re
import time

_active = ContextVar("daily_failure_frame", default=None)
MAX_JPEG = 480 * 1024
MAX_RAW = 12 * 1024 * 1024


def begin(enabled):
    return _active.set({} if enabled else None)


def forget():
    slot = _active.get()
    if slot is not None:
        slot.clear()


def observed(raw):
    slot = _active.get()
    if slot is not None:
        slot.clear()
        if isinstance(raw, bytes) and 0 < len(raw) <= MAX_RAW and raw.startswith(b"\x89PNG\r\n\x1a\n"):
            slot.update(raw=raw, tick=time.monotonic(), at=datetime.now(timezone.utc).isoformat())


def jpeg(raw):
    """Decode only game-size frames, strip metadata and fit the direct BF limit."""
    import cv2
    import numpy as np

    if not 0 < len(raw) <= MAX_RAW:
        raise ValueError("frame_size")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        w, h = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    elif raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"):
        # Read SOF dimensions before decoding a potentially damaged local JPEG.
        pos = 2
        while pos + 9 < len(raw) and raw[pos] == 0xff:
            tag = raw[pos + 1]
            if tag in (0xc0, 0xc1, 0xc2):
                h, w = int.from_bytes(raw[pos+5:pos+7], "big"), int.from_bytes(raw[pos+7:pos+9], "big")
                break
            size = int.from_bytes(raw[pos+2:pos+4], "big")
            if size < 2 or tag == 0xda:
                raise ValueError("frame_header")
            pos += size + 2
        else:
            raise ValueError("frame_header")
    else:
        raise ValueError("frame_type")
    if min(w, h) < 64 or max(w, h) > 8192 or w * h > 16_000_000:
        raise ValueError("frame_dimensions")
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if image is None or image.shape[:2] != (h, w):
        raise ValueError("frame_decode")
    for bound, quality in ((1600, 88), (1440, 78), (1280, 70), (960, 60)):
        scale = min(1, bound / max(w, h))
        pixels = image if scale == 1 else cv2.resize(image, (round(w*scale), round(h*scale)), interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok and len(encoded) <= MAX_JPEG:
            return encoded.tobytes(), pixels.shape[1], pixels.shape[0]
    raise ValueError("frame_too_large")


def finish(token, directory, result):
    slot = _active.get()
    _active.reset(token)
    if (not slot or not isinstance(result, dict) or result.get("ok") is not False
            or not re.fullmatch(r"job-[A-Za-z0-9_-]{1,128}", directory.name)
            or time.monotonic() - slot["tick"] > 120
            or re.search("operator_stop|account|login|password|credential|captcha|登录|密码", str(result.get("reason", "")), re.I)):
        return
    raw, width, height = jpeg(slot["raw"])
    with (directory / "failure.jpg").open("xb") as stream:
        stream.write(raw)
    result["failure_frame"] = dict(job_id=directory.name, captured_at=slot["at"],
                                   sha256=hashlib.sha256(raw).hexdigest(), width=width, height=height)
