"""Pinned UAF course data and the bundled local strategy modules."""
from __future__ import annotations
from hashlib import sha256
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2]/'data/uaf'
REFERENCE = DATA.parent/'cn_uaf_end'
DIGESTS = {
    "cardDB.json": "c5331f17b1f4217c8070d87bdf2c143428a1291e2b6508a5e9e1d6d77049c4be",
    "jp_character_avatar_bank_v1.json": "9eeffe7208a5b22dc67357d2b9e89a95cbdbb89332e0c129f18bf3ad449d94a5",
    "strategies.json": "66adafb185334b54ca5419b6c765f647a280c4f69a7b24153210b11bf554cc8c",
    "training.json": "438c95e41b19930366529a0ba82e04d25811cc6b3a8702155339a0b3af07d5bc"
}


def checked(path, expected=None):
    path=Path(path)
    raw=path.read_bytes()
    if expected is None:
        expected=DIGESTS[path.name]
    if sha256(raw.replace(b'\r\n',b'\n')).hexdigest()!=expected:
        raise ValueError('UAF 资源校验失败，请修复安装 · '+path.name)
    return raw


LOCAL_R3_STRATEGIES = {
    'uaf.r3.reserve': {'id': 'uaf.r3.reserve', 'mode': 'regular', 'name': 'R3', 'purpose': 'ace', 'variant': 'Reserve', 'label': 'R3 · Reserve'},
    'uaf.r3.vote': {'id': 'uaf.r3.vote', 'mode': 'regular', 'name': 'R3', 'purpose': 'ace', 'variant': 'Vote', 'label': 'R3 · Vote'},
    'uaf.r3.gauge_ue': {'id': 'uaf.r3.gauge_ue', 'mode': 'parent', 'name': 'R3', 'purpose': 'parent', 'variant': 'GaugeUE', 'label': 'R3 · GaugeUE'},
    'uaf.r3.gauge_safe': {'id': 'uaf.r3.gauge_safe', 'mode': 'parent', 'name': 'R3', 'purpose': 'parent', 'variant': 'GaugeSafe', 'label': 'R3 · GaugeSafe'},
    'uaf.r3.gauge': {'id': 'uaf.r3.gauge', 'mode': 'parent', 'name': 'R3', 'purpose': 'parent', 'variant': 'Gauge', 'label': 'R3 · Gauge'},
}


LOCAL_R5_STRATEGIES = {
    'uaf.r5.reserve': {'id': 'uaf.r5.reserve', 'mode': 'regular', 'name': 'R5', 'purpose': 'ace', 'variant': 'Reserve', 'label': 'R5 · 战马',
        'module': 'uaf_r5_strategy', 'version': 'UAF-R5-20261226',
        'tree_sha256': 'd587aa136672cc1163820e2e933f77b1d8fbaba6c944107cf24992e819cd3200'},
    'uaf.r5.gauge_ue': {'id': 'uaf.r5.gauge_ue', 'mode': 'parent', 'name': 'R5', 'purpose': 'parent', 'variant': 'GaugeUE', 'label': 'R5 · 历战种马',
        'module': 'uaf_r5_strategy', 'version': 'UAF-R5-20261226',
        'tree_sha256': 'd587aa136672cc1163820e2e933f77b1d8fbaba6c944107cf24992e819cd3200'},
    'uaf.r5.gauge_ue_1link': {'id': 'uaf.r5.gauge_ue_1link', 'mode': 'parent', 'name': 'R5-L', 'purpose': 'parent', 'variant': 'GaugeUE', 'label': 'R5-L · 单链接种马（试验）',
        'module': 'uaf_r5_single_link', 'version': 'UAF-R5-L-20261226',
        'tree_sha256': 'f3e3d4428f5f6338380923925019b45eb06d15ed3f59bec59a09f63c1aa9a667'},
}

LOCAL_R6_STRATEGIES = {
    'uaf.r6.gauge_ue': {
        'id': 'uaf.r6.gauge_ue', 'mode': 'parent', 'name': 'R6', 'purpose': 'parent',
        'variant': 'GaugeUE', 'label': 'R6 · 历战种马',
        'module': 'uaf_r6_parent', 'version': 'UAF-R6-Parent-Lab-20261227',
        'tree_sha256': 'a4fb38dfc7c408ffe453ae8d1194af30e7876b4691bf8dd60dd14e2327213ba2',
    },
    'uaf.r61.gauge_ue': {
        'id': 'uaf.r61.gauge_ue', 'mode': 'parent', 'name': 'R6.1', 'purpose': 'parent',
        'variant': 'GaugeUE', 'label': 'R6.1 · 历战种马',
        'module': 'uaf_r61_parent', 'version': 'UAF-R6.1-Parent-Lab-20261227',
        'tree_sha256': '6ed30f21d26428bda2c785e62ba66028568998fe93b56b0d8b19c6c136721276',
    },
    'uaf.r65.gauge_ue': {
        'id': 'uaf.r65.gauge_ue', 'mode': 'parent', 'name': 'R6.5', 'purpose': 'parent',
        'variant': 'GaugeUE', 'label': 'R6.5 · 历战种马',
        'module': 'uaf_r65_parent', 'version': 'UAF-R6.5-Parent-Lab-20261228',
        'tree_sha256': '7f7361c937a4e33de5183adb3047970edb4309165d31c3d0af1c5fe753ffafc7',
    },
    'uaf.n1p0.gauge_ue': {
        'id': 'uaf.n1p0.gauge_ue', 'mode': 'parent', 'name': 'N1P0', 'purpose': 'parent',
        'variant': 'GaugeUE', 'label': '历战种马 N1',
        'module': 'uaf_n1p0_parent', 'version': 'UAF-N1P0-Parent-Lab-20261229',
        'tree_sha256': 'ea00f7978c522f508e052d071d07568e4c7e92d43a73b256685c5b63dc688d99',
    },
    'uaf.n1l.reserve': {
        'id': 'uaf.n1l.reserve', 'mode': 'regular', 'name': 'N1L', 'purpose': 'ace',
        'variant': 'Reserve', 'label': '战马 N1',
        'module': 'uaf_n1l_ace', 'version': 'UAF-N1-Lite-Ace-Pt-20270101-r4',
        'tree_sha256': 'ae0d1c185a04b6a9fcbd1b86c9e8a09a87b4cdf21f9892dc21bdbe4fee38eadd',
    },
}


