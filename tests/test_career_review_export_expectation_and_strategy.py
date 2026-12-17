from dataclasses import replace
from pathlib import Path

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def export():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        from core.auto_trainer import career_review_export
        yield career_review_export


def review_growth(export, observation):
    state = {"scenario_state": {"larc_growth_observation": observation}}
    return export._state(state)["growth"]


@pytest.mark.parametrize("text_key", ["text", "raw_text"])
def test_quarantined_growth_exports_only_compact_read_evidence(export, text_key):
    quarantine = {"reason": "below_high_water", "raw": 7.1, "high_water": 67.1}
    observation = {
        "status": "accepted", "adaptation_points": 325,
        "expectation_quarantine": {**quarantine, "image": "unused"},
        "evidence": {"expectation": {
            text_key: "7.1％", "confidence": .99, "read_mode": "same_frame_agreement",
            "attempts": 2, "roi": [1, 2, 3, 4], "source_frame_sha256": "a" * 64,
            "reread": {"path": "frames/menu.png"}, "image": "unused",
        }},
    }
    assert review_growth(export, observation) == {
        "status": "accepted", "adaptation_points": 325, "expectation_quarantine": quarantine,
        "expectation_read_mode": "same_frame_agreement",
        "expectation_evidence": {"read_mode": "same_frame_agreement", "raw_text": "7.1％",
                                 "attempts": 2, "confidence": .99},
    }


def test_older_growth_schema_is_preserved(export):
    growth = {"status": "accepted", "expectation": 33., "expectation_percent": 33.,
              "supporter_points": 750, "adaptation_points": 250}
    assert review_growth(export, growth) == growth
    assert review_growth(export, None) == {}
    assert review_growth(export, {"expectation_quarantine": {"reason": "same_frame_conflict"}}) == {
        "expectation_quarantine": {"reason": "same_frame_conflict"}}


@pytest.mark.parametrize("invalid", ["frames/menu.png", "a" * 64, "data:image/png,unused"])
def test_free_text_and_nested_evidence_do_not_enter_bundle(export, invalid):
    evidence = {"read_mode": invalid, "raw_text": invalid, "confidence": {"path": invalid},
                "attempts": [{"sha256": invalid}]}
    growth = review_growth(export, {"expectation": 32., "evidence": {"expectation": evidence}})
    assert growth["expectation"] == 32.
    assert "expectation_read_mode" not in growth
    assert not growth.get("expectation_evidence", {}).get("raw_text")
    assert invalid not in repr(growth)


def test_strategy_identity_uses_active_public_params(export, monkeypatch):
    from core.auto_trainer import larc_strategy_params as params, larc_strategy_versions as versions

    # The public suite runs without an installed strategy pack.
    revision = "9.9.2"  # Synthetic extension, independent of installed presets.
    preset = replace(params.DEFAULT_PARAMS, revision=revision, preset_id="synthetic_review_test",
                     policy_version="synthetic_review_test_preview", v292_preniel_fallback_only=True,
                     v292_first_camp_entry_band_scale=.5)
    monkeypatch.setitem(params.PRESET_REGISTRY, revision, preset)
    monkeypatch.setitem(versions.REVISION_POLICY_VERSIONS, revision, preset.policy_version)
    monkeypatch.setitem(versions.REVISION_PRESETS, revision, preset.preset_id)
    policy = {"variant": "baseline", "revision": revision}
    goal = {"scenario": "larc", "larc_policy": policy}
    assert export._strategy_identity(goal) == {
        "revision": revision, "strategy_preset": preset.preset_id, "policy_version": preset.policy_version,
        "behavior_base_revision": "1.7.26.3", "v292_preniel_fallback_only": True,
        "v292_first_camp_entry_band_scale": .5,
    }
    policy["strategy22_params"] = {"v292_preniel_fallback_only": False, "v292_first_camp_entry_band_scale": .75}
    identity = export._strategy_identity(goal)
    assert identity["v292_preniel_fallback_only"] is False
    assert identity["v292_first_camp_entry_band_scale"] == .75


def test_strategy_identity_tolerates_unknown_and_malformed_goals(export):
    assert export._strategy_identity(None) is None
    assert export._strategy_identity({"scenario": "larc"}) is None
    assert export._strategy_identity({"scenario": "larc", "larc_policy": {
        "variant": "baseline", "revision": "unavailable"}}) is None
    policy = {"variant": "baseline", "revision": "2.2",
              "strategy22_params": {"first_exp_entry_band": ["invalid", 96.]}}
    assert export._strategy_identity({"scenario": "larc", "larc_policy": policy}) == {
        "revision": "2.2", "strategy_preset": "unified_v2_2",
        "policy_version": "larc_unified_v2_2_preview", "behavior_base_revision": "1.7.26.3",
    }
