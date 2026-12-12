"""Selected-card inventory fields; uncertain markers remain unknown."""
import json
from pathlib import Path
import re
import unicodedata
import cv2
import numpy as np

_SUPPORT_TYPE_MAP = {
    '速': 'speed',
    '耐': 'stamina',
    '力': 'power',
    '根': 'guts',
    '智': 'wisdom',
    '友': 'friend',
    '团': 'group',
    'speed': 'speed',
    'stamina': 'stamina',
    'power': 'power',
    'guts': 'guts',
    'wisdom': 'wisdom',
    'intelligence': 'wisdom',
    'friend': 'friend',
    'group': 'group',
}
_LEVEL_RE = re.compile(r'(?:等级|Lv\.?)\s*(\d{1,2})(?!\d)', re.IGNORECASE)


def _normalize_card_name(value):
    text = unicodedata.normalize('NFKC', str(value or ''))
    return re.sub(r'[\[\]【】\s]+', '', text).casefold()


def _extract_level(tokens):
    def _scan(items):
        for token in items:
            if float(token.get('confidence', 0.0)) < 0.85:
                continue
            match = _LEVEL_RE.search(str(token.get('text', '')).strip())
            if not match:
                continue
            lv = int(match.group(1))
            if 1 <= lv <= 50:
                return lv
        return None

    header_tokens = [t for t in tokens if len(t.get('bbox', ())) >= 2 and t['bbox'][1] < 660]
    level = _scan(header_tokens)
    if level is not None:
        return level
    right_tokens = [t for t in tokens if len(t.get('bbox', ())) >= 2 and t['bbox'][0] > 300]
    return _scan(right_tokens)


def short_name(full_name, support_type=''):
    if not support_type:
        return full_name
    character = re.sub('^[\\[【].*[\\]】]\\s*', '', full_name)
    if support_type == '智' and character in ('目白高峰', '目白拉莫娜'):
        return '智高峰'
    if support_type == '速' and character == '丸善斯基' and any((t in full_name for t in ('感伤警报', '感傷警報'))):
        return '速水司机'
    return support_type + character


def read_card(image, tokens):
    good = [t for t in tokens if t['confidence'] >= 0.9]
    badges = [t['text'] for t in good if 40 < t['bbox'][0] < 100 and 215 < t['bbox'][1] < 270]
    rarity = next(({'超稀有': 'SSR', '稀有': 'SR', '普通': 'R'}[s] for s in badges if s in ('超稀有', '稀有', '普通')), None)
    names = [t['text'].strip() for t in tokens if t['confidence'] >= 0.85 and 20 < t['bbox'][0] < 80 and (550 < t['bbox'][1] < 620) and (t['bbox'][2] < 350)]
    full_name = ' '.join(names)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    markers = []
    for x in (54, 85, 116, 147):
        region = hsv[528:538, x - 4:x + 4]
        cyan = ((region[:, :, 0] >= 80) & (region[:, :, 0] <= 105) & (region[:, :, 1] > 100) & (region[:, :, 2] > 130)).mean()
        gray = ((region[:, :, 1] < 50) & (region[:, :, 2] > 80) & (region[:, :, 2] < 235)).mean()
        markers.append(1 if cyan >= 0.7 else 0 if gray >= 0.7 else None)
    stage = sum(markers) if None not in markers and markers == sorted(markers, reverse=True) else None
    icon = hsv[224:258, 273:309]
    colored = icon[(icon[:, :, 1] > 130) & (icon[:, :, 2] > 150)]
    hue = float(np.median(colored[:, 0])) if len(colored) > 400 else -1
    support_type = '速' if 96 <= hue <= 108 else '智' if 74 <= hue <= 85 else ''
    return dict(
        full_name=full_name,
        short_name=short_name(full_name, support_type),
        rarity=rarity,
        support_type=support_type,
        breakthrough_stage=stage,
        level=_extract_level(tokens),
        variant_known=bool(re.match('^[\\[【].+[\\]】]\\s+\\S', full_name)),
    )


def load_support_catalog_cards(catalog_path=None) -> list[dict]:
    """Load support catalog cards from the local knowledge dataset."""
    import os

    if catalog_path is not None:
        path = Path(catalog_path)
    else:
        candidates = []
        env_tools = os.environ.get('MAAUMA_KNOWLEDGE_TOOLS_DIR')
        if env_tools:
            candidates.append(Path(env_tools) / 'data/knowledge/support-library.json')
        here = Path(__file__).resolve()
        candidates.append(here.parents[3] / 'knowledge-tools/data/knowledge/support-library.json')
        candidates.append(here.parents[2] / 'knowledge-tools/data/knowledge/support-library.json')
        path = next((p for p in candidates if p.is_file()), candidates[0])
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if isinstance(data, list):
        return list(data)
    if isinstance(data, dict):
        return list(data.get('cards', []))
    return []


def match_catalog_card(card_info: dict, catalog_cards: list[dict]) -> dict:
    """Match an observed card against the catalog without guessing ambiguous hits."""
    norm_full = _normalize_card_name(card_info.get('full_name'))
    if not norm_full:
        return {'status': 'unmatched', 'card_id': None, 'card': None, 'candidates': []}

    rarity = card_info.get('rarity')
    if rarity not in ('SSR', 'SR', 'R'):
        rarity = None
    mapped_type = _SUPPORT_TYPE_MAP.get(str(card_info.get('support_type') or '').strip().lower())

    hits = []
    for card in catalog_cards:
        if rarity is not None and card.get('rarity') != rarity:
            continue
        if mapped_type is not None and card.get('type') != mapped_type:
            continue
        names = [card.get('name_zh_cn'), card.get('name_ja'), *(card.get('aliases') or [])]
        if any(_normalize_card_name(name) == norm_full for name in names if name):
            hits.append(card)

    if len(hits) == 1:
        hit = hits[0]
        return {'status': 'matched', 'card_id': str(hit['card_id']), 'card': hit, 'candidates': [str(hit['card_id'])]}
    if len(hits) > 1:
        return {'status': 'ambiguous', 'card_id': None, 'card': None, 'candidates': [str(c['card_id']) for c in hits]}
    return {'status': 'unmatched', 'card_id': None, 'card': None, 'candidates': []}
