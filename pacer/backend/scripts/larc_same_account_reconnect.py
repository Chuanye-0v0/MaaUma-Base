"""Bounded same-account navigation back to the existing career, never a start."""
from pathlib import Path
import hashlib
import json
import math
import time
import cv2
import numpy as np

from core.auto_trainer.safe_advance import SafeAdvancePlanner, SafeAdvanceExecutor, ADVANCE_CONFIRM_TOKEN
from core.native_capture_adb import adb_for_capture
from core.auto_trainer.frame_safety import FrameSafetyAnalyzer
from core.auto_trainer.global_home_layout import (
    global_home_portal_point, has_blocking_home_overlay, home_layout_anchors,
)
from core.auto_trainer.transition_wait import connecting_overlay_visible
from core.frame_io import io_path, read_image_with_retry
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json


NAVIGATION = frozenset({"return_title_from_connection_conflict", "tap_title_start",
    "enter_training_from_home", "continue_training_modal", "skip_received_login_reward",
    "close_announcement", "close_exchange_points_expiry", "dismiss_global_home_greeting",
    "close_training_pass_reset", "close_pass_renewal_popup"})
NAVIGATION = NAVIGATION | {"accept_authorized_bilibili_sdk_terms"}
CAREER_READY = frozenset({"ready_main_menu", "ready_training_menu", "ready_larc_ss_preview",
    "race_day_main_menu",
    "event_choice", "skill_acquisition_handoff", "career_end_confirmation",
    "enable_shorten_settings_skip_toggle", "select_shorten_all_events",
    "uncheck_do_not_shorten_unread", "confirm_shorten_all_events",
    "skip_bottom_dialogue", "advance_dialogue", "enable_bottom_skip_toggle"})

HOME_RESOURCE_LABELS = frozenset({"TP", "RP", "招募", "商店"})
HOME_TRANSITION_WAITS = frozenset({"reconnect_home_fade_wait", "reconnect_home_continue_wait",
                                  "reconnect_home_modal_wait"})


def _existing_career_date_visible(text):
    return (any(term in text for term in ("初级", "经典级", "高级"))
            and any(term in text for term in ("出道前", "月", "远征")))


def _verified_home_surface(image, text, resource_terms):
    """Passive home labels are not payment evidence when the home itself is visible.

    This predicate grants no input, including on an incomplete home. Keep
    transaction/login text and foreground modals outside the waiting scope.
    """
    if not text or not set(resource_terms).issubset(HOME_RESOURCE_LABELS):
        return False
    compact = "".join(text.split())
    if (SafeAdvancePlanner._is_account_login_conflict_text(compact)
            or any(term in compact for term in (
                "购买", "购入", "消耗", "消费", "支付", "充值", "付费", "宝石", "萝卜", "闹钟",
                "花费", "取消", "确定", "确认", "余额不足", "恢复TP", "恢复RP", "使用TP", "使用RP", "连接已断开", "返回标题",
                "选择账号", "更换账号", "输入密码", "手机号登录", "验证码"))):
        return False
    anchors = home_layout_anchors(image)
    # The navigation/HUD may render before the portal or partially fade in.
    # Do not use the OCR labels alone to establish a home scene.
    footer = all(label in compact for label in ("主页", "强化编成", "剧情"))
    return bool((all(anchors) or (anchors[1] and anchors[2] and footer))
                and not has_blocking_home_overlay(image))


def received_login_reward_skip(decision):
    text = str(decision.get("evidence", {}).get("screen_text", {}).get("normalized_text", ""))
    compact = "".join(text.split())
    return bool(decision.get("action") == "tap"
        and decision.get("reason") == "skip_received_login_reward"
        and decision.get("tap", {}).get("coordinate_name") == "safe_advance.bottom_right_skip"
        and SafeAdvancePlanner._has_received_login_reward_text(compact)
        and not SafeAdvancePlanner._is_account_login_conflict_text(compact)
        and not any(term in compact for term in ("选择账号", "更换账号", "输入密码", "手机号登录", "验证码")))


