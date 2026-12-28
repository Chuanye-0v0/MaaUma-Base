"""Public synthetic replay of an interrupted seed setup; no device input."""
import importlib
import json
from pathlib import Path
import sys

import pytest


ENDPOINT = '127.0.0.1:5555'


@pytest.fixture
def backend(monkeypatch):
    root = Path(__file__).resolve().parents[1] / 'backend'
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    try:
        yield (importlib.import_module('desktop.umaa_seed_cycle'),
               importlib.import_module('desktop.umaa_plant_setup_resume'),
               importlib.import_module('core.autonomous_training.runner'))
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf8')


def old_attempt(tmp_path, backend, retry_used=False):
    from core.autonomous_training.plant_plan import validate as plan
    from core.autonomous_training.plant_support import validate as support
    from core.autonomous_training.plant_inheritance import validate as inheritance
    from core.autonomous_training.plant_catalog import trainee_name, INITIAL_VARIANTS
    options = {'trainee': 'scarlet', 'scenario': 'masters'}
    context = dict(mode='start', event_boost=False, plant_options=plan(options),
                   support_options=support(options), inheritance_options=inheritance(options),
                   required_trainee=trainee_name(options['trainee']),
                   required_variant=INITIAL_VARIANTS.get(options['trainee'], options['trainee']))
    directory = tmp_path / '5555/100'
    source = directory / 'tasks/200/plant'
    source.mkdir(parents=True)
    observation = dict(page='scenario', endpoint=ENDPOINT, scenario_id='masters',
                       actions={'continue_scenario': {'point': [350, 1070]}},
                       frame_sha256='a' * 64, tp_before=15)
    receipt_path = source / '310-receipt.json'
    receipt = dict(action_id='continue_scenario', performed=None, status='dispatch_intent',
                   endpoint=ENDPOINT, source_frame_sha256=observation['frame_sha256'],
                   receipt_path=str(receipt_path))
    outcome = dict(action_id='continue_scenario', execution_status='uncertain',
                   input_attempts=1, acknowledged_inputs=1, source_page='scenario',
                   observed_page='unknown', source_frame_sha256=observation['frame_sha256'],
                   decision='stop')
    prior = dict(kind='autonomous_training', mode='start', ok=False, reason='operator_stop',
                 current_account_only=True, start_submitted=False, start_confirmed=False,
                 last_observation=observation, action_outcome=outcome, records=[])
    if retry_used:
        prior['seed_scenario_reconciliation'] = {'retry_used': True}
    put(source / '300.json', observation)
    put(receipt_path, receipt)
    put(source / 'context.json', context)
    put(source / 'adapter_result.json', prior)
    put(source / 'backend_result.json', prior)
    put(source / 'recovery/last-action.json', outcome)
    seed = backend[0]
    config = {'cycle': seed.settings({'max_cycles': 2, 'integrated': True}, {'factors': []}),
              'plant': options, 'harvest': {'preset': {}}}
    config['cycle'].pop('resume')
    state = dict(version=1, endpoint=ENDPOINT, config=config, status='paused',
                 reason='seed_uncertain_input_or_account_pause', completed_cycles=0,
                 tp_spent=0, jewel_spent=0, history=[],
                 current=dict(number=1, phase='plant', attempt=dict(output=str(source), options=options)))
    put(directory / 'state.json', state)
    put(directory.parent / 'latest.json', {'directory': str(directory)})
    return directory, source, options, prior, state


class Stop:
    def is_set(self):
        return False

    def wait(self, seconds):
        return False


class ReadDevice:
    endpoint = ENDPOINT

    def __init__(self, observations):
        self.context = {}
        self.observations = iter(observations)
        self.inputs = []
        self.reads = 0

    def capture(self):
        from core.passive_popup_runtime import _active
        assert _active.get() is None, 'old receipt reconciliation must be read-only'
        self.reads += 1
        return next(self.observations)