def is_versioned_strategy(strategy_id):
    return strategy_id in LOCAL_R5_STRATEGIES or strategy_id in LOCAL_R6_STRATEGIES


def strategy_catalog():
    return json.loads(checked(DATA/'strategies.json'))


def resolve_strategy_spec(mode, strategy_id):
    local = (LOCAL_R3_STRATEGIES.get(strategy_id) or LOCAL_R5_STRATEGIES.get(strategy_id)
             or LOCAL_R6_STRATEGIES.get(strategy_id))
    if local is not None and local['mode'] == mode:
        return dict(local)
    catalog = strategy_catalog()
    rule = catalog['strategies'].get(mode)
    if rule is not None and rule['id'] == strategy_id:
        return dict(rule)
    raise ValueError('策略与方案用途不一致，请重新打开 UAF 单局')


# A frozen batch can span a release (including a wait for the daily refresh).
# This pin is never a StrategyChoices entry or an input to compile_request.
FROZEN_N1_VERSION = 'UAF-N1-Lite-Ace-Pt-20261231-r2'
_FROZEN_N1_TREE = '4b0a32e2a6eef3673be41b44e1259b07f519ec4cf50b12d6797f3d73435e11bf'


def uses_frozen_n1(plan):
    return (plan.get('mode') == 'regular' and plan.get('strategy_id') == 'uaf.n1l.reserve'
            and plan.get('strategy_version') == FROZEN_N1_VERSION)


def load_strategy(mode, strategy_id, *, frozen_version=None):
    if is_versioned_strategy(strategy_id):
        spec = resolve_strategy_spec(mode, strategy_id)
        core = Path(__file__).resolve().parents[1]
        frozen = strategy_id == 'uaf.n1l.reserve' and frozen_version == FROZEN_N1_VERSION
        if frozen:
            spec.update(version=FROZEN_N1_VERSION, tree_sha256=_FROZEN_N1_TREE)
            core = core / 'uaf_frozen' / 'r2'
        folder = core / spec['module']
        files = {f.relative_to(folder).as_posix(): sha256(f.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                 for f in folder.rglob('*') if f.suffix in ('.py', '.json') and f.is_file()}
        digest = sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if digest != spec['tree_sha256']:
            raise ValueError('UAF 策略文件不完整或版本混用')
        if frozen:
            from ..uaf_frozen.r2 import uaf_n1l_ace as engine
        elif spec['module'] == 'uaf_r5_single_link':
            from .. import uaf_r5_single_link as engine
        elif spec['module'] == 'uaf_n1p0_parent':
            from .. import uaf_n1p0_parent as engine
        elif spec['module'] == 'uaf_n1l_ace':
            from .. import uaf_n1l_ace as engine
        elif spec['module'] == 'uaf_r65_parent':
            from .. import uaf_r65_parent as engine
        elif spec['module'] == 'uaf_r61_parent':
            from .. import uaf_r61_parent as engine
        elif spec['module'] == 'uaf_r6_parent':
            from .. import uaf_r6_parent as engine
        else:
            from .. import uaf_r5_strategy as engine
        if engine.VERSION != spec['version'] or Path(engine.__file__).resolve().parent != folder:
            raise ValueError('UAF 本地策略版本不匹配')
        return engine, spec, digest
    local = LOCAL_R3_STRATEGIES.get(strategy_id)
    if local is not None and local['mode'] == mode:
        from .. import uaf_local_strategy
        return uaf_local_strategy, dict(local), uaf_local_strategy.VERSION
    catalog=strategy_catalog()
    rule=catalog['strategies'].get(mode)
    if rule is None or rule['id']!=strategy_id:
        raise ValueError('策略与方案用途不一致，请重新打开 UAF 单局')
    for filename,expected in catalog['package_files'].items():
        checked(Path(__file__).parent/'w2'/filename,expected)
    from . import w2
    return w2,rule,catalog['source_sha256']
