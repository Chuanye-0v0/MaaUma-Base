"""Shared per-roll requirements and task-scoped seed-cycle stop goals.

Weights rank candidates. Only explicit requirements can end a reroll early,
and a configured batch target remains authoritative across seed cycles.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
_POLICY = ContextVar('umaa_seed_policy', default=None)

# The old generated profile lets a cycle inspect the first roll and evaluate
# its stop targets. It has never represented a user's selected reroll profile.
SEED_OBSERVER_ID = 'seed-goals'


def scoring_rules(profile):
    """Only filter comparison scores. Requirements and batch goals keep their own scope."""
    if profile.get('score_scope') == 'white':
        return [rule for rule in profile['weights'] if rule['key'].startswith(('white:', 'custom:'))]
    return profile['weights']


def allows_factor_reroll(profile):
    if not profile or profile.get('id') == SEED_OBSERVER_ID:
        return False
    if profile.get('requirements'):
        return True
    for rule in scoring_rules(profile):
        start = rule['min_stars'] - 1
        scores = rule.get('scores')
        if scores is not None:
            if any(score > 0 for score in scores[start:]):
                return True
        elif rule['weight'] > 0 and any(multiplier > 0 for multiplier in profile['star_weights'][start:]):
            return True
    return False

def validate_targets(value, known_keys=None):
    if not isinstance(value, list) or not 1 <= len(value) <= 100:
        raise ValueError('请设置至少一个目标因子')
    seen, targets = (set(), [])
    for row in value:
        if not isinstance(row, dict) or set(row) != {'key', 'min_stars'} or (not isinstance(row['key'], str)) or (not row['key']) or (row['key'] in seen) or (type(row['min_stars']) is not int) or (not 1 <= row['min_stars'] <= 3) or (known_keys is not None and row['key'] not in known_keys):
            raise ValueError('目标因子或最低星级无效')
        seen.add(row['key'])
        targets.append(dict(row))
    return targets

def _factor_stars(rows):
    if not isinstance(rows, list) or not rows:
        return {}
    seen = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('key'), str) or row['key'] in seen or (type(row.get('stars')) is not int) or (not 1 <= row['stars'] <= 3):
            return {}
        seen[row['key']] = row['stars']
    return seen


def targets_met(rows, targets):
    targets = validate_targets(targets)
    seen = _factor_stars(rows)
    return all((seen.get(row['key'], 0) >= row['min_stars'] for row in targets))


def matching_profile_keys(rows, profile):
    """Return the evidence for a complete match, never a vacuous or partial hit."""
    requirements = (profile or {}).get('requirements')
    if not requirements:
        return []
    stars = _factor_stars(rows)
    matched = []
    for color in ('blue', 'pink', 'green'):
        rule = requirements.get(color)
        if not rule:
            continue
        keys = (key for key in stars if key.startswith('green:')) if color == 'green' else rule['keys']
        hit = next((key for key in keys if stars.get(key, 0) >= rule['min_stars']), None)
        if hit is None:
            return []
        matched.append(hit)
    white = requirements.get('white')
    if white:
        # The validator rejects keys shared across groups. Count at most one
        # factor per group, even when several of its alternatives are present.
        witnesses = []
        for group in white['groups']:
            hit = next((item['key'] for item in group if item['key'] not in witnesses
                        and stars.get(item['key'], 0) >= item['min_stars']), None)
            if hit is not None:
                witnesses.append(hit)
        if len(witnesses) < white['min_groups']:
            return []
        matched.extend(witnesses)
    return matched


def profile_targets_met(rows, profile):
    return bool(matching_profile_keys(rows, profile))


def factor_rank(rows, score, profile, targets=None):
    """Legacy explicit batch stop goals outrank a per-roll hit, then score."""
    return (bool(targets and targets_met(rows, targets)), profile_targets_met(rows, profile), score)


def cycle_match_keys(rows, config):
    """Only one source can authorize ending the whole cycle early."""
    targets = config['cycle']['targets']
    if targets:
        return [item['key'] for item in targets] if targets_met(rows, targets) else []
    profile = (config['harvest'].get('preset') or {}).get('factor_profile')
    return matching_profile_keys(rows, profile)


@contextmanager
def seed_policy(targets, remaining_tp):
    if remaining_tp is not None and (type(remaining_tp) is not int or remaining_tp < 0):
        raise ValueError('seed_tp_budget_invalid')
    token = _POLICY.set(dict(targets=validate_targets(targets) if targets else None, remaining_tp=remaining_tp))
    try:
        yield
    finally:
        _POLICY.reset(token)

def current_targets():
    policy = _POLICY.get()
    return deepcopy(policy['targets']) if policy else None

def check_training_tp(cost):
    policy = _POLICY.get()
    if policy and policy['remaining_tp'] is not None and (type(cost) is not int or cost > policy['remaining_tp']):
        raise RuntimeError('seed_total_tp_budget_exhausted')