def observed(page, *, scenario='masters', endpoint=ENDPOINT):
    actions = {'continue_scenario': {'point': [350, 1070]}} if page == 'scenario' else (
        {'change_exam': {'point': [350, 600]}} if page == 'exam_mode' else (
            {'scroll_trainees': {'point': [350, 600]}} if page == 'trainee' else {}))
    return dict(page=page, endpoint=endpoint, scenario_id=scenario, actions=actions,
                frame_sha256='b' * 64)


@pytest.mark.parametrize('page', ['exam_mode', 'trainee', 'scenario'])
def test_reconcile_expected_or_original_page_without_rewriting_old_receipt(backend, tmp_path, monkeypatch, page):
    seed, setup, runner = backend
    directory, source, options, prior, state = old_attempt(tmp_path, backend)
    assert not setup.proven(source, ENDPOINT)
    assert setup.uncertain_scenario_proven(source, ENDPOINT)
    engine = object.__new__(seed.SeedCycle)
    engine.endpoint = ENDPOINT
    with pytest.raises(RuntimeError, match='seed_new_start_previous_transaction_unverified'):
        seed._public_fresh_start_guard(engine, state, directory)
    device = ReadDevice([observed('unknown'), observed(page), observed(page)])
    original = (source / '310-receipt.json').read_bytes()
    calls = []

    def run(self, mode, *, initial_observation=None):
        assert mode == 'start'
        assert initial_observation['page'] == page
        assert self.device.context.get('verified_scenario') == ('masters' if page != 'scenario' else None)
        calls.append(initial_observation)
        return {'ok': False, 'reason': 'operator_stop', 'records': []}

    monkeypatch.setattr(runner.AutonomousRunner, 'run', run)
    from core.passive_popup_runtime import PassivePopupSession
    with PassivePopupSession(ENDPOINT, Stop()):
        result = setup.resume(device, source, options, lambda _: None, Stop())
    assert len(calls) == 1 and device.reads == 3
    assert result['seed_scenario_reconciliation']['decision'] == ('retry_original' if page == 'scenario' else 'observed_arrival')
    assert result['records'] == []
    assert (source / '310-receipt.json').read_bytes() == original


@pytest.mark.parametrize('bad_page', ['unknown', 'loading', 'connection_conflict', 'purchase_confirm', 'home'])
def test_unverified_capture_never_starts_runner(backend, tmp_path, monkeypatch, bad_page):
    _, setup, runner = backend
    _, source, options, _, _ = old_attempt(tmp_path, backend)
    device = ReadDevice([observed(bad_page)] * 5)
    monkeypatch.setattr(runner.AutonomousRunner, 'run', lambda *a, **k: pytest.fail('unverified page dispatched'))
    result = setup.resume(device, source, options, lambda _: None, Stop())
    assert result['seed_scenario_reconcile_pending'] and not result['ok']
    assert device.reads <= 5 and not result['records']


def test_second_uncertain_retry_only_allows_arrival(backend, tmp_path, monkeypatch):
    _, setup, runner = backend
    _, source, options, _, _ = old_attempt(tmp_path, backend, retry_used=True)
    monkeypatch.setattr(runner.AutonomousRunner, 'run', lambda *a, **k: pytest.fail('replayed retry'))
    result = setup.resume(ReadDevice([observed('scenario')]), source, options, lambda _: None, Stop())
    assert result['seed_scenario_reconcile_pending']
    monkeypatch.setattr(runner.AutonomousRunner, 'run', lambda *a, **k: {'ok': False, 'records': []})
    result = setup.resume(ReadDevice([observed('trainee')] * 2), source, options, lambda _: None, Stop())
    assert result['seed_scenario_reconciliation']['decision'] == 'observed_arrival'
    assert result['seed_scenario_reconciliation']['retry_used']


@pytest.mark.parametrize('kind', ['start_submission', 'account_pause', 'wrong_action', 'receipt_mismatch',
                                  'actual_payment', 'no_acknowledgement', 'different_scenario'])
