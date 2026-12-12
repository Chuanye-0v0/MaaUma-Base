"""Full account imports use the same per-account revision and lock as the library."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from hub import accounts


@pytest.fixture
def registry(tmp_path, monkeypatch):
    local = tmp_path / "local"
    parent = tmp_path / "library"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "isolated"))
    def dispatch(action, **kwargs):
        return accounts.dispatch({"action": "accounts." + action, "parent_library_root": str(parent), **kwargs}, storage_root=local)
    def path(aid):
        return accounts._parent_library_file(aid, parent)
    def snapshot():
        return {file.relative_to(tmp_path): file.read_bytes() for file in tmp_path.rglob("*.json")}
    return dispatch, path, snapshot


def bundle(aid=None, revision=987):
    return {"schema_version": "uma.account_bundle.v1", "account":{"id":aid} if aid else {},
            "support_box":{"cards":{}}, "uma_box":{"umas":{}},
            "parent_library":{"schema_version":"uma.parent_library.v1","library_id":"shared",
                              "name":"synthetic","revision":revision,"entries":[]}}


def prepare(dispatch, path):
    for aid in ("A","B"):
        assert dispatch("create",account_id=aid)["ok"]
        dest=path(aid)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(bundle(aid,5)["parent_library"]),encoding="utf8")
    assert dispatch("switch",account_id="A")["ok"]


def test_list_exposes_target_revisions(registry):
    dispatch,path,_=registry
    prepare(dispatch,path)
    assert {a["id"]:a["parent_revision"] for a in dispatch("list")["accounts"]}=={"default":0,"A":5,"B":5}


@pytest.mark.parametrize("case", ["switch", "stale", "busy", "unbound", "bad_existing"])
def test_conflict_is_before_all_persistent_writes(registry, case):
    dispatch,path,snapshot=registry
    prepare(dispatch,path)
    data = bundle()
    request={"expected_active_account_id":"A", "expected_parent_revisions":{"A":5,"B":5,"default":0}}
    if case=="switch":
        assert dispatch("switch", account_id="B")["ok"]
    elif case=="stale":
        data=bundle("B")
        path("B").write_text(json.dumps(bundle("B",6)["parent_library"]),encoding="utf8")
    elif case=="busy":
        path("A").with_suffix(".lock").write_bytes(b"held")
    elif case=="bad_existing":
        path("A").write_text("{",encoding="utf8")
    else:
        request={}
    before=snapshot()
    result=dispatch("bundle.import",bundle=data,label="must not mutate",**request)
    assert not result["ok"]
    assert snapshot()==before
    if case=="busy":
        assert path("A").with_suffix(".lock").read_bytes()==b"held"


def test_explicit_destination_then_bundle_owner_then_guarded_fallback(registry):
    dispatch,path,_=registry
    prepare(dispatch,path)
    assert dispatch("bundle.import",bundle=bundle("A"),target_account_id="B",
                    expected_active_account_id="A",expected_parent_revisions={"A":5,"B":5},activate=False)["ok"]
    assert json.loads(path("B").read_text(encoding="utf8"))["revision"]==6
    assert dispatch("bundle.import",bundle=bundle("B",1),activate=False)["ok"]
    assert json.loads(path("B").read_text(encoding="utf8"))["revision"]==7
    assert dispatch("bundle.import",bundle=bundle(),expected_active_account_id="A",expected_parent_revisions={"A":5})["ok"]
    assert json.loads(path("A").read_text(encoding="utf8"))["revision"]==6


def test_single_account_and_new_account_can_load_old_exports(registry):
    dispatch,path,_=registry
    data=bundle()
    del data["parent_library"]["revision"]
    assert dispatch("bundle.import",bundle=data)["ok"]
    assert json.loads(path("default").read_text(encoding="utf8"))["revision"]==1
    assert dispatch("bundle.import",bundle=data,target_account_id="new",expected_active_account_id="default",
                    expected_parent_revisions={"default":1})["ok"]
    assert json.loads(path("new").read_text(encoding="utf8"))["revision"]==1


@pytest.mark.parametrize("action", ["create", "bundle.import"])
def test_case_variant_cannot_share_windows_directory(registry,action):
    dispatch,path,snapshot=registry
    prepare(dispatch,path)
    before=snapshot()
    result=dispatch(action,**({"account_id":"a"} if action=="create" else {"bundle":bundle("a")}))
    assert not result["ok"] and snapshot()==before


def test_exception_releases_shared_lock(registry,monkeypatch):
    dispatch,path,_=registry
    prepare(dispatch,path)
    original=accounts._atomic_write_json
    def fail(filename,*args,**kwargs):
        if filename==path("A"):
            assert filename.with_suffix(".lock").is_file()
            raise OSError("simulated write error")
        return original(filename,*args,**kwargs)
    monkeypatch.setattr(accounts,"_atomic_write_json",fail)
    with pytest.raises(OSError,match="simulated write"):
        dispatch("bundle.import",bundle=bundle("A"))
    assert not path("A").with_suffix(".lock").exists()
