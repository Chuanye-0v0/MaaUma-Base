"""Local stop-report evidence. Only explicit job/round references, never a screen grab."""
from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from core.task_failure_frame import MAX_JPEG, MAX_RAW, jpeg
from desktop.product_updates import UpdateError, contained, read_json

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


# The public application and Pacer use different package roots. Only these
# public selectors have a display name; never use a plan title or model path.
_STRATEGIES = {
    'uaf.n1l.reserve': ('regular', '战马 N1'),
    'uaf.r5.reserve': ('regular', '战马 R5'),
    'uaf.r3.reserve': ('regular', '战马 R3 · Reserve'),
    'uaf.r3.vote': ('regular', '战马 R3 · Vote'),
    'uaf.w2.regular': ('regular', '战马 W2'),
    'uaf.n1p0.gauge_ue': ('parent', '历战种马 N1'),
    'uaf.r65.gauge_ue': ('parent', '历战种马 R6.5'),
    'uaf.r61.gauge_ue': ('parent', '历战种马 R6.1'),
    'uaf.r6.gauge_ue': ('parent', '历战种马 R6'),
    'uaf.r5.gauge_ue': ('parent', '历战种马 R5'),
    'uaf.r5.gauge_ue_1link': ('parent', '单链接种马 R5-L'),
    'uaf.r3.gauge_ue': ('parent', '历战种马 R3 · GaugeUE'),
    'uaf.r3.gauge_safe': ('parent', '历战种马 R3 · GaugeSafe'),
    'uaf.r3.gauge': ('parent', '历战种马 R3 · Gauge'),
    'uaf.w2.parent': ('parent', '历战种马 W2'),
}
_TABS = {'speed': '速度', 'stamina': '耐力', 'power': '力量', 'guts': '毅力', 'wisdom': '智力'}
_COLORS = {'blue': '蓝', 'red': '红', 'yellow': '黄', 'all': '全部'}
_MOVES = {'rest': '休息', 'ryoka_outing': '凉花外出', 'outing': '外出', 'infirmary': '保健室',
          'race:goal': '目标赛', 'race': '参赛'}
_INPUTS = {
    'train-menu': '打开训练', 'train-menu-retry': '重新打开训练', 'leave-train': '退出训练',
    'discipline-details': '查看竞技等级', 'consult-open': '打开商量', 'consult-review': '核对转色',
    'consult-confirm': '确认转色', 'consult-result': '查看商量结果', 'outing-menu': '打开外出',
    'open-race': '打开赛事', 'select-planned': '选择计划赛事', 'review-race': '核对参赛',
    'confirm-race': '确认参赛', 'view-race-result': '查看比赛结果', 'show-rank': '查看名次',
    'rank-next': '继续比赛结算', 'result-next': '翻页查看赛果', 'goal-continue': '继续目标流程',
    'compete-meet': '参加大会', 'final-meet': '进入决赛', 'meet-overview': '查看大会总览',
    'event-effects': '查看选项效果', 'mid-skill-open': '打开中途学技',
    'parent-ue-show-stats': '查看终局属性', 'open-finish-confirm': '核对养成结束',
    'rating-next': '离开评级页', 'confirm-initial-factor': '核对原因子',
    'support_open_friend': '打开好友协助卡', 'support_select_friend': '选择好友协助卡',
    'confirm-career': '确认开局', 'continue-career': '继续养成', 'inherit': '继承',
}
_FORMS = {'preview': '预览', 'choose': '选择', 'execute': '执行'}
_EVENTS = {
    'decision': '回合决策', 'submitted': '提交动作', 'settled': '回合结算', 'event': '事件选择', 'entered': '接管育成',
    'deck': '核对卡组', 'training-verified': '确认训练', 'training-restricted': '训练项目受限',
    'meet-result': '大会结果', 'evolution-page': '技能进化', 'scenario-evolution-page': '剧本进化',
    'goal-variant': '核对目标赛程', 'tap': '点击', 'swipe': '滑动', 'race-start': '进入赛事',
    'race-retry': '比赛重试', 'fan-race': '补粉丝赛事', 'placement-race': '补目标名次赛事',
    'finish-start': '开始收尾', 'skill-session': '开始终局学技', 'skill-batch': '核对技能点',
    'skill-block': '终局学技暂停', 'skill-done': '终局学技完成', 'mid-open': '开始中途学技',
    'mid-done': '中途学技完成', 'factor-hold': '因子处理暂停', 'factor-done': '因子处理完成',
    'last-bet-review': '评估末练冒险', 'last-bet-cancel': '取消末练冒险',
    'parent-ue-panel': '读取终局属性', 'stall-restart': '重启游戏', 'stall-resumed': '恢复育成',
}