def test_non_navigation_or_unbound_prior_not_admitted(backend, tmp_path, kind):
    _, setup, _ = backend
    _, source, _, prior, _ = old_attempt(tmp_path, backend)
    context = json.loads((source / 'context.json').read_text(encoding='utf8'))
    if kind == 'start_submission':
        context['start_submitted'] = True
    elif kind == 'account_pause':
        prior['account_paused'] = True
    elif kind == 'wrong_action':
        prior['action_outcome']['action_id'] = 'start_autonomous'
    elif kind == 'receipt_mismatch':
        receipt = json.loads((source / '310-receipt.json').read_text(encoding='utf8'))
        receipt['endpoint'] = '127.0.0.1:5557'
        put(source / '310-receipt.json', receipt)
    elif kind == 'actual_payment':
        put(source / '311-submitted.json', {'amount': 30})
    elif kind == 'no_acknowledgement':
        prior['action_outcome']['acknowledged_inputs'] = 0
    else:
        context['plant_options']['scenario'] = 'arc'
    put(source / 'context.json', context)
    put(source / 'adapter_result.json', prior)
    put(source / 'recovery/last-action.json', prior['action_outcome'])
    assert not setup.uncertain_scenario_proven(source, ENDPOINT)


def test_seed_resume_preserves_old_owner_on_failed_reads_then_continues(backend, tmp_path, monkeypatch):
    seed, setup, runner = backend
    directory, source, options, prior, state = old_attempt(tmp_path, backend)
    engine = object.__new__(seed.SeedCycle)
    engine.endpoint, engine.adb_path, engine.skill_database = ENDPOINT, '', None
    calls = []
    observations = [[observed('loading')] * 5, [observed('trainee')] * 2]

    def execute(task, options, **kwargs):
        assert task == 'plant' and kwargs['resume_plant_setup_from'] == source
        device = ReadDevice(observations.pop(0))
        calls.append(kwargs['output'])
        result = setup.resume(device, source, options, lambda _: None, kwargs['stop'])
        put(kwargs['output'] / 'context.json', device.context)
        return result

    engine.executor = execute
    from core.screenshot_retention import ScreenshotSession
    monkeypatch.setattr(ScreenshotSession, 'finish', lambda *a, **k: None)
    monkeypatch.setattr(runner.AutonomousRunner, 'run',
                        lambda *a, **k: {'ok': True, 'reason': 'started_home_verified',
                                         'records': [], 'last_observation': {'page': 'home', 'endpoint': ENDPOINT}})
    result = engine._attempt(state, directory, 'plant', options, source, prior, lambda _: None, Stop())
    assert not result['ok'] and state['current']['attempt']['output'] == str(source)
    # Both original and unsuccessful read evidence remain on disk.
    assert (source / '310-receipt.json').exists()
    assert (calls[0] / 'adapter_result.json').exists()
    result = engine._attempt(state, directory, 'plant', options, source, prior, lambda _: None, Stop())
    assert result['ok'] and len(calls) == 2
    assert state['current']['attempt']['output'] == str(calls[1])
    assert result['seed_scenario_reconciliation']['observed_page'] == 'trainee'


def test_crash_before_reconciliation_recovers_old_owner_not_new_start(backend, tmp_path, monkeypatch):
    seed, setup, runner = backend
    directory, source, options, prior, state = old_attempt(tmp_path, backend)
    child = directory / 'tasks/301/plant'
    child.mkdir(parents=True)
    state['reason'] = 'operator_stop'
    state['current']['attempt'].update(output=str(child), seed_resume_setup_from=str(source))
    put(directory / 'state.json', state)
    engine = object.__new__(seed.SeedCycle)
    engine.endpoint, engine.adb_path, engine.skill_database = ENDPOINT, '', None
    with pytest.raises(RuntimeError, match='seed_new_start_previous_transaction_unverified'):
        seed._public_fresh_start_guard(engine, state, directory)
    def execute(task, options, **kwargs):
        assert kwargs['resume_plant_setup_from'] == source
        device = ReadDevice([observed('unknown')] * 5)
        result = setup.resume(device, source, options, lambda _: None, kwargs['stop'])
        put(kwargs['output'] / 'context.json', device.context)
        return result
    engine.executor = execute
    from core.screenshot_retention import ScreenshotSession
    monkeypatch.setattr(ScreenshotSession, 'finish', lambda *a, **k: None)
    monkeypatch.setattr(runner.AutonomousRunner, 'run', lambda *a, **k: pytest.fail('unknown page entered runner'))
    result = engine._attempt(state, directory, 'plant', options, child, None, lambda _: None, Stop())
    assert not result['ok'] and state['current']['attempt']['output'] == str(source)
    # An auxiliary popup may have sent input before the child result is
    # committed; the absence of a normal action receipt is not read-only proof.
    put(child / 'popup-actions/1.json', {'status': 'dispatch_intent'})
    assert not seed._scenario_child_readonly(child, None)


