"""Pinned UAF course data and the bundled W2 decision module."""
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


def strategy_catalog():
    return json.loads(checked(DATA/'strategies.json'))


def load_strategy(mode, strategy_id):
    catalog=strategy_catalog()
    rule=catalog['strategies'].get(mode)
    if rule is None or rule['id']!=strategy_id:
        raise ValueError('策略与方案用途不一致，请重新打开 UAF 单局')
    for filename,expected in catalog['package_files'].items():
        checked(Path(__file__).parent/'w2'/filename,expected)
    from . import w2
    return w2,rule,catalog['source_sha256']
