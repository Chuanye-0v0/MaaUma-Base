"""Workflow documents, bound attempt state, and persistence."""
from copy import deepcopy
import json
from pathlib import Path
import time

from core.auto_trainer.cut_farming import atomic_json
from core.career_workflow import normalize, ss_sieve_node, ace_cycle_node

DOCUMENT = 'session/career_workflow.json'
STATE = 'session/career_workflow_state.json'
CONTEXT = 'session/career_workflow_context.json'
SS_SIEVE_FAILURE = 'ss_sieve_confirmed_failure'
CONTINUATION_GATE_FAILURE = 'continuation_gate_failed'
MEI_UNLOCK_FAILURE = 'mei_unlock_failed'
TRAINING_FAILURE_RESTART = 'training_failure_restart'
CLASSIC_ARC_LOSS_RESTART = 'classic_arc_loss_restart'


def read(path):
    target = Path(path)
    if not target.is_file():
        return {}
    for delay in (0.05, 0.06, 0.08, 0.10, None):
        try:
            return json.loads(target.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            return {}
        except (PermissionError, OSError, json.JSONDecodeError):
            if delay is None:
                raise
            time.sleep(delay)


class WorkflowState:
    def __init__(self, root, document=None, *, endpoint=None, readonly=False):
        self.root = Path(root).resolve()
        self.readonly = bool(readonly)
        self.document = normalize(document or read(self.root / DOCUMENT))
        self.nodes = {node['id']: node for node in self.document['run_graph']['nodes']}
        self.edges = {(edge['from'], edge['outcome']): edge['to']
                      for edge in self.document['run_graph']['edges']}
        self.data = read(self.root / STATE) or {'schema_version': 'uma.career_workflow_state.v1',
            'workflow_id': self.document['id'], 'endpoint': endpoint,
            'active_node': self.document['run_graph']['entry'], 'status': 'running',
            'branches': [], 'segments': [], 'actions_consumed': 0}
        if (self.data['workflow_id'] != self.document['id']
                or endpoint is not None and self.data.get('endpoint') != endpoint):
            raise ValueError('工作流记录与原配置或设备不一致。')
        self.advance_controls()

    @property
    def node(self):
        return self.nodes[self.data['active_node']]

    def direct_continuation(self):
        """Use the frozen grow policy, including when binding a later career in the batch."""
        from core.auto_trainer.larc_continuation import enforce_pause_only
        grow = next(node for node in self.nodes.values() if node['kind'] == 'career')
        policy = self.document['policies'][grow.get('policy', 'default')]
        return enforce_pause_only(policy.get('career_options', {}).get('continuation'))

    def save(self):
        if self.readonly:
            return
        atomic_json(self.root / STATE, self.data)

    def advance_controls(self):
        for _ in range(len(self.nodes)):
            if self.node['kind'] != 'entry':
                return
            self.choose('next')
        raise ValueError('工作流入口循环。')

    def choose(self, outcome, *, evidence=None):
        current = self.data['active_node']
        target = self.edges[(current, outcome)]
        self.data['branches'].append({'node': current, 'outcome': outcome, 'next': target,
            'run_id': self.data.get('run_id'), 'turn': self.data.get('turn'),
            'evidence': deepcopy(evidence), 'at': time.time()})
        self.data.update(active_node=target, status='running')
        self.save()
        return self.node

    def bind(self, run_root):
        run_root = Path(run_root).resolve()
        progress = read(run_root / 'progress.json')
        if progress.get('run_session_id') != run_root.name or progress.get('device') != self.data['endpoint']:
            raise ValueError('工作流本局标识或设备不匹配。')
        if self.data.get('run_id') not in (None, run_root.name):
            for key in ('cut_found', 'cut_found_run_id', 'last_cut', 'screening_recheck_cut', 'inheritance_seen'):
                self.data.pop(key, None)
        self.data.update(run_id=run_root.name, attempt_root=str(run_root), turn=progress['next_turn'])
        self.save()
        atomic_json(run_root / DOCUMENT, self.document)
        atomic_json(run_root / CONTEXT, {'run_id': run_root.name, 'device': progress['device'],
            'state_root': str(self.root)})
        if ss_sieve_node(self.document) is not None or ace_cycle_node(self.document) is not None:
            return
        from scripts.larc_continuation_runtime import save_options
        if self.document.get('template_id') == 'direct_career':
            save_options(run_root, self.direct_continuation())
            return
        from core.auto_trainer.larc_continuation import defaults
        config = defaults(); config['enabled'] = True
        config['junior']['mode'] = config['inheritance']['mode'] = 'observe'
        save_options(run_root, config)

    def record_segment(self, report):
        key = report.get('output')
        if key and not any(row.get('output') == key for row in self.data['segments']):
            consumed = max(0, int(report.get('consumed_turns_this_run') or 0))
            self.data['segments'].append({'output': key, 'reason': report.get('stop_reason'),
                'consumed': consumed, 'run_id': report.get('run_session_id')})
            self.data['actions_consumed'] += consumed
            self.save()


def load_for_run(run_root):
    run_root = Path(run_root).resolve()
    binding = read(run_root / CONTEXT)
    if not binding:
        return None
    progress = read(run_root / 'progress.json')
    state_root = Path(binding['state_root']).resolve()
    allowed = {run_root}
    if run_root.parent.name == 'attempts':
        allowed.add(run_root.parent.parent)
    if state_root not in allowed:
        from scripts.career_batch_runtime import owns_child
        if owns_child(state_root, run_root, progress.get('device')):
            allowed.add(state_root)
    if (state_root not in allowed or binding.get('run_id') != run_root.name
            or binding.get('device') != progress.get('device')):
        raise ValueError('工作流不能复用其他局或外部目录。')
    from core.career_execution_guard import require_run
    require_run(state_root)
    store = WorkflowState(state_root, endpoint=progress['device'])
    if store.data.get('run_id') != run_root.name:
        raise ValueError('工作流当前attempt不匹配。')
    return store


def attach_attempt(session, root):
    if not (session.root / DOCUMENT).is_file():
        return
    store = WorkflowState(session.root, endpoint=f'127.0.0.1:{session.config.device_port}')
    if store.node['kind'] == 'restart':
        store.choose('next', evidence={'restart_owner': 'CutRestartRoute', 'new_attempt_created': True})
    store.bind(root)
