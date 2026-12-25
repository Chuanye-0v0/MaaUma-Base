from desktop.umaa_public_context import endpoint as _public_endpoint
"""Project-native capture and guarded input for zero-cost Free Gacha pulls."""
from __future__ import annotations

import json
import time

import cv2
import numpy as np

from core.action_recovery import ReobserveRequired, action_boundary, await_candidate, require_fresh_observation
from core.free_gacha import SCOPES
from core.free_gacha.observer import (
    FORBIDDEN_TOP_RIGHT,
    _banner_signature,
    _footer_bright,
    _green_ratio,
    _recruit_tab_selected,
    observe,
)
from core.support_library.live import SupportDevice

PAGES = {
    'open_gacha': {'home'},
    'open_free_pull': {'gacha_hub'},
    'open_pickup_settings': {'gacha_hub'},
    'confirm_pickup': {'gacha_pickup_select'},
    'cancel_pickup': {'gacha_pickup_select'},
    **{f'pickup_slot_{i}': {'gacha_pickup_select'} for i in range(1, 11)},
    'next_banner': {'gacha_hub'},
    'return_home': {'gacha_hub'},
    'confirm_free_pull': {'gacha_confirm'},
    'cancel_confirm': {'gacha_confirm'},
    'back_to_hub': {'gacha_results'},
    'skip_promotion': {'promotion'},
    'close_notice': {'notice'},
    'close_story': {'story_unlock'},
    'close_popup': {'popup'},
    'confirm_date_change': {'date_change'},
    'advance_draw': {'unknown'},
}

EFFECTS = {
    'confirm_free_pull': 'free_pull',
    'advance_draw': 'settlement',
}


def authorize(action, current, expected, state, options):
    if current.get('endpoint') != expected.get('endpoint') or current.get('endpoint') != _public_endpoint():
        raise RuntimeError('free_gacha_endpoint_not_bound')
    if current.get('page') not in PAGES.get(action, set()):
        raise RuntimeError('free_gacha_action_not_allowed')
    candidate = current.get('actions', {}).get(action)
    prior = expected.get('actions', {}).get(action)
    if current.get('page') != expected.get('page') or not candidate or not prior:
        raise ReobserveRequired(action, current)
    for key in ('effect', 'pull_count', 'banner_kind'):
        if candidate.get(key) != prior.get(key):
            raise ReobserveRequired(action, current)
    if candidate.get('effect') != EFFECTS.get(action, 'navigation'):
        raise RuntimeError('free_gacha_action_effect_changed')
    point = candidate.get('point')
    if point is not None:
        if (FORBIDDEN_TOP_RIGHT[0] <= point[0] <= FORBIDDEN_TOP_RIGHT[2]
                and FORBIDDEN_TOP_RIGHT[1] <= point[1] <= FORBIDDEN_TOP_RIGHT[3]):
            raise RuntimeError('free_gacha_forbidden_region')
    if action == 'open_free_pull':
        scope = (options or {}).get('scope', 'auto')
        if scope not in SCOPES:
            raise RuntimeError('free_gacha_options_invalid')
        if scope in {'support', 'uma'} and candidate.get('banner_kind') != scope:
            raise RuntimeError('free_gacha_scope_mismatch')
        if candidate.get('pull_count') not in {1, 10}:
            raise RuntimeError('free_gacha_pull_count_invalid')
    if action == 'confirm_free_pull':
        selected = state.get('selected_pull') or {}
        pending = state.get('pending') or {}
        if current.get('verified_free_confirm') is not True or current.get('cost_detected') is not False:
            raise RuntimeError('free_gacha_confirm_not_free')
        if not selected or selected.get('pull_count') not in {1, 10}:
            raise RuntimeError('free_gacha_selection_not_bound')
        if pending.get('action_id') != 'confirm_free_pull' or pending.get('status') != 'intent':
            raise RuntimeError('free_gacha_transaction_not_reserved')
    if action == 'advance_draw':
        pending = state.get('pending') or {}
        if pending.get('action_id') != 'confirm_free_pull' or pending.get('status') not in {'submitted', 'uncertain'}:
            raise RuntimeError('free_gacha_settlement_without_pending_pull')
    return candidate


def _extract_tokens(rows):
    return [
        dict(
            text=text,
            confidence=float(conf),
            bbox=[
                int(min(p[0] for p in box)),
                int(min(p[1] for p in box)),
                int(max(p[0] for p in box)),
                int(max(p[1] for p in box)),
            ],
        )
        for box, text, conf in (rows or [])
    ]


