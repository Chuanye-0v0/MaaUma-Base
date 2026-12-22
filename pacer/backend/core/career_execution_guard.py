"""Execution gates for career workflows. Reading and editing stay independent."""
from __future__ import annotations

import json
from pathlib import Path

PUBLIC_PURPOSES = ('direct_career', 'parent_career')
UNSUPPORTED_MESSAGE = '该方案或记录当前无法启动或续跑。请选择常规育成或历战种马。'
SCENARIO_MESSAGE = '当前只支持启动凯旋门。UAF 配置可以保存，暂不能运行。'


def reject_unsupported(message=UNSUPPORTED_MESSAGE):
    """Old settings remain readable, but cannot grant additional execution modes."""
    raise ValueError(message)


def require_mode(mode_id, *, scenario_id='larc', purpose_id=None):
    if scenario_id != 'larc':
        raise ValueError(SCENARIO_MESSAGE)
    if not isinstance(mode_id, str) or not mode_id or purpose_id is not None and purpose_id != mode_id:
        raise ValueError('育成目的与所选模式不一致，请重新选择。')
    if mode_id not in PUBLIC_PURPOSES:
        reject_unsupported()


def _calls_restart(options):
    if not isinstance(options, dict) or options.get('enabled') is not True:
        return False
    dates = options.get('custom_dates')
    return any(isinstance(row, dict) and row.get('on_fail') == 'restart'
               for row in [*options.values(), *(dates if isinstance(dates, list) else [])])


def require_career_options(options):
    """Preserve ordinary race retries and manual holds, never an automatic discard."""
    if not isinstance(options, dict):
        raise ValueError('育成设置应为参数对象。')
    if options.get('scenario_id', 'larc') != 'larc':
        raise ValueError(SCENARIO_MESSAGE)
    if 'purpose_id' in options or 'mode_id' in options:
        purpose = options.get('purpose_id', options.get('mode_id'))
        if 'mode_id' in options and purpose != options['mode_id']:
            raise ValueError('育成目的与所选模式不一致，请重新选择。')
        if purpose not in PUBLIC_PURPOSES:
            reject_unsupported()
    if (any(options.get(key) for key in ('cut', 'ss_sieve', 'ace_cycle', 'screening', 'restart'))
            or _calls_restart(options.get('continuation'))):
        reject_unsupported()
    prefs = options.get('event_preferences')
    mei = prefs.get('mei_unlock_policy') if isinstance(prefs, dict) else None
    if isinstance(mei, dict) and mei.get('mode') == 'gamble_when_low':
        reject_unsupported('当前版本不支持黄帽解锁失败后弃养重开。请在事件偏好关闭黄帽解锁赌法后再启动。')


def require_document(document):
    """Check both the declared purpose and the actual execution graph."""
    if not isinstance(document, dict):
        raise ValueError('请先选择育成工作流。')
    if document.get('scenario_id', 'larc') != 'larc':
        raise ValueError(SCENARIO_MESSAGE)
    purpose = document.get('purpose_id', document.get('mode_id', document.get('id')))
    if 'mode_id' in document and purpose != document['mode_id']:
        raise ValueError('育成目的与所选模式不一致，请重新选择。')
    if (purpose not in PUBLIC_PURPOSES or document.get('id') != purpose
            or document.get('template_id') != 'direct_career'
            or any(document.get(k) for k in ('cut', 'restart', 'screening', 'ss_sieve', 'ace_cycle'))):
        return reject_unsupported()
    graph = document.get('run_graph') or {}
    nodes = graph.get('nodes') if isinstance(graph, dict) else None
    if (not isinstance(nodes, list) or len(nodes) != 3
            or any(not isinstance(n, dict) or n.get('kind') not in ('entry', 'career', 'finish')
                   or any(key in n for key in ('screening', 'ss_sieve', 'ace_cycle', 'cut', 'restart'))
                   for n in nodes)
            or {n['kind'] for n in nodes} != {'entry', 'career', 'finish'}):
        return reject_unsupported()
    # Legacy direct documents can contain settings for other purposes. Only
    # the career node's bound policy executes in this ordinary two-edge graph.
    career = next(n for n in nodes if n['kind'] == 'career')
    policies = document.get('policies')
    key = career.get('policy', 'default')
    slot = policies.get(key) if isinstance(policies, dict) and isinstance(key, str) else None
    if not isinstance(slot, dict):
        raise ValueError('工作流缺少所选育成策略。')
    options = slot.get('career_options', {})
    # Both ordinary dispatch and bound WorkflowState.direct_continuation
    # turn legacy monitor failures into pauses. Validate that effective policy
    # without rewriting the old document or granting a restart to raw CLI runs.
    if isinstance(options, dict) and _calls_restart(options.get('continuation')):
        from core.auto_trainer.larc_continuation import enforce_pause_only
        options = dict(options, continuation=enforce_pause_only(options['continuation']))
    require_career_options(options)


def _read(path):
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise ValueError('无法读取原局的育成模式，请检查运行记录。') from exc
    if not isinstance(value, dict):
        raise ValueError('原局育成模式记录无效。')
    return value


def require_run(run_root):
    """Validate a frozen owner before callbacks, new attempts or live input."""
    if run_root is None:
        return
    root = Path(run_root).resolve()
    session = root / 'session'
    path = session / 'career_workflow.json'
    if path.is_file():
        require_document(_read(path))
    goal = _read(root / 'goal.json')
    if goal.get('scenario', 'larc') != 'larc' or goal.get('scenario_id', 'larc') != 'larc':
        raise ValueError(SCENARIO_MESSAGE)
    require_career_options(goal)
    require_career_options(_read(session / 'umaa_panel_options.json'))
    marker = _read(session / 'pacer_center_run.json')
    if (root.parent.name == 'attempts' or root.name.startswith('cut_pacer_')
            or (root / 'cut_farming.json').is_file() or (session / 'ace_cycle_binding.json').is_file()
            or 'cut_origin' in marker or marker.get('mode') == 'cut'
            or _calls_restart(_read(session / 'larc_continuation_options.json').get('config'))):
        reject_unsupported()
    # An ordinary multi-career batch binds a child to a sibling owner. Its
    # frozen document also governs the handoff, even before the runner loads.
    linked = _read(session / 'career_workflow_context.json').get('state_root')
    if linked:
        owner = Path(linked).resolve()
        if owner != root and owner.parent == root.parent:
            require_document(_read(owner / 'session/career_workflow.json'))


def check_resume_view(document, root, run_root):
    """Resume and startup must agree on which saved workflows are supported."""
    require_document(document)
    require_run(root)
    if run_root != root:
        require_run(run_root)