def _round_file(root, prefix, filename):
    # Snapshots are optional for legacy rounds. Never fall back to a sibling or
    # to the first round's plan, and bound even an oversized or damaged file.
    try:
        path = contained(root, prefix + '/' + filename)
        if path.is_file():
            with path.open('rb') as stream:
                raw = stream.read(256 * 1024 + 1)
            if len(raw) <= 256 * 1024:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    return obj
    except (OSError, ValueError, RecursionError, UpdateError):
        pass
    return {}


def _turn(value):
    return value + 1 if type(value) is int and 0 <= value < 78 else None


def _move(value):
    if not isinstance(value, str):
        return ''
    if value in _MOVES:
        return _MOVES[value]
    if value in _TABS:  # Legacy decision labels.
        return f'{_TABS[value]}训练（{value}）'
    match = re.fullmatch(r'(?:(?:consult:(blue|red|yellow|all):(blue|red|yellow))\+)?train:([0-4])', value)
    if match:
        start, end, slot = match.groups()
        label = tuple(_TABS.values())[int(slot)] + '训练'
        return f'商量（{_COLORS[start]}转{_COLORS[end]}）后{label}' if start else label
    if value.startswith('race:'):
        return '参赛'
    return ''


def _step(kind, ev):
    if kind == 'input':
        purpose = ev.get('purpose')
        if not isinstance(purpose, str):
            return ''
        if purpose in _INPUTS:
            return _INPUTS[purpose]
        prefix, _, target = purpose.partition('-')
        if prefix in _FORMS and target in _TABS:
            return _FORMS[prefix] + _TABS[target] + '训练'
        if prefix == 'convert' and target in _COLORS:
            return '调整商量颜色（' + _COLORS[target] + '）'
        return _MOVES.get(purpose, '')
    base = _EVENTS.get(kind, '')
    if kind in ('decision', 'submitted', 'settled'):
        label = _move(ev.get('chosen' if kind == 'decision' else 'action'))
        return base + ' · ' + label if label else base
    if kind == 'event' and type(ev.get('chosen')) is int and 1 <= ev['chosen'] <= 5:
        return f"事件选择 · 第 {ev['chosen']} 项"
    if kind == 'training-verified' and type(ev.get('slot')) is int and 0 <= ev['slot'] < 5:
        return '确认训练 · ' + tuple(_TABS.values())[ev['slot']]
    if kind == 'skill-retry':
        if ev.get('code') == 'multi_review_target_missing':
            return '同页技能未全部核实，重新扫表'
        if ev.get('code') == 'prepare_failed':
            return '技能列表未扫全，重新扫表'
        return '技能勾选未确认，重新扫表'
    if kind == 'skill-batch' and isinstance(ev.get('batch'), str):
        match = re.fullmatch(r'batch_([0-9]{3})', ev['batch'])
        if match and int(match[1]):
            return f'第 {int(match[1])} 批核对技能点'
    return base


