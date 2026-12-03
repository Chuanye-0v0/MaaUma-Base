"""Legacy offline Mimo extraction, response decoding and cache."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from core.training_parser import StatsGain, TrainingData


def _extract_via_mimo(hooks, self, image_path: str, result: TrainingData) -> None:
    """用 mimo2.5 提取数值增益和训练类型。

        优先使用列裁剪方案（column-based），每栏独立识别 +N。
        如果列裁剪结果不足，回退到整图方案。
        """
    try:
        from core.mimo_client import get_mimo_client
    except ImportError:
        return

    client = get_mimo_client()

    # --- 方案 1：列裁剪 ---
    column_ok = self._extract_via_columns(image_path, client, result)

    if column_ok:
        # 列裁剪成功，用文件名推断训练类型
        filename_type = hooks.infer_training_type_from_filename(image_path)
        if result.training_type == "unknown" and filename_type:
            result.training_type = filename_type
        return

    # --- 方案 2：整图 fallback ---
    hooks.logger.info("列裁剪结果不足，回退整图方案")
    self._extract_via_whole_image(image_path, client, result)

    # --- 最终兜底：文件名推断训练类型 ---
    if result.training_type == "unknown":
        filename_type = hooks.infer_training_type_from_filename(image_path)
        if filename_type:
            result.training_type = filename_type


def _extract_via_columns(
    hooks,
    self, image_path: str, client: Any, result: TrainingData
) -> bool:
    """列裁剪方案：裁剪增益条，单次 MIMO 调用识别所有 +N 及其 x 位置。

        Returns:
            True if enough data was extracted (>=3 non-zero gains).
        """
    img = hooks.read_image_compat(image_path)
    if img is None:
        return False

    h, w = img.shape[:2]
    if w != 1440 or h != 2560:
        hooks.logger.debug(f"图片尺寸 {w}x{h} 非 1440x2560，跳过列裁剪")
        return False

    # 裁剪增益条并在列边界画标记线（帮助 MIMO 理解列位置）
    gain_strip = img[hooks._GAIN_Y_TOP:hooks._GAIN_Y_BOTTOM, 0:1440].copy()
    _col_colors = [
        (0, 0, 255),    # speed - red
        (0, 165, 255),  # stamina - orange
        (0, 255, 0),    # power - green
        (255, 0, 0),    # guts - blue
        (255, 0, 255),  # wisdom - purple
        (0, 255, 255),  # skill_pt - yellow
    ]
    for idx, (col_key, (x0, x1)) in enumerate(hooks.COLUMN_REGIONS.items()):
        color = _col_colors[idx % len(_col_colors)]
        hooks.cv2.line(gain_strip, (x0, 0), (x0, gain_strip.shape[0]), color, 2)

    _, buf = hooks.cv2.imencode(".png", gain_strip)
    strip_b64 = hooks.base64.standard_b64encode(buf.tobytes()).decode("utf-8")

    col_names = ["speed", "stamina", "power", "guts", "wisdom", "skill_pt"]
    col_desc = ", ".join(f"{n}" for n in col_names)
    prompt = (
        f"This image has 6 colored vertical lines dividing it into columns: {col_desc}. "
        "Find all +N gain numbers. For each, report which COLUMN it belongs to. "
        "Output JSON only: {\"gains\":[{\"col\":\"speed\",\"n\":18},{\"col\":\"power\",\"n\":5}]}"
    )

    raw = self._call_mimo_cached(
        mode="column_crop",
        image_bytes=buf.tobytes(),
        prompt=prompt,
        call=lambda: client.analyze_image_base64(strip_b64, prompt),
    )
    parsed = self._extract_json_from_mimo(raw)
    if not parsed or "gains" not in parsed:
        return False
    parsed_type = hooks.TYPE_MAP.get(str(parsed.get("t", "")))
    if parsed_type:
        result.training_type = parsed_type

    # 归档到列：优先用 MIMO 报告的 col，x 位置作为 fallback
    gains: dict[str, int] = {k: 0 for k in hooks.COLUMN_REGIONS}
    components: dict[str, list[int]] = {k: [] for k in hooks.COLUMN_REGIONS}
    col_centers = {k: (x0 + x1) / 2 for k, (x0, x1) in hooks.COLUMN_REGIONS.items()}
    _X_BIAS = 0.05

    for item in parsed["gains"]:
        val = abs(int(item.get("n", 0)))
        if val <= 0 or val > 40:
            continue

        # 优先使用 col 字段（来自带标记线的图片）
        col = item.get("col", "")
        if col not in hooks.COLUMN_REGIONS:
            # fallback：x 位置最近中心
            x_frac = float(item.get("x", 0)) + _X_BIAS
            x_px = x_frac * 1440
            col = min(col_centers, key=lambda k: abs(x_px - col_centers[k]))
        if col:
            gains[col] += val
            components[col].append(val)

    # 归档到 StatsGain
    result.raw_mimo = {
        "source": "column_crop",
        "gains": gains,
        "components": components,
        "raw_positions": parsed["gains"],
    }

    non_zero = sum(1 for v in gains.values() if v > 0)
    return non_zero >= 1


def _extract_via_whole_image(
    hooks,
    self, image_path: str, client: Any, result: TrainingData
) -> None:
    """整图 fallback 方案（原有逻辑）。"""
    prompt = (
        "Read the training result area by COLUMN POSITION from left to right.\n"
        "There are exactly 6 horizontal columns in this order:\n"
        "  Column 1 (leftmost): 速度/Speed -> sp\n"
        "  Column 2: 耐力/Stamina -> st\n"
        "  Column 3: 力量/Power -> pw\n"
        "  Column 4: 根性/Guts -> gt\n"
        "  Column 5: 智力/Wisdom -> ws\n"
        "  Column 6 (rightmost): 技能点/SkillPt -> sk\n"
        "\n"
        "For each column, read ALL green +N numbers that appear in that column.\n"
        "A column may have multiple +N numbers (e.g. +4 and +7 in skill point column).\n"
        "Record each +N as a component, then sum them for the total.\n"
        "\n"
        "CRITICAL RULES:\n"
        "- Do NOT move numbers between columns based on meaning.\n"
        "- Numbers in the 技能点 column MUST go to sk, even if they look like other stats.\n"
        "- If 技能点 column has +4 and +7, then sk_components=[4,7] and sk=11.\n"
        "- Do NOT read the large current stat totals (like 207, 170).\n"
        "- If a column shows no +N, use empty list and 0.\n"
        "\n"
        "Also: sup=number of character portrait circles. frd=true if 友情训练 visible.\n"
        "Output JSON:\n"
        "{\"t\":\"?\",\"sp\":0,\"st\":0,\"pw\":0,\"gt\":0,\"ws\":0,\"sk\":0,"
        "\"sp_c\":[],\"st_c\":[],\"pw_c\":[],\"gt_c\":[],\"ws_c\":[],\"sk_c\":[],"
        "\"fail\":0,\"sup\":0,\"frd\":false}"
    )

    try:
        image_bytes = hooks.io_path(image_path).read_bytes()
    except OSError:
        image_bytes = str(image_path).encode("utf-8")
    raw = self._call_mimo_cached(
        mode="whole_image",
        image_bytes=image_bytes,
        prompt=prompt,
        call=lambda: client.analyze_image(image_path, prompt),
    )
    parsed = self._extract_json_from_mimo(raw)
    if not parsed:
        return

    result.raw_mimo = parsed

    # --- 训练类型推断（仅当文件名推断失败时） ---
    t = str(parsed.get("t", ""))
    if t in hooks.TYPE_MAP:
        result.training_type = hooks.TYPE_MAP[t]
    elif result.training_type == "unknown":
        GAIN_KEY_MAP = {"sp": "speed", "st": "stamina", "pw": "power", "gt": "guts", "ws": "wisdom"}
        best_key = max(GAIN_KEY_MAP, key=lambda k: int(parsed.get(k, 0) or 0))
        best_val = int(parsed.get(best_key, 0) or 0)
        if best_val > 0:
            result.training_type = GAIN_KEY_MAP[best_key]

    # --- pt_misassigned 检测 ---
    self._check_pt_misassign(parsed, result)

    if result.failure_rate is None and "fail" in parsed:
        result.failure_rate = self._safe_int(parsed.get("fail"))

    if "sup" in parsed and result.support_slots_source is None:
        mimo_sup = self._safe_int(parsed.get("sup"))
        if mimo_sup is not None and mimo_sup > 0:
            if result.support_count is None or result.support_count == 0:
                result.support_count = mimo_sup

    if "frd" in parsed and result.support_slots_source is None:
        result.friendship = bool(parsed["frd"])


def _apply_gains_from_mimo(self, parsed: dict, sg: StatsGain) -> None:
    """Legacy MIMO helper: external candidates never populate decision gains."""
    del parsed, sg


def _check_pt_misassign(parsed: dict, result: TrainingData) -> None:
    """检测 pt 点是否被误分配到非 sk 字段。

        如果 sk_c（技能点组件）有值，但 sk=0 或 None，
        同时 pw/gt/ws 有值疑似来自 pt 点区域，标记 warning。
        """
    sk_components = parsed.get("sk_c", [])
    sk_val = parsed.get("sk", 0)

    if isinstance(sk_components, list) and len(sk_components) > 0:
        expected_sk = sum(int(v) for v in sk_components if v is not None)
        if expected_sk > 0 and (not sk_val or int(sk_val) == 0):
            result.unknown_fields.append("pt_sum_correction_applied")

    # 检查非 sk 字段是否可能包含 pt 点数字
    sk_nums = set()
    if isinstance(sk_components, list):
        sk_nums = {int(v) for v in sk_components if v is not None}

    for key in ("pw", "gt", "ws"):
        val = parsed.get(key)
        if val is not None and int(val) > 0 and int(val) in sk_nums:
            result.unknown_fields.append(f"pt_misassigned_possible:{key}={val}")


def _safe_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _call_mimo_cached(
    hooks,
    self,
    mode: str,
    image_bytes: bytes,
    prompt: str,
    call,
) -> Any:
    """Call MIMO with a disk cache keyed by image content and prompt."""
    if not self._cache_enabled or self._cache_dir is None:
        return call()

    digest = hooks.hashlib.sha256()
    digest.update(self._CACHE_VERSION.encode("utf-8"))
    digest.update(mode.encode("utf-8"))
    digest.update(hooks.hashlib.sha256(prompt.encode("utf-8")).digest())
    digest.update(hooks.hashlib.sha256(image_bytes).digest())
    cache_path = self._cache_dir / f"{digest.hexdigest()}.json"

    if cache_path.exists():
        try:
            cached = hooks.json.loads(cache_path.read_text(encoding="utf-8"))
            raw_text = cached.get("raw_text")
            if isinstance(raw_text, str):
                return raw_text
        except (OSError, hooks.json.JSONDecodeError):
            hooks.logger.debug("Ignoring invalid MIMO cache file: %s", cache_path)

    raw_text = call()
    if not isinstance(raw_text, str):
        return raw_text
    try:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            hooks.json.dumps(
                {"mode": mode, "raw_text": raw_text},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        hooks.logger.debug("Failed to write MIMO cache %s: %s", cache_path, exc)

    return raw_text


def _extract_json_from_mimo(hooks, self, text: str) -> dict | None:
    """从 mimo 返回文本中提取 JSON。

        支持三种格式：
        1. 纯 JSON：{"t":"speed",...}
        2. Markdown fenced JSON：```json\n{...}\n```
        3. 普通文本夹 JSON：识别结果如下：{...}
        """
    if not text:
        return None

    # 策略1: 提取 ```json ... ``` 代码块
    fence_match = hooks.re.search(r"```json\s*(\{.*?\})\s*```", text, hooks.re.DOTALL)
    if fence_match:
        try:
            return hooks.json.loads(fence_match.group(1))
        except hooks.json.JSONDecodeError:
            pass

    # 策略2: 遍历找第一个含有效增益数据的 JSON 对象
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                candidate = text[start:i + 1]
                try:
                    parsed = hooks.json.loads(candidate)
                    values = [parsed.get(k) for k in ("sp", "st", "pw", "gt", "ws", "sk")]
                    if any(v is not None and v != 0 for v in values):
                        return parsed
                except hooks.json.JSONDecodeError:
                    pass
                start = -1

    # 策略3: 兜底 — 接受任何有效 JSON（含全0模板）
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return hooks.json.loads(text[start:i + 1])
                except hooks.json.JSONDecodeError:
                    start = -1

    return None
