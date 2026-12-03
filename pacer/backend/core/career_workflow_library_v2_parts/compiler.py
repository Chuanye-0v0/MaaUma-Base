"""Compile a shared build and mode settings into an executable V1 document."""
from __future__ import annotations

from copy import deepcopy
from core.auto_trainer.ace_graduation import normalize_ace_cycle
from core.career_workflow import (
    ACE_CYCLE_MODE,
    SS_SIEVE_MODE,
    normalize as normalize_document,
    normalize_ss_sieve,
)
from .recipes import (
    BUILTIN_MODE_NAMES,
    CAREER_MODE_ONLY_KEYS,
    CAREER_PHASE_ONLY_KEYS,
    CUT_INNER_MODE_ONLY_KEYS,
    CUT_INNER_SHARED_KEYS,
    DOC_RESERVED_KEYS,
    RECIPE_TOP_KEYS,
    SETUP_KEYS,
    _clean_cycle_budget,
    _strip_phase_horizon,
    builtin_templates,
    default_mode_settings,
)


def _compile_career_options(recipe: dict, setting: dict, overrides: dict | None = None) -> dict:
    options: dict = {}
    if isinstance(recipe.get('setup'), dict):
        options['setup'] = deepcopy(recipe['setup'])
    for key in RECIPE_TOP_KEYS:
        if key in recipe:
            if key == 'larc_policy':
                options[key] = _strip_phase_horizon(recipe[key], 'career')
            else:
                options[key] = deepcopy(recipe[key])
    if isinstance(recipe.get('extra_options'), dict):
        for k, v in recipe['extra_options'].items():
            if k not in options and k not in CAREER_MODE_ONLY_KEYS:
                options[k] = deepcopy(v)
    if 'manual_handoff' in setting:
        options['manual_handoff'] = deepcopy(setting['manual_handoff'])
    if 'manual_pause_dates' in setting:
        options['manual_pause_dates'] = deepcopy(setting['manual_pause_dates'])
    if 'continuation' in setting:
        options['continuation'] = deepcopy(setting['continuation'])
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k == 'larc_policy':
                options[k] = _strip_phase_horizon(v, 'career')
            else:
                options[k] = deepcopy(v)
    if 'larc_policy' not in options:
        options['larc_policy'] = None
    return options


def _compile_cut_options(recipe: dict, setting: dict) -> dict:
    options: dict = {}
    for key in RECIPE_TOP_KEYS:
        if key in {'decision_preferences', 'event_preferences', 'ai_options'}:
            continue
        if key in CAREER_PHASE_ONLY_KEYS:
            continue
        if key in recipe:
            if key == 'larc_policy':
                options[key] = _strip_phase_horizon(recipe[key], 'cut')
            else:
                options[key] = deepcopy(recipe[key])
    if isinstance(recipe.get('extra_options'), dict):
        for k, v in recipe['extra_options'].items():
            if k not in options and k not in CAREER_PHASE_ONLY_KEYS and k not in CAREER_MODE_ONLY_KEYS and k != 'cut':
                options[k] = deepcopy(v)
    if 'larc_policy' not in options:
        options['larc_policy'] = None

    cut_inner: dict = {}
    if isinstance(recipe.get('setup'), dict):
        for k in SETUP_KEYS:
            if k in recipe['setup']:
                cut_inner[k] = deepcopy(recipe['setup'][k])
    cut_params = setting.get('cut_params')
    if isinstance(cut_params, dict):
        for k, v in cut_params.items():
            if k not in CUT_INNER_SHARED_KEYS and k not in CUT_INNER_MODE_ONLY_KEYS:
                cut_inner[k] = deepcopy(v)
    for shared_key in ('decision_preferences', 'event_preferences', 'ai_options'):
        if shared_key in recipe and recipe[shared_key] is not None:
            cut_inner[shared_key] = deepcopy(recipe[shared_key])
    if 'continuation' in setting and setting['continuation'] is not None:
        cut_inner['continuation'] = deepcopy(setting['continuation'])
    options['cut'] = cut_inner
    return options


