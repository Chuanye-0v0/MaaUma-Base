"""Common panel configuration slot validation helpers."""
from __future__ import annotations

from copy import deepcopy


def slot_id(value):
    if type(value) is not int or value not in (1, 2, 3):
        raise ValueError('配置编号请选择1、2或3。')
    return value


def unavailable_revision(settings):
    from core.auto_trainer.larc_strategy_versions import REVISION_POLICY_VERSIONS
    policy = settings.get('larc_policy') if isinstance(settings, dict) else None
    revision = policy.get('revision') if isinstance(policy, dict) else None
    if isinstance(revision, str) and revision and revision not in REVISION_POLICY_VERSIONS:
        return revision
    return None


def editable_slot(value, sanitize, context):
    """Validate the form around an unavailable policy, never replace the policy on display."""
    if not unavailable_revision(value):
        return sanitize(value, context)
    result = sanitize({**value, 'larc_policy': None}, context)
    result['larc_policy'] = deepcopy(value['larc_policy'])
    return result


def prepare_slot_save(settings, slots, previous, mode):
    """Copy a stored historical policy verbatim. New policies still need a registered revision."""
    from scripts.larc_panel_setup import upgrade_panel_settings
    policy = settings.get('larc_policy')
    if unavailable_revision(previous) and (policy is None or isinstance(policy, dict) and not policy.get('revision')):
        settings = {**settings, 'larc_policy': deepcopy(previous['larc_policy'])}
    if unavailable_revision(settings):
        if not any(row.get('settings', {}).get('larc_policy') == settings['larc_policy'] for row in slots.values()):
            raise ValueError('larc_policy_revision_unknown')
        return settings, None
    return upgrade_panel_settings(settings, task_mode=mode, previous=previous)


def slot_payload(rows, selected, current):
    result = dict(slots=rows, selected_id=selected, current_record=current)
    missing = []
    for row in rows:
        revision = unavailable_revision(row['settings'])
        if revision:
            row['unavailable_revision'] = revision
            missing.append(row['label'])
    if missing:
        result['metadata_warning'] = '、'.join(missing) + '使用未安装的历史策略，原配置已保留。启动前请切换到可用策略。'
    return result
