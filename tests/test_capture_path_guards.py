"""Only disposable test files under pytest's temporary directory are eligible."""
import time
from pathlib import Path

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
RESERVED = ("support-card-library", "Standalone-Panel", "DIST")


@pytest.mark.parametrize("backend", ["backend", "pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("name", RESERVED)
def test_capture_rolloff_excludes_reserved_directories(tmp_path, backend, name):
    with backend_imports(ROOT / backend):
        from core.screenshot_retention import CaptureStore

        parent = tmp_path / name / "captures"
        parent.mkdir(parents=True)
        image = parent / "123.png"
        image.write_bytes(b"test")
        for archive in (True, False):
            store = CaptureStore(parent, archive=archive)
            store.record(dict(page="loading", screenshot_path=str(image), frame_sha256="test"))
            store._remove(image)
            store.finish(True, {})
            assert image.read_bytes() == b"test"


@pytest.mark.parametrize("archive, adapter", [("public-tasks", "public_tasks"), ("seed-cycles", "seed_cycles")])
def test_archive_rechecks_exact_files_even_with_matching_tokens(tmp_path, archive, adapter):
    with backend_imports(ROOT / "backend"):
        from desktop.screenshot_archive import _token, apply

        root = tmp_path / "runs" / archive
        unit = root / "100"
        rows = []
        for name in (*RESERVED, "frames"):
            path = unit / name / "123.png"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"test")
            rows.append(dict(path=str(path), unit=str(unit), size=4, token=_token(path),
                             guards=[dict(path=str(unit), token=None)]))
        for row in rows:
            row["guards"][0]["token"] = _token(unit)
        result = apply(dict(root=str(root), adapter=adapter, candidates=rows, errors=[],
                            deadline_monotonic=time.monotonic() + 10))
        assert result["removed"] == 1
        assert not (unit / "frames/123.png").exists()
        assert all((unit / name / "123.png").exists() for name in RESERVED)