def _context(root, run, number, last_turn, failure):
    prefix = _uaf_prefix(run, number)
    state = _round_file(root, prefix, 'state.json')
    plan = _round_file(root, prefix, 'plan.json')
    policy = _round_file(root, prefix, 'policy.json')
    # Older snapshots have no explicit binding. Reject contradictory identity
    # when it exists instead of decorating the pause with a different round.
    endpoint = '127.0.0.1:' + run.split('-')[0]
    owner = prefix.rsplit('/', 1)[-1]
    if (state.get('scenario', 'uaf') != 'uaf'
            or plan.get('schema', 'maauma.uaf.plan.v1') != 'maauma.uaf.plan.v1'
            or any(v.get('run_session_id', owner) != owner or v.get('endpoint', endpoint) != endpoint
                   for v in (state, plan, policy))):
        state, plan, policy = {}, {}, {}
    ids = [v['strategy_id'] for v in (state, policy, plan) if 'strategy_id' in v]
    result = {}
    if ids and isinstance(ids[0], str) and all(i == ids[0] for i in ids):
        entry = _STRATEGIES.get(ids[0])
        if entry and plan.get('mode', entry[0]) == entry[0] and policy.get('branch', entry[0]) == entry[0]:
            result['strategy'] = entry[1]
    turn = _turn(state.get('turn'))
    if turn and (turn != 1 or state.get('entered') is not False):
        result['turn'] = turn
    elif last_turn:
        result['last_turn'] = last_turn
    # A decision may have succeeded. Report only a concrete failed step or
    # an outstanding stage recorded by this round, never guess from its title.
    if not failure and state.get('done') is not True:
        race = state.get('race')
        if state.get('factor_worker') is True:
            failure = '因子选择'
        elif state.get('skills_started') is True and not state.get('skills_done'):
            failure = '终局学技'
        elif isinstance(state.get('mid_pending'), dict) and turn and _turn(state['mid_pending'].get('turn')) == turn:
            failure = '中途学技'
        elif isinstance(race, dict) and turn and _turn(race.get('turn')) == turn:
            phase = race.get('phase')
            if isinstance(phase, str):
                failure = {'menu': '赛事选择', 'ready': '参赛确认', 'submitted': '比赛进行',
                           'ranked': '比赛结算', 'result': '比赛结算'}.get(phase)
    if failure:
        result['stage'] = failure
    return result


_SAFE_SEL_CODES = frozenset({
    'current_skill_points_drift', 'fresh_page_capture_failed', 'frame_sha_replayed',
    'frame_sha_invalid', 'fresh_page_required', 'planned_row_identity_mismatch',
    'planned_row_price_mismatch', 'planned_row_discount_mismatch', 'planned_row_not_selectable',
    'selected_group_economics_mismatch', 'selected_row_state_mismatch', 'skill_page_mismatch',
    'page_swipe_failed', 'planned_plus_tap_failed', 'top_page_unverified',
    'bottom_page_unverified', 'batch_plan_empty', 'unknown',
})
_SAFE_SEL_STAGES = frozenset({
    'capture', 'page_base_check', 'pre_tap_row_check', 'post_tap_verify',
    'post_tap_capture', 'selection_unverified', 'page_verified', 'unknown',
})
_SAFE_SEL_UNDO = frozenset({'undone_pt_unchanged', 'unverified'})
_SAFE_SEL_DETAILS = {
    'planned_row_identity_mismatch': ('target_row_missing', 'target_row_ambiguous'),
    'fresh_page_capture_failed': ('multi_review_target_missing', 'partial_target_not_fully_revealed'),
}

