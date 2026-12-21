"""Built-in mode settings and extraction of shared recipes from V1 workflows."""
from __future__ import annotations

from copy import deepcopy
import re
from core.auto_trainer.ace_graduation import normalize_ace_cycle
from core.career_execution_guard import PUBLIC_PURPOSES as CAREER_PURPOSES
from core.shared_skill_list import cut_mid_key
from core.career_workflow import (
    ACE_CYCLE_MODE,
    SS_SIEVE_MODE,
    normalize_ss_sieve,
    templates as workflow_templates,
)


SCHEMA_V2 = 'uma.career_workflow_library.v2'
LIBRARY_V2 = 'runs/standalone-panel/career-workflow-library-v2.json'
V1_BACKUP = 'runs/standalone-panel/career-workflow-library.v1.bak.json'

PARENT_MODE = 'parent_career'
BUILTIN_MODES = (
    ('direct_career', '常规育成'),
    (PARENT_MODE, '历战种马'),
    ('cut_preserve', '刷切并保留'),
    ('cut_then_career', '出切先停，确认后同局养完'),
    (SS_SIEVE_MODE, 'SS筛局循环'),
    (ACE_CYCLE_MODE, '大赛成品马连开循环'),
)
BUILTIN_MODE_IDS = tuple(mode_id for mode_id, _ in BUILTIN_MODES)
BUILTIN_MODE_NAMES = dict(BUILTIN_MODES)

MODE_SHORT_SUFFIX = {
    'direct_career': '自动育成',
    PARENT_MODE: '历战种马',
    'cut_preserve': '刷切保留',
    'cut_then_career': '出切先停',
    SS_SIEVE_MODE: 'SS筛局',
    ACE_CYCLE_MODE: '成品循环',
}

SETUP_KEYS = (
    'character_id',
    'character_name',
    'validation_character_name',
    'support_deck',
    'parent_selection',
    'borrow_card_id',
    'borrow_min_level',
    'borrow_min_break',
)

RECIPE_TOP_KEYS = (
    'support_profile',
    'strategy',
    'larc_policy',
    'targets',
    'failure_limit',
    'max_actions',
    'race_retry',
    'running_style',
    'race_running_styles',
    'custom_races',
    'terminal_skills',
    'factor_plan',
    'arc_policy',
    'shared_skill_lists',
    'event_skill_hints',
    'mid_skill_learning',
    'early_skill_allowlist',
    'mei_breaks',
    'with_ramonu',
    'retain_training',
    'decision_preferences',
    'event_preferences',
    'ai_options',
)

CAREER_PHASE_ONLY_KEYS = {
    'custom_races',
    'terminal_skills',
    'factor_plan',
    'arc_policy',
    'mid_skill_learning',
    'early_skill_allowlist',
    'mei_breaks',
    'with_ramonu',
}

CAREER_MODE_ONLY_KEYS = {'setup', 'manual_handoff', 'manual_pause_dates', 'continuation'}
CUT_INNER_SHARED_KEYS = set(SETUP_KEYS) | {'decision_preferences', 'event_preferences', 'ai_options'}
CUT_INNER_MODE_ONLY_KEYS = {'continuation'}

DOC_RESERVED_KEYS = {'schema_version', 'id', 'label', 'template_id', 'run_graph', 'policies', 'editor', 'career_batch',
                     'scenario_id', 'purpose_id'}

_MIGRATION_PRIORITY = ('direct_career', 'cut_then_career', 'cut_preserve', SS_SIEVE_MODE, ACE_CYCLE_MODE, PARENT_MODE)


def scenario_id(build):
    value = build.get('scenario_id', 'larc')
    if value not in ('larc', 'uaf'):
        raise ValueError('培养方案剧本不受支持。')
    return value


def _mode_catalog():
    """One capability observation per response keeps templates and rows consistent."""
    from core.career_access import advanced_available
    advanced = advanced_available()
    modes = [{'id': key, 'name': label} for key, label in BUILTIN_MODES if advanced or key in CAREER_PURPOSES]
    templates = _all_templates()
    return advanced, modes, {m['id']: templates[m['id']] for m in modes}


def visible_modes() -> list[dict]:
    return _mode_catalog()[1]


def _all_templates():
    # Only ordinary career owns these routes. Do not derive a second task
    # graph, preselect races, or copy the ranking and budget of a cycle.
    result = {doc['id']: deepcopy(doc) for doc in workflow_templates()}
    result[PARENT_MODE] = deepcopy(result['direct_career'])
    result[PARENT_MODE].update(id=PARENT_MODE, label=BUILTIN_MODE_NAMES[PARENT_MODE])
    result['direct_career']['label'] = BUILTIN_MODE_NAMES['direct_career']
    return result