def bilibili_sdk_terms_point(image, text):
    compact = ''.join(str(text).split())
    if ('用户协议与隐私政策' not in compact
            or not any(provider in compact.lower() for provider in ('bilibili','哔哩哔哩'))
            or '同意' not in compact or image is None or image.shape[1]>=image.shape[0]):
        return None
    height,width=image.shape[:2]
    hsv=cv2.cvtColor(cv2.resize(image,(720,1280)),cv2.COLOR_BGR2HSV)
    body=hsv[210:950,85:635];button=hsv[1008:1048,390:540]
    white=(body[:,:,1]<35)&(body[:,:,2]>200)
    blue=(button[:,:,0]>=85)&(button[:,:,0]<=110)&(button[:,:,1]>90)&(button[:,:,2]>150)
    if float(white.mean())<.65 or float(blue.mean())<.70:return None
    return round(468*width/720),round(1028*height/1280)


class ReconnectPlanner(SafeAdvancePlanner):
    def __init__(self, *, require_existing_career=False, allow_bilibili_sdk_terms=False):
        super().__init__()
        self.require_existing_career = require_existing_career
        self.allow_bilibili_sdk_terms = allow_bilibili_sdk_terms
        self.return_submitted = False
        self.title_start_submitted = False
        self.submitted_navigation = set()
        self.submitted_reward_frames = set()
        self.submitted_reward_texts = set()

    @staticmethod
    def reward_text(decision):
        return "".join(str(decision.get("evidence", {}).get("screen_text", {}).get("normalized_text", "")).split())

    def record_reward_skip(self, decision, source_sha256):
        self.submitted_reward_frames.add(source_sha256)
        self.submitted_reward_texts.add(self.reward_text(decision))

    def plan(self, image_path, **kwargs):
        decision = super().plan(image_path, **kwargs)
        text = str(decision.get("evidence", {}).get("screen_text", {}).get("normalized_text", ""))
        if self._is_account_login_conflict_text(text) or decision.get("reason") == "account_login_conflict":
            return self._stop("account_login_conflict", evidence=decision.get("evidence", {}))
        if any(term in text for term in ("选择账号", "更换账号", "输入密码", "手机号登录", "验证码")):
            return self._stop("reconnect_manual_account_login_required", evidence=decision.get("evidence", {}))
        image = read_image_with_retry(image_path)
        terms = set(decision.get("evidence", {}).get("screen_text", {}).get("resource_terms", ()))
        continued = "continue_training_modal" in self.submitted_navigation
        entered = "enter_training_from_home" in self.submitted_navigation
        after_title = self.require_existing_career and self.title_start_submitted and not entered
        if ((continued or entered or after_title)
                and (decision.get("action") in {"stop", "wait"}
                     or decision.get("reason") in {"enter_training_from_home", "dismiss_global_home_greeting"})
                and _verified_home_surface(image, text, terms)):
            reason = None
            if continued:
                # The single acknowledged Continue can leave home and its
                # connecting caption visible for several further frames.
                reason = "reconnect_home_continue_wait"
            elif entered:
                # Already entered the portal; wait for its modal, not a
                # second home tap or a greeting action over that transition.
                reason = "reconnect_home_modal_wait"
            elif (connecting_overlay_visible(image) or global_home_portal_point(image) is None
                  or not _existing_career_date_visible(text)):
                reason = "reconnect_home_fade_wait"
            if reason:
                return {"action": "wait", "reason": reason, "route_state": "loading",
                        "evidence": decision.get("evidence", {})}
        if decision.get("reason") == "resource_prompt":
            # Some matured home frames still enter the generic resource
            # stop branch because OCR sees the fixed bottom 招募 label.
            # Only the explicit free portal action may use the existing
            # executor's exact same-frame home-navigation scope. Retain
            # the original risk evidence rather than dropping the OCR text.
            if (self.require_existing_career and not entered and not continued
                    and kwargs.get("allow_enter_training_from_global_home")
                    and terms and _existing_career_date_visible(text)
                    and _verified_home_surface(image, text, terms)
                    and not connecting_overlay_visible(image)):
                point = global_home_portal_point(image)
                if point is not None:
                    return self._tap_decision("enter_training_from_home", "safe_advance.home_training",
                                              point, decision.get("evidence", {}))
            return decision
        if self.allow_bilibili_sdk_terms:
            terms = bilibili_sdk_terms_point(image,text)
            if terms is not None:
                return self._tap_decision('accept_authorized_bilibili_sdk_terms',
                    'safe_advance.bilibili_sdk_terms_accept',terms,decision.get('evidence',{}))
        point = self._connection_conflict_return_title_button(image) if image is not None else None
        if point is not None:
            if self._is_account_login_conflict_text(text):
                return self._stop("account_login_conflict", evidence=decision.get("evidence", {}))
            if self.title_start_submitted:
                return self._stop("reconnect_repeated_account_conflict", evidence=decision.get("evidence", {}))
            if self.return_submitted:
                return {"action":"wait","reason":"reconnect_title_transition","route_state":"loading",
                    "evidence":decision.get("evidence", {})}
            return self._tap_decision("return_title_from_connection_conflict", "safe_advance.return_title",
                point, decision.get("evidence", {}))
        if self.title_start_submitted and '正在启动游戏' in ''.join(text.split()):
            return {'action':'wait','reason':'reconnect_cached_login_loading','route_state':'loading',
                'evidence':decision.get('evidence',{})}
        if decision.get("reason") in CAREER_READY:
            return self._stop("reconnect_existing_career_ready", evidence=decision.get("evidence", {}))
        if received_login_reward_skip(decision):
            source_sha256 = hashlib.sha256(io_path(image_path).read_bytes()).hexdigest()
            if (source_sha256 not in self.submitted_reward_frames
                    and self.reward_text(decision) not in self.submitted_reward_texts):
                return decision
            return {"action":"wait", "reason":"reconnect_navigation_transition", "route_state":"loading",
                "evidence":decision.get("evidence", {})}
        if decision.get("reason") in self.submitted_navigation and decision.get("action") == "tap":
            return {"action":"wait","reason":"reconnect_navigation_transition","route_state":"loading",
                "evidence":decision.get("evidence", {})}
        if decision.get("action") == "wait" or decision.get("reason") in NAVIGATION:
            return decision
        return self._stop("reconnect_existing_career_not_visible", evidence=decision.get("evidence", {}))