# Legacy skill-block traces contain nested exceptions. Only expose exact
# stage/code pairs, never the exception text or a suffix such as a skill ID.
_WORKER_FAILURES = {
    'race_skill_confirmation_not_opened': _SAFE_SEL_CODES - {'unknown'},
    'race_skill_prepare_failed': {
        'skill_list_top_unknown', 'skill_rewind_unknown_budget_exhausted',
        'skill_rewind_limit_reached', 'skill_rewind_action_missing',
        'skill_capture_observation_invalid', 'skill_screenshot_path_missing',
        'skill_frame_sha256_invalid', 'skill_frame_sha256_mismatch', 'skill_evidence_copy_unverified',
        'skill_planner_execution_scope_invalid', 'optimizer_state_limit_exceeded',
        'skill_planner_failed', 'skill_capture_repeated_frame', 'skill_list_bottom_unknown',
        'skill_scroll_overlap_not_verified', 'skill_scroll_boundary_unverified',
        'skill_points_changed_during_rewind', 'skill_scroll_fresh_observation_missing',
        'skill_capture_limit_reached', 'skill_forward_unknown_budget_exhausted',
        'skill_scroll_action_missing', 'skills_page_required', 'skill_capture_timing_missing',
        'skill_screenshot_missing', 'skill_catalog_files_missing', 'skill_planner_ocr_runtime_unavailable',
        'skill_points_unknown', 'skill_catalog_unknown', 'skill_planner_blocked',
        'selected_skill_identity_unconfirmed', 'skill_planner_artifacts_missing',
    },
    'race_skill_preference_failed': {
        'optimizer_state_limit_exceeded', 'missing_report', 'missing_plan_paths',
        'skill_planner_blocked', 'selected_skill_identity_unconfirmed', 'skill_planner_failed',
    },
    'race_skill_plan_invalid': {
        'inventory_invalid', 'schema_version_mismatch', 'inventory_sha_mismatch',
        'decision_source_invalid', 'currency_scope_mismatch', 'plan_capture_timing_mismatch',
        'dry_run_execution_flag_invalid', 'plan_sha_invalid', 'plan_sha_mismatch', 'plan_not_canonical',
        'plan_actions_invalid', 'action_id_not_allowed', 'plan_item_invalid', 'plan_item_cost_invalid',
        'plan_economics_inconsistent', 'page_groups_incomplete', 'reverse_scroll_shifts_invalid',
        'reverse_page_groups_invalid', 'resource_checks_invalid',
    },
    'skill_scroll': {'skill_bottom_settlement_unverified', 'skill_scroll_unverified_after_adb_255',
                     'skill_scroll_profile_mismatch', 'skill_rewind_profile_mismatch'},
    'skill_capture': {'skill_cart_frame_unreadable', 'screenshot_invalid', 'connection_wait_timeout'},
    'skill_process': {'worker_timeout', 'worker_incomplete', 'worker_missing_report',
                      'worker_startup_stalled', 'transport_error', 'transport_timeout'},
    'unconfirmed_cart_reset_failed': {'reset_control_missing', 'reset_unverified'},
    'race_skill_learning_failed': {
        'selection_outside_skill_batch', 'selection_artifacts_invalid', 'selection_ledger_artifacts_missing',
        'confirmation_capture_invalid', 'confirmation_frame_unreadable', 'confirmation_modal_unrecognized',
        'final_issuer_not_ready', 'final_issuer_single_purchase_unsupported', 'final_confirmation_not_verified',
        'success_close_not_verified', 'return_after_learning_not_verified',
    },
    'terminal_skill_worker_failed': {
        'terminal_identity_unverified', 'skill_entry_not_verified', 'race_skill_plan_points_or_count_invalid',
        'terminal_return_page_not_settled', 'empty_plan_return_points_changed', 'learning_return_points_missing',
        'return_proof_missing_or_outside_batch', 'unconfirmed_retry_terminal_changed',
        'arc_target_plan_outside_user_list', 'arc_target_plan_outside_qualified_inventory',
        'arc_target_plan_spends_reserved_points', 'arc_target_groundwork_sources_missing',
    },
}
_WORKER_STEPS = frozenset({'scan', 'plan', 'validate', 'select', 'reset', 'confirm', 'return'})
_WORKER_GENERIC_CODES = frozenset({'worker_error', 'transport_error', 'transport_timeout', 'io_error'})
_PLANNER_DETAILS = frozenset({
    'planner_observation_available_skills_invalid', 'harvest_planner_allowed_skill_ids_invalid',
    'harvest_style_candidates_invalid', 'harvest_style_comparison_incomplete',
    'prior_owned_skill_ids_invalid', 'source_report_output_conflict', 'source_report_schema_invalid',
    'source_report_observation_invalid', 'source_report_capture_binding_invalid',
    'build_context_invalid', 'harvest_reverse_overlap_unverified', 'planner_value_error_unclassified',
})
_WORKER_DETAILS = {
    ('race_skill_prepare_failed', 'skill_planner_failed'): _PLANNER_DETAILS,
    ('race_skill_preference_failed', 'skill_planner_failed'): _PLANNER_DETAILS,
    ('race_skill_plan_invalid', 'inventory_invalid'): frozenset({
        'schema_version_mismatch', 'currency_scope_mismatch', 'capture_timing_binding_mismatch',
        'packet_sha_invalid', 'packet_sha_mismatch', 'packet_not_canonical',
        'current_skill_points_invalid', 'candidate_set_invalid', 'allowed_action_ids_mismatch',
        'resource_checks_invalid',
    }),
    **{('race_skill_confirmation_not_opened', code): values
       for code, values in _SAFE_SEL_DETAILS.items()},
}


