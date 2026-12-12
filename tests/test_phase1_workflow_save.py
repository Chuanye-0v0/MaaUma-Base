"""Offline V2 storage and dispatch regressions. No device, live library or network."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"
MISSING = "99.99_unavailable"


def build(ident, revision):
    return {"id": ident, "name": ident, "recipe": {
        "setup": {"character_id": "101001", "character_name": "A"},
        "larc_policy": {"variant": "baseline", "revision": revision},
    }}


def policy(library, ident):
    return next(b for b in library["builds"] if b["id"] == ident)["recipe"]["larc_policy"]


class WorkflowSaveTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(backend_imports(BACKEND))
        from core.auto_trainer import larc_strategy_versions as versions
        from core.career_workflow_library_v2 import BuildLibraryStore, SCHEMA_V2
        from scripts import career_workflow_host

        self.current_revision = versions.CURRENT_REVISION
        self.workflow_host = career_workflow_host
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host = SimpleNamespace(root=Path(tmp.name), service=None)
        self.store = BuildLibraryStore(self.host.root)
        self.store.path.parent.mkdir(parents=True)
        self.library = {
            "schema_version": SCHEMA_V2, "revision": 5,
            "selected_build_id": "A", "selected_mode_id": "direct_career",
            "builds": [build("A", MISSING), build("B", self.current_revision)],
        }
        self.store.path.write_text(json.dumps(self.library), encoding="utf-8")

    def request(self, action, **params):
        return self.workflow_host.dispatch(self.host, dict(action=action, request_id="offline-test", **params),
                                      endpoint="offline")

    def read_disk(self):
        return json.loads(self.store.path.read_text(encoding="utf-8"))

    def test_preview_and_editable_snapshot_are_separate(self):
        before = self.store.path.read_bytes()
        payload = self.request("workflow_library_v2")
        self.assertIn(MISSING, " ".join(payload["warnings"]))
        self.assertEqual(policy(payload["library"], "A")["revision"], MISSING)
        self.assertEqual(policy(self.store.load(), "A")["revision"], MISSING)
        opts = payload["document"]["policies"]["default"]["career_options"]
        self.assertEqual(opts["larc_policy"]["revision"], self.current_revision)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_reorder_and_save_b_preserves_unavailable_a(self):
        draft = self.request("workflow_library_v2", build_id="B")["library"]
        draft["builds"].reverse()
        draft["builds"][0]["name"] = "B changed"
        saved = self.request("save_workflow_library_v2", library=draft, build_id="B")
        raw = self.read_disk()
        self.assertEqual(raw["revision"], 6)
        self.assertEqual(raw["builds"][0]["name"], "B changed")
        self.assertEqual(policy(raw, "A"), policy(self.library, "A"))
        self.assertEqual(policy(saved["library"], "A")["revision"], MISSING)
        with self.assertRaisesRegex(ValueError, "其他窗口更新"):
            self.store.save(draft)
        self.assertEqual(self.read_disk(), raw)

    def test_unknown_does_not_block_other_build(self):
        self.assertTrue(self.request("validate_workflow_start", build_id="B")["ok"])
        self.assertTrue(self.request("validate_workflow_start", document=self.store.payload(build_id="B")["document"])["ok"])
        with self.assertRaises(ValueError):
            self.store.resolve(build_id="A")

    def test_preflight_blocks_unresolved_id_and_explicit_preview(self):
        preview = self.store.payload()["document"]
        for request in ({"build_id": "A"}, {"document": preview}):
            with self.subTest(kind=next(iter(request))):
                result = self.request("validate_workflow_start", **request)
                self.assertFalse(result["ok"])
                self.assertTrue(result["errors"])

    def test_start_blocks_unresolved_id_and_explicit_preview_before_service(self):
        from scripts.larc_umaa_host import PacerHost
        self.host.service_factory = self.host.cut_service_factory = None
        preview = self.store.payload()["document"]
        with patch.object(PacerHost, "start", side_effect=AssertionError("must not start")) as start:
            for request in ({"build_id": "A"}, {"document": preview}):
                with self.subTest(kind=next(iter(request))), self.assertRaises(ValueError):
                    self.request("start_workflow", **request)
            start.assert_not_called()

    def test_explicit_repair_to_current_or_remove(self):
        draft = self.store.load()
        policy(draft, "A")["revision"] = self.current_revision
        repaired = self.store.save(draft)
        self.assertTrue(self.request("validate_workflow_start", build_id="A")["ok"])
        self.assertNotIn("warnings", self.store.payload())
        self.assertEqual(policy(self.read_disk(), "A")["revision"], self.current_revision)
        repaired["builds"] = repaired["builds"][1:]
        self.store.save(repaired)
        self.assertEqual(self.read_disk()["selected_build_id"], "B")

    def test_can_delete_unavailable_build(self):
        draft = self.store.load()
        draft["builds"].pop(0)
        self.store.save(draft)
        self.assertEqual([b["id"] for b in self.read_disk()["builds"]], ["B"])

    def test_reject_introducing_unknown_revision_or_invalid_fields(self):
        for case in ("new", "changed", "invalid"):
            with self.subTest(case=case):
                draft = deepcopy(self.library)
                if case == "new":
                    policy(draft, "B")["revision"] = MISSING
                elif case == "changed":
                    policy(draft, "A")["revision"] = "99.98_unavailable"
                else:
                    draft["builds"][1]["recipe"]["failure_limit"] = 101
                with self.assertRaises(ValueError):
                    self.store.save(draft)
                self.assertEqual(self.read_disk(), self.library)


if __name__ == "__main__":
    unittest.main()