def builtin_templates() -> dict[str, dict]:
    """Expose templates only for visible purposes, preserving the underlying route."""
    return _mode_catalog()[2]


def default_mode_settings() -> dict[str, dict]:
    """Default per-mode settings for a newly created Build (finite budgets)."""
    return {
        'direct_career': {
            'career_batch': {'max_careers': 1},
        },
        PARENT_MODE: {
            'career_batch': {'max_careers': 1},
        },
        'cut_preserve': {
            'cut_params': {'max_attempts': 20, 'max_tp_items': 0, 'max_carrots': 0},
        },
        'cut_then_career': {
            'cut_params': {'max_attempts': 20, 'max_tp_items': 0, 'max_carrots': 0},
        },
        SS_SIEVE_MODE: {
            'ss_sieve': {'pre_debut': False, 'year1_min': 4, 'allow_ready_five': False},
            'cycle_budget': {'max_attempts': 20, 'max_tp_items': 0, 'max_carrots': 0},
        },
        ACE_CYCLE_MODE: {
            'ace_cycle': normalize_ace_cycle(None),
            'cycle_budget': {'max_attempts': 10, 'max_tp_items': 10, 'max_carrots': 0},
        },
    }


def _graph_signature(document: dict) -> tuple | None:
    graph = document.get('run_graph')
    if not isinstance(graph, dict):
        return None
    nodes = graph.get('nodes')
    edges = graph.get('edges')
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return None
    node_sig = tuple(
        (node.get('id'), node.get('kind'), node.get('policy'))
        for node in nodes
        if isinstance(node, dict)
    )
    if len(node_sig) != len(nodes):
        return None
    edge_sig = tuple(sorted(
        (str(edge.get('from') or ''), str(edge.get('outcome') or ''), str(edge.get('to') or ''))
        for edge in edges
        if isinstance(edge, dict)
    ))
    return (graph.get('entry'), node_sig, edge_sig)


def same_builtin_topology(document: dict, mode_id: str) -> bool:
    """Return True if document structurally matches the built-in template for mode_id."""
    if mode_id not in BUILTIN_MODE_NAMES or not isinstance(document, dict):
        return False
    tpl = _all_templates().get(mode_id)
    if tpl is None:
        return False
    return _graph_signature(document) == _graph_signature(tpl)


def _strip_phase_horizon(larc_policy, phase: str):
    if not isinstance(larc_policy, dict):
        return deepcopy(larc_policy)
    cleaned = deepcopy(larc_policy)
    default_horizon = 'junior_cutoff_discard' if phase == 'cut' else 'full_career'
    if cleaned.get('ss_planning_horizon') == default_horizon:
        cleaned.pop('ss_planning_horizon', None)
    return cleaned


def _clean_setup_from_dict(src: dict | None) -> dict:
    if not isinstance(src, dict):
        return {}
    return {k: deepcopy(src[k]) for k in SETUP_KEYS if k in src}


def _coerce_int_opt(val):
    if type(val) is int:
        return val
    if isinstance(val, str):
        text = val.strip()
        if re.fullmatch(r'[+-]?\d+', text):
            try:
                return int(text)
            except ValueError:
                return None
    return None


def _clean_cycle_budget(raw_cut: dict | None, defaults_budget: dict) -> dict:
    if not isinstance(raw_cut, dict):
        return deepcopy(defaults_budget)
    budget = {}
    for key in ('max_attempts', 'max_tp_items', 'max_carrots', 'refill_operation_limit'):
        if key in raw_cut:
            val = raw_cut[key]
            # Never inherit unlimited None carrots into cycle modes (N1).
            if key == 'max_carrots' and val is None:
                val = 0
            coerced = _coerce_int_opt(val)
            budget[key] = coerced if coerced is not None else deepcopy(val)
    for key, def_val in defaults_budget.items():
        budget.setdefault(key, deepcopy(def_val))
    return budget


def _extract_career_phase_recipe(career_opts: dict) -> dict:
    recipe: dict = {}
    if isinstance(career_opts.get('setup'), dict):
        recipe['setup'] = deepcopy(career_opts['setup'])
    else:
        recipe['setup'] = {}
    for key in RECIPE_TOP_KEYS:
        if key in career_opts:
            if key == 'larc_policy':
                recipe[key] = _strip_phase_horizon(career_opts[key], 'career')
            else:
                recipe[key] = deepcopy(career_opts[key])
    known = set(RECIPE_TOP_KEYS) | CAREER_MODE_ONLY_KEYS
    extras = {
        k: deepcopy(v)
        for k, v in career_opts.items()
        if k not in known
    }
    if extras:
        recipe['extra_options'] = extras
    return recipe