def _skill_block_diag(reason, batch, step=None, detail_code=None):
    parent = 'terminal_skill_stopped:ValueError:'
    prefix = parent + 'terminal_skill_worker_failed:'
    if not isinstance(reason, str) or not reason.startswith(parent):
        return None
    def safe(stage, code):
        if not isinstance(stage, str) or stage not in _WORKER_FAILURES and stage not in _WORKER_STEPS:
            return None
        return _clean_selection_diag(dict(stage=stage, code=code, batch=batch, detail_code=detail_code))
    if reason == parent + 'terminal_skill_worker_timeout':
        return safe('skill_process', 'worker_timeout')
    if re.fullmatch(r'terminal_skill_worker_missing_report:rc=-?\d+:stalled=(True|False)', reason[len(parent):]):
        return safe('skill_process', 'worker_startup_stalled' if reason.endswith('True') else 'worker_missing_report')
    if not reason.startswith(prefix):
        return None
    error = reason[len(prefix):]
    if error == 'in_progress':
        return safe('skill_process', 'worker_incomplete')
    kind, _, detail = error.partition(':')
    if kind == 'RuntimeError':
        for stage in ('skill_scroll', 'skill_capture'):
            if detail in _WORKER_FAILURES[stage]:
                return safe(stage, detail)
    if kind in ('CalledProcessError', 'TimeoutExpired'):
        return safe(step if isinstance(step, str) and step in _WORKER_STEPS else 'skill_process',
                    'transport_timeout' if kind == 'TimeoutExpired' else 'transport_error')
    if kind != 'ValueError':
        return safe(step, 'io_error' if kind in ('OSError', 'PermissionError', 'FileNotFoundError')
                    else 'worker_error')
    stage, _, detail = detail.partition(':')
    if stage in _WORKER_FAILURES['terminal_skill_worker_failed']:
        stage, code = 'terminal_skill_worker_failed', stage
    else:
        code, _, suffix = detail.partition(':')
        if stage == 'race_skill_plan_invalid' and code == 'inventory_invalid':
            detail_code = suffix.partition(':')[0]
    if stage in _WORKER_FAILURES and code in _WORKER_FAILURES[stage]:
        return safe(stage, code)
    return safe(step, 'worker_error')


