"""CN names and trainee variant lookup. Uses bundled reference data only."""
import json
from pathlib import Path
import runpy
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from hub import knowledge, uma_box

DATA = TOOLS / "data/knowledge"


def test_trainees_and_toolbox_share_display_names_and_variant_keys():
    runner = TOOLS.parent / "backend/core/autonomous_training/plant_roster.json"
    catalog = knowledge.catalog()
    current = json.loads((DATA / "roster.json").read_text("utf8"))
    staged = runpy.run_path(str(DATA / "stage.py"))["curated_roster"](runner, current)
    assert staged == current
    for row in current["records"]:
        uid = row["id"]
        outfit = catalog.costumes[uid]
        assert outfit["character_id"] == str(row["character_id"])
        assert outfit["names"]["zh_cn"] == row["outfit"]
        assert catalog.characters[outfit["character_id"]]["names"]["zh_cn"] == row["name"]
        for label in (row["outfit"], *row.get("outfit_aliases", [])):
            hit = uma_box._resolve_uma_catalog(name=row["name"], title=label)
            assert hit["uma_id"] == uid
            assert hit["title"] == row["outfit"]


@pytest.mark.parametrize("old, uid, current", [
    ("[奇迹的白星] 小栗帽", "100602", "奇迹的胜利之星 小栗帽"),
    ("【黄昏三人组】醒目飞鹰", "104602", "黄昏凯旋 醒目飞鹰"),
    ("[偿愿谢幕之花] 北部玄驹", "106803", "满愿终舞花 北部玄驹"),
    ("[MELTY GIFT]艾尼斯风神", "103102", "MELTY GIFT 艾尼风神"),
])
def test_old_titles_and_names_still_resolve_to_same_trainee(old, uid, current):
    catalog = knowledge.catalog()
    assert catalog.holder_ids(old) == [uid]
    matches = catalog.entity_items({"query": old, "kind": "costume"})["items"]
    assert [(i["id"], i["name"]) for i in matches] == [(uid, current)]
    assert uma_box._resolve_uma_catalog(full_name=old)["uma_id"] == uid


def test_old_dress_numbers_never_replace_an_existing_variant():
    catalog = knowledge.catalog()
    assert catalog.holder_ids("100646") == ["100602"]
    assert catalog.holder_ids("100102") == ["100102"]
    assert catalog.holder_ids("全国第一总大将") == ["100103"]
    assert catalog.holder_ids("RUN！乱！发射！！") == ["100702"]
    assert catalog.holder_ids("当红之星·荣兴之翠") == ["106702"]
    assert catalog.holder_ids("压轴主角·庆鹤之志") == ["106802"]
    assert catalog.holder_ids("真打・庆鹤之志") == ["106802"]
    assert catalog.holder_ids("满愿终舞花") == ["106803"]


def test_old_box_labels_render_without_mutating_stored_or_custom_text():
    old = dict(uma_id='104602', name='醒目飞鹰', title='黄昏三人组', full_name='[黄昏三人组] 醒目飞鹰')
    display = uma_box._enrich_item(old)
    assert display['title'] == '黄昏凯旋'
    assert display['full_name'] == '[黄昏凯旋] 醒目飞鹰'
    assert old['title'] == '黄昏三人组' and old['full_name'] == '[黄昏三人组] 醒目飞鹰'
    for custom in ('我的飞鹰', '[黄昏トライアンフ] スマートファルコン'):
        display = uma_box._enrich_item(dict(old, full_name=custom))
        assert display['full_name'] == custom
