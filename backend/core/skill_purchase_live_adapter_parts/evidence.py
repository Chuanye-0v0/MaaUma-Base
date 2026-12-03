"""Validate field evidence and resolve capture paths."""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Mapping


def _adapt_row(capture, skill: Mapping[str, Any], review: Mapping[str, Any], source_key: str) -> dict[str, Any]:
    if skill.get('cost') is None or skill.get('plus_available') is not True:
        raise ValueError('reviewed row is not purchasable')
    if skill.get('rarity') != capture._required(review, 'rarity_or_icon_type'):
        raise ValueError('reviewed rarity does not match parser')
    source_evidence = skill.get('source_evidence')
    if not isinstance(source_evidence, list) or len(source_evidence) != 1:
        raise ValueError('reviewed row source evidence is ambiguous')
    evidence = copy.deepcopy(source_evidence[0])
    row_bbox = evidence.get('row_bbox')
    if not capture._valid_bbox(row_bbox):
        raise ValueError('reviewed row bbox is invalid')
    if 'row_partially_visible' in skill.get('unknown_reason', []):
        raise ValueError('reviewed row is partial')
    hint_confidence = capture._reviewed_hint_confidence(skill, review)
    hint_level = skill.get('hint_level')
    if hint_level is None and capture._semantic_review_enabled(review) and isinstance(review.get('hint_level'), int) and (not isinstance(review.get('hint_level'), bool)):
        hint_level = review.get('hint_level')
    evidence['parser_source_page'] = evidence.get('source_page')
    evidence['source_page'] = source_key
    return {'item_id': capture._required(review, 'item_id'), 'row_complete': True, 'name_resolution_status': 'auto_confirmed', 'name_resolution_confidence': capture._required(review, 'name_resolution_confidence'), 'observed_name': capture._required(review, 'observed_name'), 'observed_final_cost': skill['cost'], 'cost_confidence': skill.get('field_confidence', {}).get('cost'), 'hint_level': hint_level, 'discount_percent': skill.get('discount_percent'), 'hint_confidence': hint_confidence, 'plus_available': skill['plus_available'], 'skill_type': capture._required(review, 'skill_type'), 'rarity_or_icon_type': skill['rarity'], 'page_kind': 'skill_acquisition', 'screen_kind': 'skill_acquisition', 'plus_control': {'x': row_bbox[2] - 30, 'y': (row_bbox[1] + row_bbox[3]) // 2}, 'source_evidence': [evidence]}


def _required(mapping: Mapping[str, Any], key: str) -> Any:
    if key not in mapping:
        raise ValueError(f'required field missing: {key}')
    return mapping[key]


def _required_mapping(capture, mapping: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = capture._required(mapping, key)
    if not isinstance(value, Mapping):
        raise ValueError(f'required mapping is invalid: {key}')
    return value


def _valid_confidence(value: Any) -> bool:
    return isinstance(value, (int, float)) and (not isinstance(value, bool)) and (0 <= value <= 1)


def _reviewed_hint_confidence(capture, skill: Mapping[str, Any], review: Mapping[str, Any]) -> float:
    actual = skill.get('field_confidence', {}).get('hint')
    if capture._valid_confidence(actual):
        if review.get('hint_level') is not None and skill.get('hint_level') is not None and (review['hint_level'] != skill.get('hint_level')):
            raise ValueError('reviewed hint level does not match parser')
        if 'discount_percent' in review and review['discount_percent'] != skill.get('discount_percent'):
            raise ValueError('reviewed discount does not match parser')
        return float(actual)
    source_sha = review.get('source_report_sha256')
    if capture._semantic_review_enabled(review) and skill.get('hint_level') is None and isinstance(review.get('hint_level'), int) and (not isinstance(review.get('hint_level'), bool)) and (review.get('discount_percent') == skill.get('discount_percent')) and (review.get('discount_percent') in {10, 20, 30, 35, 40}) and isinstance(source_sha, str) and re.fullmatch('[0-9a-f]{64}', source_sha):
        return 0.0
    if review.get('current_run_scope_only') is not True or (review.get('hint_level') is not None and skill.get('hint_level') is not None and (review.get('hint_level') != skill.get('hint_level'))) or review.get('discount_percent') != skill.get('discount_percent') or (review.get('discount_percent') not in {None, 10, 20, 30, 35, 40}) or (review.get('hint_confidence') != 0.0) or (not isinstance(source_sha, str)) or (not re.fullmatch('[0-9a-f]{64}', source_sha)):
        raise ValueError('reviewed hint confidence is unavailable')
    return 0.0


def _valid_bbox(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 4 and all((isinstance(item, int) for item in value)) and (value[0] < value[2]) and (value[1] < value[3])


def _repo_relative(capture, path: Path, root: Path) -> str:
    resolved_path = path.resolve()
    resolved_root = root.resolve()
    try:
        return resolved_path.relative_to(resolved_root).as_posix()
    except ValueError:
        primary_root = capture._primary_checkout_root(resolved_root)
        if primary_root is None:
            raise
        return resolved_path.relative_to(primary_root).as_posix()


def _primary_checkout_root(root: Path) -> Path | None:
    marker = root / '.git'
    if marker.is_dir():
        return root
    if not marker.is_file():
        return None
    try:
        line = marker.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    prefix = 'gitdir:'
    if not line.lower().startswith(prefix):
        return None
    gitdir = Path(line[len(prefix):].strip()).resolve()
    for ancestor in (gitdir, *gitdir.parents):
        if ancestor.name == '.git':
            return ancestor.parent.resolve()
    return None
