"""CN labels at the Pacer event picker boundary. No game or network access."""
from pathlib import Path

import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def catalog():
    root = Path(__file__).resolve().parents[1] / "pacer" / "backend"
    with backend_imports(root, ("core",)):
        from core.auto_trainer import larc_event_catalog as module
        yield module


def test_outfit_aliases_resolve_to_the_same_event_key(catalog):
    expected = "umaassistant:10f1a1cd9123a94f"
    original = catalog.event_catalog()[expected]
    for query in ("黄昏凯旋 全国泥地德比", "黄昏三人组 全国泥地德比赛后", "黄昏トライアンフ ジャパンダートダービー"):
        result = catalog.search_events(query)
        assert [row["key"] for row in result["events"]] == [expected]
        visible = result["events"][0]
        assert visible["label"] == "醒目飞鹰 · 黄昏凯旋 · 赛后 · 全国泥地德比"
        assert visible["options"] == original["options"]
        assert visible["story_id"] is None
    assert original["title"] == "ジャパンダートダービーの後に"
    assert "全国泥地德比" not in original["titles"]


def test_configured_key_lookup_preserves_variants_and_race_qualifiers(catalog):
    keys = ["umaassistant:02ebf15a099835cb", "umaassistant:06774145bbfaba97", "umaassistant:64381d5954978228"]
    results = {e["key"]: e for e in catalog.search_events(keys=keys)["events"]}
    assert results[keys[0]]["title"] == "新人战赛后：中心位☆"
    assert results[keys[1]]["title"] == "比赛胜利！（经典级11月上半起 · 第1名）"
    assert results[keys[1]]["title"] == results[keys[2]]["title"]
    assert results[keys[1]]["owner"] != results[keys[2]]["owner"]


def test_display_only_changes_for_known_character_outfits(catalog):
    owners, titles = catalog._panel_character_labels()
    assert len(owners) >= 157
    assert len(titles) >= 125
    changed = 0
    for row in catalog.event_catalog().values():
        shown = catalog._panel_event(row)
        if shown is row:
            continue
        assert row["source"] == "character_reference"
        assert {k for k in row if shown[k] != row[k]} <= {"label", "owner", "title", "search_text"}
        changed += shown["title"] != row["title"]
    assert changed >= 1014


def test_all_missing_outfit_aliases_stay_searchable_without_changing_ocr(catalog):
    import json
    root=Path(__file__).resolve().parents[1]
    roster=json.loads((root/'knowledge-tools/data/knowledge/roster.json').read_text(encoding='utf-8-sig'))
    display=catalog.load_character_cn_overlay()['panel_display']
    by_id={str(r['id']):r for r in roster['records']}
    owners,_=catalog._panel_character_labels()
    for jp,variant in display['owner_ids'].items():
        for name in by_id[variant].get('outfit_aliases',[]):
            assert catalog.title_key(name) in owners[jp][1]