class FreeGachaDevice(SupportDevice):
    def _roi_tokens(self, image: np.ndarray, boxes: tuple[tuple[int, int, int, int], ...]) -> list[dict]:
        tokens: list[dict] = []
        for x0, y0, x1, y1 in boxes:
            rows, _ = self.ocr(image[y0:y1, x0:x1])
            for t in _extract_tokens(rows):
                tokens.append(
                    dict(t, bbox=[x0 + t['bbox'][0], y0 + t['bbox'][1], x0 + t['bbox'][2], y0 + t['bbox'][3]])
                )
        return tokens

    def capture(self, *, fast_browse: bool = False):
        raw = self.command('-s', self.endpoint, 'exec-out', 'screencap', '-p')
        captured = time.monotonic()
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError('screenshot_invalid')
        ocr_mode = 'full'
        observed = None
        if (
            fast_browse
            and image.shape[:2] == (1280, 720)
            and _recruit_tab_selected(image)
            and _footer_bright(image)
            and _green_ratio(image, (240, 945, 695, 1085)) < 0.15
        ):
            roi_tokens = self._roi_tokens(image, ((0, 0, 220, 85), (20, 910, 700, 1105), (560, 1140, 720, 1210)))
            candidate = observe(raw, roi_tokens)
            if (
                candidate.get('page') == 'gacha_hub'
                and 'open_free_pull' not in candidate.get('actions', {})
                and candidate.get('footer_free_badge') is not None
                and not any('免费' in t['text'] for t in roi_tokens)
            ):
                observed = candidate
                ocr_mode = 'fast_roi'
        if observed is None:
            rows, _ = self.ocr(image)
            tokens = _extract_tokens(rows)
            observed = observe(raw, tokens)
            if image.shape[:2] == (1280, 720):
                # 2x upscaled crop supplements small `免费` / modal cost numerals if full-frame missed them.
                if observed.get('page') == 'gacha_hub' and 'open_free_pull' not in observed.get('actions', {}):
                    crop_box = (20, 880, 700, 1110)
                    x0, y0, x1, y1 = crop_box
                    crop = cv2.resize(image[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                    crows, _ = self.ocr(crop)
                    extra = [
                        dict(t, bbox=[x0 + t['bbox'][0] // 2, y0 + t['bbox'][1] // 2, x0 + t['bbox'][2] // 2, y0 + t['bbox'][3] // 2])
                        for t in _extract_tokens(crows)
                    ]
                    if extra:
                        observed = observe(raw, tokens + extra)
                elif observed.get('page') == 'gacha_confirm' and not observed.get('verified_free_confirm'):
                    crop_box = (40, 280, 680, 920)
                    x0, y0, x1, y1 = crop_box
                    crop = cv2.resize(image[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                    crows, _ = self.ocr(crop)
                    extra = [
                        dict(t, bbox=[x0 + t['bbox'][0] // 2, y0 + t['bbox'][1] // 2, x0 + t['bbox'][2] // 2, y0 + t['bbox'][3] // 2])
                        for t in _extract_tokens(crows)
                    ]
                    if extra:
                        observed = observe(raw, tokens + extra)
        path = self.output_dir / (str(time.time_ns()) + '.png')
        path.write_bytes(raw)
        observed.update(
            endpoint=self.endpoint,
            captured_monotonic=captured,
            screenshot_path=str(path),
            screen_size=[720, 1280],
            scale=1,
            ocr_mode=ocr_mode,
        )
        path.with_suffix('.json').write_text(json.dumps(observed, ensure_ascii=False), encoding='utf8')
        self._latest = observed
        return observed

    def _wait_banner_change_raw(self, stop, before_sig: str | None) -> bool:
        deadline = time.monotonic() + 5.0
        last_sig = None
        stable = 0
        while time.monotonic() < deadline:
            if stop.is_set():
                raise RuntimeError('operator_stop_after_submit')
            raw = self.command('-s', self.endpoint, 'exec-out', 'screencap', '-p')
            img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if img is not None and img.shape[:2] == (1280, 720):
                sig = _banner_signature(img)
                if before_sig and sig != before_sig:
                    if sig == last_sig:
                        stable += 1
                    else:
                        last_sig = sig
                        stable = 1
                    if stable >= 2:
                        return True
            if stop.wait(0.12):
                raise RuntimeError('operator_stop_after_submit')
        return False

    @action_boundary
    def step(self, action, stop, expected):
        if stop.is_set():
            raise RuntimeError('operator_stop')
        # Always run full-frame OCR before opening or confirming a pull.
        before = self.capture(fast_browse=False)
        if action not in before.get('actions', {}):
            before = await_candidate(self.capture, stop, action, before, expected['page'])
        candidate = authorize(action, before, expected, self.gacha_state, self.gacha_options)
        require_fresh_observation(before, action)
        point = candidate.get('point')
        swipe = candidate.get('swipe')
        if action == 'next_banner' and swipe is None and (self.gacha_state.get('same_banner_retries') or 0) >= 1:
            swipe = [560, 770, 160, 770]
        values = swipe if swipe is not None else point
        if (not isinstance(values, (tuple, list))
                or len(values) != (4 if swipe is not None else 2)
                or any(type(v) is not int or not 0 <= v < (720 if i % 2 == 0 else 1280) for i, v in enumerate(values))):
            raise RuntimeError('free_gacha_target_invalid')
        args = ['-s', self.endpoint, 'shell', 'input', 'swipe' if swipe is not None else 'tap', *map(str, values)]
        if swipe is not None:
            args.append(str(candidate.get('duration_ms', 320)))
        self.command(*args)
        if action == 'next_banner':
            changed = self._wait_banner_change_raw(stop, before.get('banner_signature'))
            after = self.capture(fast_browse=changed)
        elif action.startswith('pickup_slot_'):
            if stop.wait(0.45):
                raise RuntimeError('operator_stop_after_submit')
            after = self.capture(fast_browse=False)
        else:
            from core.navigation_wait import wait_transition
            after = wait_transition(self.capture, stop, before)
        path = self.output_dir / (str(time.time_ns()) + '-receipt.json')
        receipt = dict(
            action_id=action,
            performed=True,
            endpoint=self.endpoint,
            source_frame_sha256=before['frame_sha256'],
            source_screenshot_path=before['screenshot_path'],
            observation=after,
            receipt_path=str(path),
        )
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf8')
        return receipt
