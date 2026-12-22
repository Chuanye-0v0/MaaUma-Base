"""Synthetic legacy snapshots and actual store/host calls; no devices or user data."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"
MISSING = "99.99_unavailable"
SS = "ss_sieve_cycle"
ACE = "ace_career_cycle"
DIRECT = "direct_career"
BOTH = "cut_then_career"
SIEVE = {"pre_debut": True, "allow_ready_five": True, "year1_min": 9}


@pytest.fixture
def api(tmp_path):
    with backend_imports(BACKEND):
        from core.career_workflow_library_v2_parts.recipes import _all_templates
        from core import career_workflow_library_v2 as v2
        from core import career_workflow as workflow
        from core import career_workflow_library as v1
        from scripts import career_workflow_host as host
        store = v2.BuildLibraryStore(tmp_path)
        store.path.parent.mkdir(parents=True)
        fake = SimpleNamespace(root=tmp_path, service=None, service_factory=None, cut_service_factory=None)

        def request(action, **values):
            return host.dispatch(fake, dict(action=action, request_id="isolation-test", **values), endpoint="offline")

        yield SimpleNamespace(store=store, request=request, v2=v2, v1=v1, workflow=workflow, templates=_all_templates)


def profile(api, mode_id, ident, *, name="Shared", options=None):
    document = api.templates()[mode_id]
    policies = deepcopy(document["policies"])
    if options is not None:
        policies["default"]["career_options"] = deepcopy(options)
    return {"id": mode_id, "name": mode_id, "document": document, "selected_profile_id": ident,
            "profiles": [{"id": ident, "name": name, "policies": policies, "node_parameters": {}}]}


def write_v1(api, *modes):
    data = {"schema_version": api.v1.SCHEMA, "selected_mode_id": modes[0]["id"],
            "revision": 5, "modes": list(modes)}
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    api.store.v1_path.write_bytes(raw)
    return raw


def opts(revision):
    return {"setup": {"character_id": "101001"}, "larc_policy": {
        "variant": "baseline", "revision": revision, "attribute_weights": {"stamina": 1.55},
        "after_target_credit": 0.67, "strategy22_params": {"late_far_surplus_ordinals": [63, 65]}}}


def build_for(lib, mid, pid):
    bid = lib["migration_meta"]["source_map"][f"{mid}/{pid}"]
    return next(b for b in lib["builds"] if b["id"] == bid)


@pytest.mark.parametrize("source", ["profile", "inherited", "legacy_document"])
def test_v1_unavailable_never_becomes_editable_default(api, source):
    direct = profile(api, DIRECT, "a", options=opts(MISSING))
    p = direct["profiles"][0]
    if source == "inherited":
        direct["document"]["policies"] = p.pop("policies")
        p["policies"] = {}
    elif source == "legacy_document":
        p["document"] = {"policies": p.pop("policies")}
        p["policies"] = {}
    good = profile(api, DIRECT, "b", name="Other", options=opts(api.v2._strategy_versions.CURRENT_REVISION))
    direct["profiles"].extend(good["profiles"])
    raw = write_v1(api, direct)
    payload = api.request("load_workflow_library_v2")
    lib = payload["library"]
    a, b = build_for(lib, DIRECT, "a"), build_for(lib, DIRECT, "b")
    assert a["recipe"]["larc_policy"] == opts(MISSING)["larc_policy"]
    assert a["id"] != b["id"]
    assert MISSING in " ".join(payload["warnings"])
    assert payload["document"][api.v2.PREVIEW_ONLY] == [MISSING]
    assert not api.store.path.exists() and api.store.v1_path.read_bytes() == raw
    assert api.request("validate_workflow_start", mode_id=DIRECT, build_id=b["id"])["ok"]
    from scripts.larc_umaa_host import PacerHost
    with patch.object(PacerHost, "start", side_effect=AssertionError("real start forbidden")) as start:
        for args in ({"build_id": a["id"]}, {"document": payload["document"]}):
            assert not api.request("validate_workflow_start", **args)["ok"]
            with pytest.raises(ValueError):
                api.request("start_workflow", **args)
        start.assert_not_called()
    b["name"] = "edited-other"
    lib["builds"].reverse()
    saved = api.request("save_workflow_library_v2", library=lib, mode_id=DIRECT, build_id=b["id"])
    assert api.store.v1_backup_path.read_bytes() == api.store.v1_path.read_bytes() == raw
    assert build_for(saved["library"], DIRECT, "a")["recipe"]["larc_policy"] == opts(MISSING)["larc_policy"]
    draft = api.store.load()
    build_for(draft, DIRECT, "a")["recipe"]["larc_policy"]["revision"] = api.v2._strategy_versions.CURRENT_REVISION
    api.store.save(draft)
    assert api.request("validate_workflow_start", build_id=a["id"])["ok"]


def test_v1_delete_missing_and_reject_new_unavailable_revision(api):
    write_v1(api, profile(api, DIRECT, "a", options=opts(MISSING)),
             profile(api, ACE, "b", name="other", options=opts("1.2")))
    draft = api.store.load()
    assert build_for(draft, DIRECT, "a")["recipe"]["larc_policy"]["revision"] == MISSING
    changed = deepcopy(draft)
    build_for(changed, DIRECT, "a")["recipe"]["larc_policy"]["revision"] = "99.98_unavailable"
    with pytest.raises(ValueError):
        api.store.save(changed)
    draft["builds"].remove(build_for(draft, DIRECT, "a"))
    api.store.save(draft)
    payload = api.store.payload()
    assert payload["selection_required"] and payload["document"] is None
    assert not payload["unavailable_revisions"]
    assert MISSING not in " ".join(payload["warnings"])


@pytest.mark.parametrize("field,first,second", [
    ("terminal_skills", True, False),
    ("mid_skill_learning", {"enabled": True}, {"enabled": False}),
    ("arc_policy", {"stage_policy": {"senior_arc": {"max_spend_pt": 1200}}}, {}),
    ("early_skill_allowlist", ["A", "B"], ["B"]),
    ("with_ramonu", False, True),
    ("mei_breaks", [1, 2], [3]),
    ("custom_races", "selectable", []),
])
def test_same_name_different_phase_options_compile_without_cross_talk(api, field, first, second):
    if field == "custom_races":
        from core.auto_trainer.larc_custom_race_catalog import _raw_catalog
        first = [next(k for k, v in _raw_catalog()["by_id"].items() if v["larc_selectable"])]
    modes = [profile(api, mid, str(i), options={field: v}) for i, (mid, v) in
             enumerate(((DIRECT, first), (ACE, second), (SS, first), (BOTH, second)))]
    write_v1(api, *modes)
    lib = api.store.load()
    for i, mode in enumerate(modes):
        mid = mode["id"]
        expected = api.v1._resolved(mode, mode["profiles"][0])["policies"]["default"]["career_options"]
        build = build_for(lib, mid, str(i))
        if mid == DIRECT:
            compiled = api.v2.compile_v2_document(build, mid)["policies"]["default"]
        else:
            with pytest.raises(ValueError):
                api.v2.compile_v2_document(build, mid)
            compiled = api.v2._preview_document(build, mid)["policies"]["default"]
        assert compiled["career_options"][field] == expected[field]
        assert field not in compiled["cut_options"]
    direct, sieve = build_for(lib, DIRECT, "0"), build_for(lib, SS, "2")
    assert direct["id"] != sieve["id"] and direct["recipe"] == sieve["recipe"]
    assert (direct["purpose_id"], sieve["purpose_id"]) == (DIRECT, SS)


def test_empty_alias_must_not_absorb_different_semantics(api):
    write_v1(api, profile(api, DIRECT, "a", options={"terminal_skills": False}),
             profile(api, ACE, "b"))
    lib = api.store.load()
    assert build_for(lib, DIRECT, "a")["id"] != build_for(lib, ACE, "b")["id"]


def test_cut_then_career_unknown_grow_snapshot_preserved_separately(api):
    item = profile(api, BOTH, "cut", options=opts(MISSING))
    p = item["profiles"][0]["policies"]["default"]
    p["cut_options"] = {"larc_policy": opts("2.3")["larc_policy"], "cut": {"character_id": "101001"}}
    write_v1(api, item)
    payload = api.store.payload()
    b = build_for(payload["library"], BOTH, "cut")
    assert b["recipe"]["larc_policy"] == opts("2.3")["larc_policy"]
    assert b["mode_settings"][BOTH]["grow_overrides"]["larc_policy"] == opts(MISSING)["larc_policy"]
    assert not api.request("validate_workflow_start", mode_id=BOTH, build_id=b["id"])["ok"]
    saved = api.store.save(payload["library"])
    assert build_for(saved, BOTH, "cut") == b
    assert api.store.payload()["selection_required"]
    with pytest.raises(ValueError):
        api.store.resolve()
    repaired = deepcopy(b)
    repaired["mode_settings"][BOTH]["grow_overrides"]["larc_policy"] = opts("1.2")["larc_policy"]
    preview = api.v2._preview_document(repaired, BOTH)
    assert not api.request("validate_workflow_start", document=preview)["ok"]
    policies = preview["policies"]["default"]
    assert policies["cut_options"]["larc_policy"]["revision"] == "2.3"
    assert policies["career_options"]["larc_policy"]["revision"] == "1.2"


def test_cut_then_career_explicit_default_front_does_not_inherit_grow(api):
    item = profile(api, BOTH, "cut", options=opts("1.2"))
    write_v1(api, item)
    api.store.save(api.store.load())
    compiled = api.v2._preview_document(api.store.load()["builds"][0], BOTH)["policies"]["default"]
    assert compiled["cut_options"]["larc_policy"] is None
    assert compiled["career_options"]["larc_policy"] == opts("1.2")["larc_policy"]


@pytest.mark.parametrize("state", ["missing", "disabled", "configured", "no_legacy"])
def test_ss_migration_is_idempotent_and_preserves_explicit_off(api, state):
    ms = api.v2.default_mode_settings()
    old = ms[SS]["ss_sieve"] = deepcopy(SIEVE)
    ace = ms[ACE]["ace_cycle"]
    if state in ("missing", "no_legacy"):
        ace.pop("ss_sieve")
    if state == "no_legacy":
        del ms[SS]
    if state == "configured":
        ace["ss_sieve"] = dict(old, year1_min=12)
    expected = {"missing": old, "disabled": None, "configured": dict(old, year1_min=12), "no_legacy": None}[state]
    build = {"id": "test", "name": "test", "recipe": opts("1.2"), "mode_settings": ms}
    api.store.save({"schema_version": api.v2.SCHEMA_V2, "selected_mode_id": ACE, "builds": [build]})
    lib = api.store.load()
    assert api.workflow.cycle_sieve_config(api.v2._preview_document(lib["builds"][0], ACE)) == expected
    assert not api.request("validate_workflow_start", build_id="test", mode_id=ACE)["ok"]
    archived = deepcopy(lib["builds"][0])
    lib["builds"][0]["mode_settings"][ACE]["ace_cycle"]["ss_sieve"] = None
    for _ in range(2):
        api.store.save(lib)
        lib = api.store.load()
        assert lib["builds"][0] == archived
        preview = api.v2._preview_document(archived, ACE)
        assert api.workflow.cycle_sieve_config(preview) == expected
        assert not api.request("validate_workflow_start", document=preview)["ok"]
        if state != "no_legacy":
            saved_ss = next(b for b in lib["builds"] if b["purpose_id"] == SS)
            assert saved_ss["mode_settings"][SS]["ss_sieve"] == old
            assert api.workflow.cycle_sieve_config(api.v2._preview_document(saved_ss, SS)) == old


def test_v1_real_ss_only_migrates_threshold_without_synthetic_ace_default(api):
    item = profile(api, SS, "ss", options=opts("1.2"))
    item["profiles"][0]["node_parameters"] = {"grow": {"ss_sieve": deepcopy(SIEVE)}}
    write_v1(api, item)
    payload = api.store.payload()
    b = build_for(payload["library"], SS, "ss")
    assert [plan["purpose_id"] for plan in payload["library"]["builds"]] == [SS]
    with pytest.raises(ValueError, match="用途不匹配"):
        api.v2._preview_document(b, ACE)
    with pytest.raises(ValueError):
        api.v2.compile_v2_document(b, SS)
    assert api.workflow.cycle_sieve_config(api.v2._preview_document(b, SS)) == SIEVE


@pytest.mark.parametrize("state", ["missing", "disabled", "own_rules", "own_continuation_null"])
def test_legacy_continuation_moves_only_with_real_inherited_sieve(api, state):
    settings = api.v2.default_mode_settings()
    settings[SS].update(ss_sieve=SIEVE, continuation={"enabled": False, "notify": False})
    settings[ACE]["ace_cycle"].pop("ss_sieve")
    if state == "disabled":
        settings[ACE]["ace_cycle"]["ss_sieve"] = None
    elif state == "own_rules":
        settings[ACE]["continuation"] = {"enabled": False, "notify": True}
    elif state == "own_continuation_null":
        settings[ACE]["continuation"] = None
    expected = deepcopy(settings[ACE])
    if state == "missing":
        expected["continuation"] = settings[SS]["continuation"]
    value = {"schema_version": api.v2.SCHEMA_V2, "selected_mode_id": ACE,
             "builds": [{"id": "b", "name": "Test", "recipe": opts("1.2"), "mode_settings": settings}]}
    saved = api.store.save(value)
    normalized = saved["builds"][0]["mode_settings"]
    assert normalized[ACE].get("continuation") == expected.get("continuation")
    sieve = next(b for b in saved["builds"] if b["purpose_id"] == SS)
    assert sieve["mode_settings"][SS]["continuation"] == settings[SS]["continuation"]
    assert api.store.load() == saved
    assert not api.request("validate_workflow_start", mode_id=ACE, build_id="b")["ok"]


def test_legacy_custom_profile_kept_unchanged_when_omitted_by_editor(api):
    custom = profile(api, DIRECT, "legacy", options=opts(MISSING))
    custom["id"] = "my-custom"
    raw = write_v1(api, custom)
    payload = api.store.payload()
    draft = payload["library"]
    assert payload["selection_required"] and payload["document"] is None
    old = deepcopy(draft["custom_modes"])
    with pytest.raises(ValueError):
        api.store.resolve()
    draft["custom_modes"] = []
    saved = api.store.save(draft)
    assert saved["custom_modes"] == old
    assert MISSING in " ".join(api.store.payload().get("warnings", []))
    assert api.store.v1_path.read_bytes() == raw


def test_split_grow_does_not_apply_unused_cut_only_residue(api):
    item = profile(api, BOTH, "split", options={})
    policy = item["profiles"][0]["policies"]["default"]
    policy["cut_options"].update(
        larc_policy=opts("1.2")["larc_policy"], terminal_skills=False, mei_breaks=[1, 2],
        arc_policy={"stage_policy": {}}, custom_races=[], with_ramonu=True,
        mid_skill_learning={"enabled": True}, early_skill_allowlist=["A"],
    )
    write_v1(api, item)
    api.store.save(api.store.load())
    compiled = api.v2._preview_document(api.store.load()["builds"][0], BOTH)["policies"]["default"]
    assert compiled["cut_options"]["larc_policy"] == opts("1.2")["larc_policy"]
    # An omitted grow policy retains the already frozen in-flight goal.
    assert compiled["career_options"].get("larc_policy") is None
    for key in api.v2.CAREER_PHASE_ONLY_KEYS:
        assert key not in compiled["career_options"]
        assert key not in compiled["cut_options"]


def test_grow_only_strategy_and_limits_remain_on_grow_side(api):
    item = profile(api, BOTH, "split", options={
        "strategy": "alpha", "failure_limit": 12, "running_style": "leader",
        "decision_preferences": {"bond": 1.2}, "terminal_skills": False,
    })
    write_v1(api, item)
    expected = api.v1._resolved(item, item["profiles"][0])["policies"]["default"]
    api.store.save(api.store.load())
    compiled = api.v2._preview_document(api.store.load()["builds"][0], BOTH)["policies"]["default"]
    for k, v in expected["career_options"].items():
        assert compiled["career_options"][k] == v
        assert k not in compiled["cut_options"]
        assert k not in compiled["cut_options"]["cut"]
    assert api.store.payload()["selection_required"]
    with pytest.raises(ValueError):
        api.store.resolve()


def test_preview_marker_also_blocks_core_cycle_preflight(api):
    write_v1(api, profile(api, ACE, "cycle", options=opts(MISSING)))
    build = api.store.load()["builds"][0]
    build["recipe"]["larc_policy"]["revision"] = "1.2"
    preview = api.v2._preview_document(build, ACE)
    preview[api.v2.PREVIEW_ONLY] = [MISSING]
    assert not api.workflow.validate_start_document(preview)["ok"]


@pytest.mark.parametrize("file,mode", [("career-settings.json", DIRECT), ("settings.json", "cut_preserve")])
def test_first_shared_library_save_preserves_unknown_slot_and_new_copy(api, file, mode):
    path = api.store.path.parent / file
    original = {"variant": "baseline", "revision": MISSING, "attribute_weights": {"speed": 1.1}}
    phase = "career" if mode == DIRECT else "cut"
    raw = json.dumps({"schema_version": f"uma.{phase}_panel_presets.v1", "selected_id": 1,
                      "slots": {"1": {"saved": True, "settings": {"larc_policy": original}}}}).encode()
    path.write_bytes(raw)
    payload = api.request("load_workflow_library_v2")
    assert payload["unavailable_revisions"] == [MISSING]
    lib = payload["library"]
    old = build_for(lib, mode, "legacy-1")
    assert old["recipe"]["larc_policy"] == original
    new = deepcopy(old)
    new.update(id="build_standard_copy", name="Standard copy", purpose_id=DIRECT, mode_settings={})
    new["recipe"]["larc_policy"]["revision"] = "2.3"
    lib["builds"].append(new)
    lib.update(selected_build_id=new["id"], selected_mode_id=DIRECT)
    saved = api.request("save_workflow_library_v2", library=lib)
    assert saved["build_id"] == new["id"]
    assert api.v2.PREVIEW_ONLY not in saved["document"]
    assert build_for(saved["library"], mode, "legacy-1")["recipe"]["larc_policy"] == original
    assert path.read_bytes() == raw


def test_previous_dlc_revision_is_native_without_session(api):
    catalog = json.loads((BACKEND / "core/auto_trainer/larc_open/catalog.json").read_bytes())
    revision = next(r["revision"] for r in catalog["ui_revisions"] if r["revision"].endswith("_rickey"))
    raw = write_v1(api, profile(api, DIRECT, "pearl", options=opts(revision)))
    rendered = api.request("load_workflow_library_v2")
    assert not rendered.get("unavailable_revisions")
    assert api.v2.PREVIEW_ONLY not in rendered["document"]
    assert build_for(rendered["library"], DIRECT, "pearl")["recipe"]["larc_policy"] == opts(revision)["larc_policy"]
    assert api.store.v1_path.read_bytes() == raw
    assert api.request("validate_workflow_start", mode_id=DIRECT, build_id=rendered["build_id"])["ok"]