def test_reconciled_child_with_known_receipts_can_resume_again(backend, tmp_path, monkeypatch):
    _, setup, runner = backend
    directory, source, options, prior, _ = old_attempt(tmp_path, backend)
    old_path = source / '205-receipt.json'
    old_record = dict(action_id='open_training', performed=True, status='observed',
                      endpoint=ENDPOINT, source_frame_sha256='f'*64, receipt_path=str(old_path))
    put(old_path, old_record)
    prior['records'] = [old_record]
    put(source / 'adapter_result.json', prior)
    put(source / 'backend_result.json', prior)
    assert setup.uncertain_scenario_proven(source, ENDPOINT)
    child = directory / 'tasks/301/plant'
    child_path = child / '405-receipt.json'
    record = dict(action_id='continue_trainee', performed=True, status='observed',
                  endpoint=ENDPOINT, source_frame_sha256='c'*64, receipt_path=str(child_path))
    def run(self, mode, *, initial_observation=None):
        put(child_path, record)
        return dict(ok=False, current_account_only=True, reason='operator_stop', records=[record],
                    last_observation={'page': 'inheritance', 'endpoint': ENDPOINT})
    monkeypatch.setattr(runner.AutonomousRunner, 'run', run)
    device = ReadDevice([observed('trainee')] * 2)
    result = setup.resume(device, source, options, lambda _: None, Stop())
    put(child / 'adapter_result.json', result)
    put(child / 'context.json', device.context)
    assert result['records'] == [record] and old_path.exists()
    assert setup.proven(child, ENDPOINT)
    monkeypatch.setattr(runner.AutonomousRunner, 'run', lambda *a, **k: {'ok': False, 'records': []})
    resumed = setup.resume(ReadDevice([]), child, options, lambda _: None, Stop())
    assert resumed['records'] == []
    assert resumed['seed_scenario_reconciliation'] == result['seed_scenario_reconciliation']
    assert resumed['seed_resume_setup_from'] == str(child)


@pytest.mark.parametrize('page', ['home', 'exam_mode'])
def test_verified_recovery_does_not_start_new_owner_if_first_input_replans(backend, tmp_path, monkeypatch, page):
    _, setup, runner = backend
    _, source, options, _, _ = old_attempt(tmp_path, backend)
    from core.action_recovery import ReobserveRequired
    device = ReadDevice([observed('scenario')] * 2)
    selected = []

    def choose(mode, observation, context):
        selected.append(observation['page'])
        if observation['page'] == 'scenario':
            return 'continue_scenario'
        if observation['page'] == 'exam_mode':
            assert context['verified_scenario'] == 'masters'
            raise RuntimeError('operator_stop')
        pytest.fail('new setup acquired')

    def step(action, stop):
        error = ReobserveRequired(action, observed(page))
        error.action_outcome = {'execution_status': 'not_executed'}
        raise error

    device.step = step
    monkeypatch.setattr(runner, 'choose_action', choose)
    result = setup.resume(device, source, options, lambda _: None, Stop())
    assert result['reason'] == ('seed_scenario_observation_unverified' if page == 'home' else 'operator_stop')
    assert selected == (['scenario'] if page == 'home' else ['scenario', 'exam_mode'])


