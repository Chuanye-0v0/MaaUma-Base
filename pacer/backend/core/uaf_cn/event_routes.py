"""UAF hint preferences. A reference can affect ranking, never prove a purchase."""
from functools import lru_cache
from pathlib import Path
import re

from ..skill_knowledge import SkillKnowledgeLibrary
from ..support_card_knowledge import SupportCardKnowledgeLibrary
from ..auto_trainer.larc_event_library import target_skill_break_chain_day


@lru_cache(maxsize=1)
def skill_library():
    path = Path(__file__).resolve().parents[2] / 'data/skills/cn_uaf_end/cn_skill_master.json'
    return SkillKnowledgeLibrary.load(path)


@lru_cache(maxsize=1)
def _support_library():
    # Use the shared card graph, but resolve even new/ignored skills in the UAF catalogue.
    return SupportCardKnowledgeLibrary.load(skills=skill_library())


def _locked_card(event, state):
    deck = state.get('locked_deck') or ()
    if (not event.get('support_ids') or not isinstance(deck, (list,tuple)) or len(deck) != 6
            or state.get('observed_only') or state.get('check_active_deck') or state.get('checked_deck') is False
            or any(not isinstance(c, dict) or not re.fullmatch('[1-9][0-9]*',str(c.get('card_id'))) for c in deck)):
        return None
    cards = {str(c['card_id']) for c in deck}
    matches = cards.intersection(map(str, event.get('support_ids') or ()))
    return matches.pop() if len(cards) == 6 and len(matches) == 1 else None


def _paths(event, state, count, targets, learned):
    card = _locked_card(event, state)
    if not card or not targets:
        return {}
    try:
        library = _support_library()
        matches = [row for row in library.by_story.get(str(event['story_id']), ())
                   if str(row['support_card_id']) == card and row.get('is_choice')
                   and row.get('usable_for_action') is not False]
        if len(matches) != 1 or [o['index'] for o in matches[0]['options']] != list(range(1, count + 1)):
            return {}
        facts = library.option_consequences(matches[0], targets=targets, learned=learned)
        return {row['option_index']:row for row in facts['options']}
    except (OSError, ValueError, KeyError, TypeError):
        # Missing or incompatible chain data cannot establish a future route.
        return {}


def _owned(state, run_id, skills):
    ledger = state.get('mid_ledger') or {}
    if (not run_id or not isinstance(ledger,dict) or ledger.get('run_session_id') != run_id
            or not isinstance(ledger.get('owned_skill_ids'),list)):
        return set()
    result = set()
    for item in ledger.get('owned_skill_ids') or ():
        try:
            row = skills.get(item)
        except ValueError:
            continue
        result.add(row['skill_id'])
        result.update(row['relations'].get('supersedes', ()))
        for parent in row['relations'].get('evolves_from', ()):
            result.add(parent)
            result.update(skills.rows[parent]['relations'].get('supersedes', ()))
    return result


def _hints(option, text, skills):
    """Keep the original order, including repeated hints in alternative branches."""
    hints, branches = [], [set()]
    for part in option.get('reference_effects') or ():
        if not isinstance(part,list) or not part:
            return [], set()
        if part[0] in ('di', 'di_s'):
            branches.append(set())
        elif part[0] == 'sk':
            if len(part) != 3 or not re.fullmatch(r'\+\d+', str(part[1])):
                return [], set()
            try:
                key = skills.get(part[2])['skill_id']
            except ValueError:
                return [], set()
            branches[-1].add(key)
            hints.append((key, int(part[1])))
    if [n for _, n in hints] != [int(n) for n in re.findall(r'启发等级\+(\d+)', text)]:
        return [], set()
    return [k for k, _ in hints], set.intersection(*branches)


def _safe_recovery(text):
    branches = [s for s in re.split(r'分[歧岐支]\s*[1-9]', text) if s.strip()]
    return bool(branches) and all(re.search(r'体力\+[1-9]', s)
        and not re.search(r'[-−ー]\d|长胖|不擅长训练|皮肤异常|夜不能寐|失败时', s) for s in branches)


def _other_card_hints(event, state, targets):
    """Find independent hint routes, never count a future hint as learned."""
    card = _locked_card(event, state)
    if not card or len(targets) < 2:
        return set()
    others = {str(c['card_id']) for c in state['locked_deck']} - {card}
    library = _support_library()
    covered = set()
    for skill in targets:
        for offer in library.by_skill.get(skill, ()):
            if offer['support_card_id'] not in others:
                continue
            source = library.events[offer['event_id']]
            chain = library.chains.get(source.get('chain_id'), {})
            ids = chain.get('event_ids') or []
            if (chain.get('kind') != 'continuous' or chain.get('card_id') != offer['support_card_id']
                    or not ids or ids[-1] != source['event_id'] or source.get('is_choice')
                    or source.get('usable_for_action') is False or len(source['options']) != 1):
                continue
            # A branch that can break early is not a dependable second route.
            if any(not library.events[k]['options'] or
                   any(o.get('chain_transition') != 'continue' for o in library.events[k]['options'])
                   for k in ids[:-1]):
                continue
            branches = source['options'][0].get('branches')
            if branches and all(any(s.get('skill_id') == skill and s.get('operation') == 'hint'
                                    for s in branch['skills']) for branch in branches):
                covered.add(skill)
                break
    return covered