def compile_v2_document(build: dict, mode_id: str) -> dict:
    """Compile a V2 (build, mode_id) pair into a normalized executable v1 workflow document."""
    if mode_id not in BUILTIN_MODE_NAMES:
        raise ValueError('内置育成模式标识不受支持：' + str(mode_id))
    tpl = builtin_templates()[mode_id]
    recipe = build.get('recipe') if isinstance(build.get('recipe'), dict) else {}
    def_settings = default_mode_settings()
    all_settings = build.get('mode_settings') if isinstance(build.get('mode_settings'), dict) else {}
    setting = deepcopy(all_settings.get(mode_id) or def_settings[mode_id])
    nodes = tpl['run_graph']['nodes']
    by_id = {n['id']: n for n in nodes}

    if isinstance(setting.get('doc_extensions'), dict):
        for ext_k, ext_v in setting['doc_extensions'].items():
            if ext_k not in DOC_RESERVED_KEYS:
                tpl[ext_k] = deepcopy(ext_v)

    if mode_id == 'direct_career':
        tpl['policies']['default']['career_options'] = _compile_career_options(recipe, setting)
        tpl['policies']['default']['cut_options'] = {}
        batch = setting.get('career_batch')
        if isinstance(batch, dict):
            max_careers = batch.get('max_careers', 1)
            if max_careers != 1 or len(batch) > 1 or 'career_batch' in setting:
                if max_careers != 1 or len(batch) > 1:
                    tpl['career_batch'] = deepcopy(batch)
    elif mode_id == 'cut_preserve':
        tpl['policies']['default']['cut_options'] = _compile_cut_options(recipe, setting)
        tpl['policies']['default']['career_options'] = {}
        screen = by_id.get('screen')
        if screen is not None:
            if 'screening' in setting:
                screen['screening'] = deepcopy(setting['screening'])
            if 'check_at' in setting:
                screen['check_at'] = setting['check_at']
    elif mode_id == 'cut_then_career':
        tpl['policies']['default']['cut_options'] = _compile_cut_options(recipe, setting)
        tpl['policies']['default']['career_options'] = _compile_career_options(
            recipe, setting, overrides=setting.get('grow_overrides')
        )
        screen = by_id.get('screen')
        if screen is not None:
            if 'screening' in setting:
                screen['screening'] = deepcopy(setting['screening'])
            if 'check_at' in setting:
                screen['check_at'] = setting['check_at']
    elif mode_id == SS_SIEVE_MODE:
        tpl['policies']['default']['career_options'] = _compile_career_options(recipe, setting)
        # Strict Option-A budget isolation (N1): ONLY read cycle_budget of ss_sieve_cycle.
        budget = _clean_cycle_budget(setting.get('cycle_budget'), def_settings[SS_SIEVE_MODE]['cycle_budget'])
        tpl['policies']['default']['cut_options'] = {'cut': budget}
        grow = by_id.get('grow')
        if grow is not None:
            grow['ss_sieve'] = normalize_ss_sieve(setting.get('ss_sieve') or def_settings[SS_SIEVE_MODE]['ss_sieve'])
    elif mode_id == ACE_CYCLE_MODE:
        tpl['policies']['default']['career_options'] = _compile_career_options(recipe, setting)
        # Strict Option-A budget isolation (N1): ONLY read cycle_budget of ace_career_cycle.
        budget = _clean_cycle_budget(setting.get('cycle_budget'), def_settings[ACE_CYCLE_MODE]['cycle_budget'])
        tpl['policies']['default']['cut_options'] = {'cut': budget}
        grow = by_id.get('grow')
        if grow is not None:
            grow['ace_cycle'] = normalize_ace_cycle(setting.get('ace_cycle'))

    return normalize_document(tpl)