def _extract_cut_phase_recipe_and_params(cut_opts: dict) -> tuple[dict, dict, dict | None]:
    recipe: dict = {}
    cut_inner = cut_opts.get('cut') if isinstance(cut_opts.get('cut'), dict) else {}
    recipe['setup'] = _clean_setup_from_dict(cut_inner)
    for key in RECIPE_TOP_KEYS:
        # Inactive career settings sometimes remained on old cut snapshots.
        # They were never executed by cut and must not seed a later grow node.
        if key in CAREER_PHASE_ONLY_KEYS and not cut_mid_key(key, cut_opts):
            continue
        if key in cut_opts:
            if key == 'larc_policy':
                recipe[key] = _strip_phase_horizon(cut_opts[key], 'cut')
            else:
                recipe[key] = deepcopy(cut_opts[key])
    # In legacy cut_options, decision_preferences/event_preferences/ai_options live under cut_options['cut'].
    for shared_key in ('decision_preferences', 'event_preferences', 'ai_options'):
        if shared_key not in recipe and shared_key in cut_inner:
            recipe[shared_key] = deepcopy(cut_inner[shared_key])
    known_top = set(RECIPE_TOP_KEYS) | {'cut'}
    extras = {k: deepcopy(v) for k, v in cut_opts.items() if k not in known_top}
    if extras:
        recipe['extra_options'] = extras

    cut_params = {
        k: deepcopy(v)
        for k, v in cut_inner.items()
        if k not in CUT_INNER_SHARED_KEYS and k not in CUT_INNER_MODE_ONLY_KEYS
    }
    continuation = deepcopy(cut_inner['continuation']) if isinstance(cut_inner.get('continuation'), dict) else None
    return recipe, cut_params, continuation