def _clean_selection_diag(ev):
    out = {}
    stage, code, batch = ev.get('stage'), ev.get('code'), ev.get('batch')
    if isinstance(stage, str) and (stage in _WORKER_FAILURES or stage in _WORKER_STEPS):
        allowed = _WORKER_FAILURES.get(stage, _WORKER_GENERIC_CODES)
        if (isinstance(code, str) and code in allowed
                and isinstance(batch, str) and re.fullmatch(r'batch_[0-9]{3,4}', batch) and int(batch[6:])):
            out = dict(stage=stage, code=code, batch=batch)
            detail = ev.get('detail_code')
            if isinstance(detail, str) and detail in _WORKER_DETAILS.get((stage, code), ()):
                out['detail_code'] = detail
            return out
        return None
    if ev.get('code') in _SAFE_SEL_CODES:
        out['code'] = ev['code']
    if ev.get('stage') in _SAFE_SEL_STAGES:
        out['stage'] = ev['stage']
    if ev.get('error_detail') in _SAFE_SEL_DETAILS.get(out.get('code'), ()):
        out['error_detail'] = ev['error_detail']
    batch = ev.get('batch')
    if isinstance(batch, str) and re.fullmatch(r'batch_\d{3,4}', batch):
        out['batch'] = batch
    if ev.get('undo_status') in _SAFE_SEL_UNDO:
        out['undo_status'] = ev['undo_status']
    name = ev.get('skill_name')
    if (isinstance(name, str) and 1 <= len(name) <= 40
            and not name.startswith('cn-db:')
            and not any(c in name for c in ('\r', '\n', '\t', '/', '\\', ':'))
            and not re.search(r'[0-9]{5,}|127\.0\.0\.1|https?://|[0-9a-fA-F]{8}-', name)):
        out['skill_name'] = name
    for k in ('expected_pt', 'observed_pt', 'retry_count', 'excluded_count'):
        v = ev.get(k)
        if type(v) is int and 0 <= v <= 999999:
            out[k] = v
    # Older logs could carry a previous row's settled Pt into a later failure.
    if out.get('code', '').startswith('planned_row_'):
        if out.get('stage') == 'page_base_check':
            out['stage'] = 'pre_tap_row_check'
        out.pop('expected_pt', None)
        out.pop('observed_pt', None)
    return out or None


def uaf_failure(root, run, number, expected_at):
    stop, lines, digest = _trace(root, run, number)
    stamp = datetime.strptime(stop["at"], "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    if stamp != expected_at:
        raise ValueError("stop_changed")
    actions = []
    last_turn = failure = selection_diag = batch = worker_block = None
    for line in lines:
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(ev, dict) or not isinstance(ev.get('kind'), str):
            continue
        kind = ev['kind']
        if kind in ('pause', 'return', 'career-start', 'career-complete', 'run'):
            actions.clear()
            last_turn = failure = selection_diag = batch = worker_block = None
            continue
        if kind in ('skill-session', 'skill-batch', 'skill-done', 'skill-retry'):
            selection_diag = worker_block = None
            batch = ev.get('batch') if kind == 'skill-batch' else None
        if kind == 'skill-block':
            worker_block = ev
        if kind == 'skill-selection-diag':
            selection_diag = _clean_selection_diag(ev)
            continue
        label = _step(kind, ev)
        if not label:
            continue
        turn = _turn(ev.get('turn'))
        if turn:
            last_turn = turn
            label = f'第 {turn} 回合 · {label}'
        failure = {'skill-block': '终局学技', 'factor-hold': '因子选择'}.get(kind)
        if not actions or actions[-1] != label:
            actions.append(label)
    info = dict(run=run, round=number, trace_sha256=digest, at=stamp)
    info.update(_context(root, run, number, last_turn, failure))
    if failure == '终局学技' and worker_block:
        current = _skill_block_diag(worker_block.get('reason'), batch, worker_block.get('failed_step'),
                                   worker_block.get('failed_detail_code'))
        if current or stop.get('message') == '共用学技暂未完成，已保留现场和购买回执':
            selection_diag = current
    if isinstance(selection_diag, dict) and selection_diag:
        info['selection_diag'] = selection_diag
    # Only the current pause can identify these read failures. An earlier
    # consultation may be complete even when a later training action fails.
    reason = stop.get('message')
    if not info.get('stage') and isinstance(reason, str):
        if reason.startswith('商量已发送，'):
            info['stage'] = '商量结果核对'
        elif reason.startswith(('未确认竞技详情已打开', '竞技详情尚未读全')):
            info['stage'] = '竞技详情'
    return info, reason, actions[-8:]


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