def route_advice(event, texts, prefs, state, run_id):
    """Give direct hint weights and advisory route ranks for an already matched event."""
    if not event or not prefs or not (prefs.get('target_skills') or prefs.get('ignored_skills')):
        return None
    options = event.get('options') or []
    if (len(texts) < 2 or len(options) != len(texts) or not event.get('story_id')
            or any(not isinstance(o, dict) or o.get('index') != i for i,o in enumerate(options, 1))):
        return None
    skills = skill_library()
    owned = _owned(state, run_id, skills)
    ignored = set(prefs.get('ignored_skills') or ())
    targets = [s for s in prefs.get('target_skills') or () if s not in owned and s not in ignored]
    protect = prefs.get('prioritize_target_routes', True) is True
    paths = _paths(event, state, len(options), targets, owned) if protect else {}
    ordered_targets = set(targets)
    rows = []
    for index, (option, text) in enumerate(zip(options, texts), 1):
        keys, guaranteed = _hints(option, text, skills)
        path = paths.get(index, {})
        direct = guaranteed & ordered_targets
        retained = set(path.get('target_paths_retained', ())) & ordered_targets
        if path:
            direct.intersection_update(path['target_skill_hints_now'])
        if path.get('target_path_uncertain'):
            retained.clear()
        rows.append(dict(
            weights=[0. if s in ignored or s in owned else 12. if s in targets else 4.5 for s in keys],
            target=[s for s in targets if s in keys], ignored=sorted(set(keys) & ignored),
            direct=[s for s in targets if s in direct],
            retained=[s for s in targets if s in retained]))
    if not any(r['target'] or r['ignored'] or r['retained'] for r in rows):
        return None
    # No hard route preference from a wild card, a guessed deck or a title alone.
    day = target_skill_break_chain_day(prefs.get('target_skill_break_chain_from'))
    turn = state.get('turn')
    late = day == 0 or (day is not None and type(turn) is int and turn >= day)
    direct = {skill for row in rows for skill in row['direct']}
    alternate = _other_card_hints(event, state, direct) if paths and len(direct) > 1 else set()
    return dict(rows=rows, targets=targets, protect=bool(paths), late=late, alternate=sorted(alternate))


def preferred_options(advice, allowed, texts, hp, cap):
    """Select the best route group, then leave ties to the normal UAF scores."""
    if not advice['protect']:
        return allowed
    rows, targets = advice['rows'], advice['targets']
    # Resolve competing one-for-one hints before the ordinary recovery tie-break.
    alternate = advice.get('alternate')
    if alternate and allowed and all(len(rows[i]['direct']) == 1 for i in allowed):
        unique = [i for i in allowed if rows[i]['direct'][0] not in alternate]
        if len(unique) == 1 and len(allowed) > 1:
            advice['reason'] = '优先其他卡无法提供的目标提示'
            return unique
    def ranks(field):
        return {i:(len(rows[i][field]), tuple(-targets.index(s) for s in rows[i][field])) for i in allowed}
    priority = ranks('direct') if advice['late'] else {}
    late = len(set(priority.values())) > 1
    if not late:
        priority = ranks('retained')
    if len(set(priority.values())) < 2:
        return allowed
    if not late and type(hp) is int and type(cap) is int and 0 <= hp < cap:
        heal = [i for i in allowed if _safe_recovery(texts[i])]
        if heal:
            advice['reason'] = '优先可用回复'
            return heal
    advice['reason'] = '优先本次目标提示' if late else '保留目标技能路线'
    best = max(priority.values())
    return [i for i in allowed if priority[i] == best]


def choice_reason(advice, index):
    """Expose a selected route in the existing review text without claiming a learned skill."""
    reason = advice.get('reason', '技能提示偏好')
    row = advice['rows'][index]
    if reason == '优先可用回复':
        return reason
    field = {'优先本次目标提示':'direct', '保留目标技能路线':'retained'}.get(reason, 'target')
    skills = row[field]
    if not skills:
        return reason
    return reason + '（' + '、'.join(skill_library().rows[key]['name_zh_cn'] for key in skills[:3]) + '）'