def extract_from_v1_document(mode_id: str, document: dict) -> tuple[dict, dict]:
    """Extract (recipe, mode_setting) losslessly from a compiled/resolved v1 workflow document."""
    doc = deepcopy(document) if isinstance(document, dict) else {}
    policies = doc.get('policies') or {}
    default_policy = policies.get('default') if isinstance(policies.get('default'), dict) else {}
    career_opts = default_policy.get('career_options') if isinstance(default_policy.get('career_options'), dict) else {}
    cut_opts = default_policy.get('cut_options') if isinstance(default_policy.get('cut_options'), dict) else {}
    nodes = (doc.get('run_graph') or {}).get('nodes') or []
    by_id = {n.get('id'): n for n in nodes if isinstance(n, dict) and n.get('id')}
    def_settings = default_mode_settings()

    doc_extensions = {
        k: deepcopy(v)
        for k, v in doc.items()
        if k not in DOC_RESERVED_KEYS
    }

    if mode_id in CAREER_PURPOSES:
        recipe = _extract_career_phase_recipe(career_opts)
        setting = deepcopy(def_settings[mode_id])
        if mode_id == PARENT_MODE and 'factor_plan' in recipe:
            setting['factor_plan'] = recipe.pop('factor_plan')
        batch = doc.get('career_batch')
        if isinstance(batch, dict):
            setting['career_batch'] = deepcopy(batch)
        if 'manual_handoff' in career_opts:
            setting['manual_handoff'] = deepcopy(career_opts['manual_handoff'])
        if 'manual_pause_dates' in career_opts:
            setting['manual_pause_dates'] = deepcopy(career_opts['manual_pause_dates'])
        if 'continuation' in career_opts:
            setting['continuation'] = deepcopy(career_opts['continuation'])
        if doc_extensions:
            setting['doc_extensions'] = doc_extensions
        return recipe, setting

    if mode_id == SS_SIEVE_MODE:
        recipe = _extract_career_phase_recipe(career_opts)
        setting = deepcopy(def_settings[SS_SIEVE_MODE])
        grow = by_id.get('grow') or next((n for n in nodes if isinstance(n, dict) and 'ss_sieve' in n), {})
        if isinstance(grow.get('ss_sieve'), dict):
            setting['ss_sieve'] = normalize_ss_sieve(grow['ss_sieve'])
        cut_inner = cut_opts.get('cut') if isinstance(cut_opts.get('cut'), dict) else {}
        setting['cycle_budget'] = _clean_cycle_budget(cut_inner, def_settings[SS_SIEVE_MODE]['cycle_budget'])
        if 'manual_handoff' in career_opts:
            setting['manual_handoff'] = deepcopy(career_opts['manual_handoff'])
        if 'manual_pause_dates' in career_opts:
            setting['manual_pause_dates'] = deepcopy(career_opts['manual_pause_dates'])
        if 'continuation' in career_opts:
            setting['continuation'] = deepcopy(career_opts['continuation'])
        if doc_extensions:
            setting['doc_extensions'] = doc_extensions
        return recipe, setting

    if mode_id == ACE_CYCLE_MODE:
        recipe = _extract_career_phase_recipe(career_opts)
        setting = deepcopy(def_settings[ACE_CYCLE_MODE])
        grow = by_id.get('grow') or next((n for n in nodes if isinstance(n, dict) and 'ace_cycle' in n), {})
        if isinstance(grow.get('ace_cycle'), dict):
            setting['ace_cycle'] = normalize_ace_cycle(grow['ace_cycle'])
        cut_inner = cut_opts.get('cut') if isinstance(cut_opts.get('cut'), dict) else {}
        setting['cycle_budget'] = _clean_cycle_budget(cut_inner, def_settings[ACE_CYCLE_MODE]['cycle_budget'])
        if 'manual_handoff' in career_opts:
            setting['manual_handoff'] = deepcopy(career_opts['manual_handoff'])
        if 'manual_pause_dates' in career_opts:
            setting['manual_pause_dates'] = deepcopy(career_opts['manual_pause_dates'])
        if 'continuation' in career_opts:
            setting['continuation'] = deepcopy(career_opts['continuation'])
        if doc_extensions:
            setting['doc_extensions'] = doc_extensions
        return recipe, setting

    if mode_id == 'cut_preserve':
        recipe, cut_params, continuation = _extract_cut_phase_recipe_and_params(cut_opts)
        setting = deepcopy(def_settings['cut_preserve'])
        if cut_params:
            setting['cut_params'] = cut_params
        else:
            setting['cut_params'] = {}
        if continuation is not None:
            setting['continuation'] = continuation
        screen = by_id.get('screen') or next((n for n in nodes if isinstance(n, dict) and n.get('kind') == 'cut'), {})
        if 'screening' in screen:
            setting['screening'] = deepcopy(screen['screening'])
        if 'check_at' in screen and screen['check_at'] != 'cut_checkpoint':
            setting['check_at'] = screen['check_at']
        if doc_extensions:
            setting['doc_extensions'] = doc_extensions
        return recipe, setting

    if mode_id == 'cut_then_career':
        cut_recipe, cut_params, continuation = _extract_cut_phase_recipe_and_params(cut_opts)
        career_recipe = _extract_career_phase_recipe(career_opts)
        # Merge career-phase keys (like custom_races, terminal_skills, arc_policy, mid_skill_learning)
        # into the unified recipe; preserve genuine two-stage divergences in grow_overrides.
        recipe = deepcopy(cut_recipe)
        if not recipe.get('setup') and career_recipe.get('setup'):
            recipe['setup'] = deepcopy(career_recipe['setup'])
        grow_overrides = {}
        for key, career_val in career_recipe.items():
            if key == 'setup':
                continue
            if key == 'extra_options':
                merged_extra = {**career_val, **recipe.get('extra_options', {})}
                if merged_extra:
                    recipe['extra_options'] = merged_extra
                continue
            if key in CAREER_PHASE_ONLY_KEYS:
                recipe[key] = deepcopy(career_val)
            elif recipe.get(key) != career_val:
                # A grow-only option must not change how the cut step starts.
                grow_overrides[key] = deepcopy(career_val)
        if 'larc_policy' not in career_recipe and recipe.get('larc_policy') is not None:
            # Missing/null means keep the policy frozen into the current run;
            # re-applying the cut policy here would replace that snapshot.
            grow_overrides['larc_policy'] = None

        setting = deepcopy(def_settings['cut_then_career'])
        if cut_params:
            setting['cut_params'] = cut_params
        elif isinstance(cut_opts.get('cut'), dict):
            setting['cut_params'] = {}
        if continuation is not None:
            setting['continuation'] = continuation
        if 'manual_handoff' in career_opts:
            setting['manual_handoff'] = deepcopy(career_opts['manual_handoff'])
        if 'manual_pause_dates' in career_opts:
            setting['manual_pause_dates'] = deepcopy(career_opts['manual_pause_dates'])
        screen = by_id.get('screen') or next((n for n in nodes if isinstance(n, dict) and n.get('kind') == 'cut'), {})
        if 'screening' in screen:
            setting['screening'] = deepcopy(screen['screening'])
        if 'check_at' in screen and screen['check_at'] != 'cut_checkpoint':
            setting['check_at'] = screen['check_at']
        if grow_overrides:
            setting['grow_overrides'] = grow_overrides
        if doc_extensions:
            setting['doc_extensions'] = doc_extensions
        return recipe, setting

    raise ValueError('内置育成模式标识不受支持：' + str(mode_id))