def navigation_attempt(tmp_path, backend, action):
    from core.autonomous_training.live import ACTION_PAGES
    directory, source, options, prior, state = old_attempt(tmp_path, backend)
    context = json.loads((source / 'context.json').read_text(encoding='utf8'))
    context.update(verified_scenario='masters', verified_trainee=context['required_trainee'],
                   verified_variant=context['required_variant'])
    before = prior['last_observation']
    before.update(page=ACTION_PAGES[action], actions={action: {'point': [350, 1070]}})
    if action == 'continue_trainee':
        before.update(selected_variant=context.pop('verified_variant'),
                      selected_trainee_name=context.pop('verified_trainee'))
    if action == 'continue_inheritance':
        before['inheritance_full'] = True
    if action in ('confirm_mode', 'close_exams'):
        context.update(exam_selected=True, selected_course_name='短距离课程')
        before['course_name'] = '短距离课程'
    if action in ('continue_support', 'support_filter_tab'):
        options.update(support_deck=3)
        context['support_options'] = {'support_deck': 3}
        before.update(support_full=True, owned_support_full=True, support_deck_index=3)
    if action in ('support_settings', 'support_open_friend'):
        options.update(support_deck=3, borrow_card_id=30188)
        context['support_options'] = dict(support_deck=3, borrow_card_id=30188,
                                          borrow_min_level=1, borrow_min_break=0)
        if action == 'support_open_friend':
            before.update(owned_support_full=True, support_deck_index=3,
                          support_full=False, support_friend_slot_basis='empty')
    if action == 'open_training':
        for k in ('verified_scenario', 'verified_trainee', 'verified_variant'):
            context.pop(k)
    outcome = prior['action_outcome']
    outcome.update(action_id=action, source_page=before['page'])
    path = source / '310-receipt.json'
    receipt = json.loads(path.read_text(encoding='utf8'))
    put(path, dict(receipt, action_id=action))
    put(source / '300.json', before)
    put(source / 'context.json', context)
    put(source / 'adapter_result.json', prior)
    put(source / 'backend_result.json', prior)
    put(source / 'recovery/last-action.json', outcome)
    return directory, source, options, prior, state


@pytest.mark.parametrize(('action', 'target', 'next_action'), [
    ('open_training', 'scenario', 'continue_scenario'),
    ('close_notice', 'scenario', 'continue_scenario'),
    ('continue_scenario', 'exam_mode_choice', 'confirm_exam_challenge'),
    ('continue_trainee', 'inheritance', 'continue_inheritance'),
    ('change_exam', 'exam_list', 'exam_list_home'),
    ('open_exam_event_home', 'exam_tutorial', 'continue_exam_tutorial'),
    ('continue_exam_tutorial', 'exam_unlock_notice', 'continue_exam_unlock'),
    ('continue_exam_unlock', 'exam_list', 'exam_list_home'),
    ('support_open_friend', 'support_friend', 'support_settings'),
    ('support_settings', 'support_settings', 'support_filter_tab'),
    ('close_exams', 'exam_mode', 'confirm_mode'),
    ('confirm_mode', 'trainee', 'continue_trainee'),
    ('support_filter_tab', 'support_filter', 'support_filter_reset'),
    ('continue_autonomous_tutorial', 'final_confirm', 'select_autonomous'),
    ('continue_inheritance', 'support_deck', 'continue_support'),
    ('continue_support', 'final_confirm', 'select_autonomous'),
])
def test_resume_arrived_setup_never_replays_navigation(backend, tmp_path, monkeypatch, action, target, next_action):
    seed, setup, runner = backend
    if action in ('support_settings', 'support_open_friend'):
        from core.autonomous_training import plant_support
        monkeypatch.setattr(plant_support, 'catalog', lambda: {30188: {'type': next(iter(plant_support.TYPE_LABELS))}})
    directory, source, options, prior, state = navigation_attempt(tmp_path, backend, action)
    assert setup.uncertain_setup_proven(source, ENDPOINT)
    assert setup.uncertain_scenario_proven(source, ENDPOINT) == (action == 'continue_scenario')
    original = (source / '310-receipt.json').read_bytes()
    fresh = dict(observed(target), actions={next_action: {'point': [330, 1100]}},
                 support_full=True, inheritance_full=True)
    if target == 'exam_mode':
        fresh['course_name'] = '短距离课程'
    if target == 'trainee':
        fresh.update(selected_variant=json.loads((source / 'context.json').read_bytes())['required_variant'])
    device = ReadDevice([observed('loading'), fresh, fresh])
    calls = []

    def step(chosen, stop):
        calls.append(chosen)
        raise RuntimeError('operator_stop')

    device.step = step
    engine = object.__new__(seed.SeedCycle)
    engine.endpoint, engine.adb_path, engine.skill_database = ENDPOINT, '', None

    def execute(task, options, **kwargs):
        assert task == 'plant' and kwargs['resume_plant_setup_from'] == source
        return setup.resume(device, source, options, lambda _: None, kwargs['stop'])

    engine.executor = execute
    result = engine._attempt(state, directory, 'plant', options, source, prior, lambda _: None, Stop())
    assert result['reason'] == 'operator_stop' and result['records'] == []
    assert calls == [next_action] and result['seed_scenario_reconciliation']['action_id'] == action
    assert (source / '310-receipt.json').read_bytes() == original
    if action == 'continue_trainee':
        assert device.context['verified_variant'] == device.context['required_variant']
        assert device.context['verified_trainee'] == device.context['required_trainee']
    if action == 'continue_support':
        assert device.context['verified_support']['deck'] == 3
    if action == 'open_training':
        assert 'verified_scenario' not in device.context