def _app_startup_wait_allowed(preview, packet, planner, *, require_existing_career,
                              wait_seconds, elapsed):
    # A fresh force-start can show the intro before title controls. Waiting
    # here is bounded and never grants an unknown page any input action.
    return bool(require_existing_career and wait_seconds > 0 and 0 <= elapsed < wait_seconds
        and not planner.title_start_submitted and not planner.submitted_navigation
        and preview.get('action') == 'stop'
        and preview.get('reason') == 'reconnect_existing_career_not_visible'
        and not packet.dangerous)


def reconnect_existing_career(ctx, output, *, executor_factory=SafeAdvanceExecutor,
        title_start_submitted=False, require_existing_career=False, allow_bilibili_sdk_terms=None,
        continue_training_submitted=False, adb=None, sleep_fn=None, clock_fn=None,
        app_startup_wait_seconds=0):
    if (type(app_startup_wait_seconds) not in {int,float}
            or not math.isfinite(app_startup_wait_seconds)
            or not 0 <= app_startup_wait_seconds <= 20):
        raise ValueError('reconnect_app_startup_wait_invalid')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {"run_session_id":ctx.run_id,"device":ctx.progress["device"],"ok":False,
        "new_career_started":False,"tp_start_submitted":False,"records":[]}
    if allow_bilibili_sdk_terms is None:
        permission=Path(ctx.root)/'session/ordinary_navigation_authorization.json'
        allowed=json.loads(permission.read_text(encoding='utf-8')) if permission.is_file() else {}
        allow_bilibili_sdk_terms=allowed.get('allow_bilibili_sdk_terms') is True
    planner = ReconnectPlanner(require_existing_career=require_existing_career,
        allow_bilibili_sdk_terms=allow_bilibili_sdk_terms)
    if title_start_submitted:
        planner.title_start_submitted = True
        planner.submitted_navigation.add("tap_title_start")
    if continue_training_submitted:
        planner.submitted_navigation.update({'enter_training_from_home', 'continue_training_modal'})
    adb = adb or adb_for_capture(ctx.port)
    sleep = sleep_fn or time.sleep
    clock = clock_fn or time.monotonic
    if not adb.connect():
        report["reason"] = "reconnect_capture_connection_failed"
        _atomic_write_json(output/"report.json",report)
        return report
    safety = getattr(ctx, "screen_reader", None) or FrameSafetyAnalyzer()
    executor = executor_factory(planner=planner, adb_factory=lambda:adb, safety_analyzer=safety)
    submitted = set()
    started = clock()
    deadline = started + 75
    # Opted-in startup waiting must not be truncated to the old 30 x .3s
    # poll count. Both the startup duration and absolute deadline stay bounded.
    max_observations = 30 + math.ceil(app_startup_wait_seconds / .3)
    for index in range(max_observations):
        path = output/f"step_{index:02d}.png"
        image = adb.screenshot(str(path))
        if image is None:
            report["reason"] = "reconnect_capture_failed"
            break
        packet = safety.analyze(path)
        report['current_source'] = str(path)
        if require_existing_career and not packet.visible_text.strip() and (image.max(axis=2)<32).mean()>.98:
            report['records'].append({'performed':False,'reason':'reconnect_startup_black_wait',
                'decision':{'action':'wait'},'source':str(path)})
            _atomic_write_json(output/'report.json',report)
            if clock()>=deadline:
                report['reason']='reconnect_timeout';break
            sleep(.3);continue
        preview = planner.plan(path, scenario="larc", visible_text=packet.visible_text,
            allow_enter_training_from_global_home=True)
        if preview.get("reason") == "global_home" and not packet.dangerous:
            preview = planner.plan(path, scenario="larc", allow_enter_training_from_global_home=True)
        if (preview.get("action") == "wait" and preview.get("reason") in HOME_TRANSITION_WAITS
                and _verified_home_surface(image, packet.visible_text, packet.resource_terms)):
            # This exact recorded frame authorizes only a read. Do not run
            # the executor's second OCR/planning pass over a fading home or
            # the already submitted Continue, and keep the raw risk packet.
            report["records"].append({"performed": False, "reason": preview["reason"],
                "decision": preview, "source": str(path), "frame_safety": packet.to_dict()})
            _atomic_write_json(output / "report.json", report)
            if clock() >= deadline:
                report["reason"] = "reconnect_timeout"; break
            sleep(.3); continue
        if preview.get("reason") in {"account_login_conflict", "reconnect_manual_account_login_required",
                                     "resource_prompt"}:
            # A real blocker must not be downgraded by the executor's own
            # subsequent text/planning pass. Home transition and the exact
            # free portal action were already considered above.
            report["reason"] = preview["reason"]
            report["records"].append({"performed": False, "reason": preview["reason"],
                "decision": preview, "source": str(path), "frame_safety": packet.to_dict()})
            _atomic_write_json(output / "report.json", report)
            break
        packet_lines = {line.strip() for line in str(packet.visible_text or "").splitlines() if line.strip()}
        if (preview.get("reason") == "reconnect_existing_career_not_visible"
                and (connecting_overlay_visible(image) or "连接中" in packet_lines)
                and not packet.dangerous
                and not planner._is_account_login_conflict_text(packet.visible_text)):
            report["records"].append({"performed": False, "reason": "reconnect_connecting_wait",
                "decision": {"action": "wait"}, "source": str(path)})
            _atomic_write_json(output / "report.json", report)
            if clock() >= deadline:
                report["reason"] = "reconnect_timeout"
                break
            sleep(.3)
            continue
        if _app_startup_wait_allowed(preview,packet,planner,
                require_existing_career=require_existing_career,
                wait_seconds=app_startup_wait_seconds,elapsed=clock()-started):
            report['records'].append({'performed':False,'reason':'reconnect_app_startup_wait',
                'decision':{'action':'wait'},'source':str(path)})
            _atomic_write_json(output/'report.json',report)
            sleep(.3)
            continue
        if (preview.get('reason') == 'reconnect_existing_career_not_visible'
                and require_existing_career and planner.title_start_submitted
                and ('enter_training_from_home' not in planner.submitted_navigation
                     or 'continue_training_modal' in planner.submitted_navigation)
                and not packet.dangerous):
            # A cached login can fade from its comic into the home greeting
            # before any home controls render. Keep this transition read-only;
            # unknown UI must never authorize login, a new start, or an input.
            report['records'].append({'performed':False,'reason':'reconnect_post_login_home_loading',
                'decision':{'action':'wait'},'source':str(path)})
            _atomic_write_json(output/'report.json',report)
            if clock() >= deadline:
                report['reason'] = 'reconnect_timeout'; break
            sleep(.3); continue
        if (preview.get('reason')=='reconnect_existing_career_not_visible'
                and 'enter_training_from_home' in planner.submitted_navigation and not packet.dangerous):
            from core.auto_trainer.larc_control_wait import modal_content_pending
            if modal_content_pending(image) or '继续养成' in ''.join(packet.visible_text.split()):
                report['records'].append({'performed':False,'reason':'reconnect_continue_modal_loading',
                    'decision':{'action':'wait'},'source':str(path)})
                _atomic_write_json(output/'report.json',report)
                if clock()>=deadline:
                    report['reason']='reconnect_timeout';break
                sleep(.3);continue
        if (preview.get('reason')=='reconnect_existing_career_not_visible'
                and 'continue_training_modal' in planner.submitted_navigation and not packet.dangerous
                and all(term in packet.visible_text for term in ('目标','体力','还剩'))):
            report['records'].append({'performed':False,'reason':'reconnect_owned_career_loading',
                'decision':{'action':'wait'},'source':str(path)})
            _atomic_write_json(output/'report.json',report)
            if clock()>=deadline:
                report['reason']='reconnect_timeout';break
            sleep(.3);continue
        enter_home = preview.get("reason") == "enter_training_from_home"
        if (enter_home and require_existing_career
                and not _existing_career_date_visible(packet.visible_text)):
            report["reason"] = "reconnect_existing_career_not_visible"
            break
        result = executor.run_once(mode="live",execute=True,confirm_token=ADVANCE_CONFIRM_TOKEN,
            scenario="larc",goal_completion_observe_only=True,screenshot_path=path, initial_frame=image,
            allow_enter_training_from_global_home=enter_home,
            expected_action_id="safe_advance.home_training" if enter_home else None,post_wait_freezes=False)
        report["records"].append(result)
        reason = result.get("reason")
        if reason == "reconnect_existing_career_ready":
            report.update(ok=True,reason=reason)
            break
        if result.get("performed") is not True:
            report["reason"] = reason
            break
        if result.get("tap_performed") or result.get("decision", {}).get("action") == "tap":
            executed = result.get("decision", {})
            if received_login_reward_skip(executed):
                frame_sha256 = result.get("frame_safety", {}).get("source_image_sha256") or packet.source_image_sha256
                planner.record_reward_skip(executed, frame_sha256)
            elif reason in submitted:
                report["reason"] = "reconnect_navigation_repeated"
                break
            submitted.add(reason)
            planner.submitted_navigation.add(reason)
            if reason == "return_title_from_connection_conflict": planner.return_submitted = True
            if reason == "tap_title_start": planner.title_start_submitted = True
        if clock() >= deadline:
            report["reason"] = "reconnect_timeout"
            break
        _atomic_write_json(output/"report.json",report)
        sleep(.3)
    else:
        report["reason"] = "reconnect_observation_limit"
    _atomic_write_json(output/"report.json",report)
    return report