@pytest.mark.parametrize('page', ['support_deck', 'unknown', 'home', 'purchase_confirm',
                                  'connection_conflict', 'final_autonomous'])
def test_setup_must_arrive_at_bound_target(backend, tmp_path, page):
    _, setup, _ = backend
    _, source, options, _, _ = navigation_attempt(tmp_path, backend, 'continue_support')
    fresh = dict(observed(page, scenario='arc'), actions={'continue_support': {}})
    device = ReadDevice([fresh] * 5)
    result = setup.resume(device, source, options, lambda _: None, Stop())
    assert result['seed_scenario_reconcile_pending'] and result['records'] == []
    assert result['account_paused'] == (page == 'connection_conflict')
    assert 'verified_support' not in device.context


@pytest.mark.parametrize(('action', 'change'), [
    ('continue_support', {'support_deck_index': 5}),
    ('continue_trainee', {'selected_variant': 'wrong'}),
    ('continue_inheritance', {'inheritance_full': False}),
    ('start_autonomous', {}), ('confirm_autonomous_start', {}), ('auto_inheritance', {}),
])
def test_unverified_setup_or_transaction_keeps_owner(backend, tmp_path, action, change):
    seed, setup, _ = backend
    directory, source, options, prior, state = navigation_attempt(tmp_path, backend, action)
    put(source / '300.json', dict(prior['last_observation'], **change))
    assert not setup.uncertain_setup_proven(source, ENDPOINT)
    engine = object.__new__(seed.SeedCycle)
    engine.endpoint = ENDPOINT
    with pytest.raises(RuntimeError, match='seed_input_unconfirmed'):
        engine._attempt(state, directory, 'plant', options, source, prior, lambda _: None, Stop())
    assert state['current']['attempt']['output'] == str(source)
    prior['account_paused'] = True
    with pytest.raises(RuntimeError, match='seed_account_requires_user'):
        engine._attempt(state, directory, 'plant', options, source, prior, lambda _: None, Stop())


def test_delayed_arrival_cannot_replan_into_another_start(backend, tmp_path):
    from core.action_recovery import ReobserveRequired
    _, setup, _ = backend
    _, source, options, _, _ = navigation_attempt(tmp_path, backend, 'continue_inheritance')
    deck = dict(observed('support_deck'), actions={'continue_support': {}}, support_full=True)
    device = ReadDevice([observed('inheritance'), deck, deck])
    calls = []

    def step(action, stop):
        calls.append(action)
        error = ReobserveRequired(action, dict(observed('home'), actions={'open_training': {}}))
        error.action_outcome = {'execution_status': 'not_executed'}
        raise error

    device.step = step
    result = setup.resume(device, source, options, lambda _: None, Stop())
    assert result['reason'] == 'seed_scenario_observation_unverified'
    assert calls == ['continue_support'] and not result['records']
