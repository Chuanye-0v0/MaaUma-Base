"""Exercise V2 compare-and-replace across separate local Python processes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


BACKEND = Path(__file__).resolve().parents[1] / "pacer" / "backend"


def wait_for(path):
    deadline = time.monotonic() + 20
    while not path.is_file():
        if time.monotonic() > deadline:
            raise TimeoutError(path)
        time.sleep(0.02)


def worker(root, name):
    sys.path.insert(0, str(BACKEND))
    from core import career_workflow_library_v2 as v2

    store = v2.BuildLibraryStore(root)
    draft = store.load()
    draft["builds"][0]["name"] = name
    write = v2._atomic_json

    def write_after_pause(path, value):
        (root / (name + ".at-replace")).touch()
        if name == "crash":
            os._exit(23)
        if name == "error":
            raise OSError("offline simulated write failure")
        if name == "first":
            wait_for(root / "release")
        write(path, value)

    v2._atomic_json = write_after_pause
    signal = root / (name + ".ready")
    signal.write_text(str(draft["revision"]), encoding="ascii")
    signal.replace(root / (name + ".loaded"))
    try:
        saved = store.save(draft)
        print("ok", saved["revision"])
    except ValueError as err:
        assert "其他窗口更新" in str(err), err
        print("conflict")
    except OSError as err:
        assert name == "error" and "simulated" in str(err)
        print("error")


def launch(root, name):
    return subprocess.Popen([sys.executable, "-B", "-X", "utf8", __file__, str(root), name],
                            cwd=root, text=True, encoding="utf-8", stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env={**os.environ, "MAAUMA_STRATEGY_PACK_DIR": "__NONE__"})


def collect(proc, code=0):
    try:
        out, err = proc.communicate(timeout=25)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert proc.returncode == code, err
    return out.strip()


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "runs" / "standalone-panel" / "career-workflow-library-v2.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema_version": "uma.career_workflow_library.v2", "revision": 5,
                                "selected_build_id": "a", "selected_mode_id": "direct_career",
                                "builds": [{"id": "a", "name": "Original", "recipe": {"setup": {}}}]}), encoding="utf-8")
    return path


def test_stale_save_conflicts_across_processes(tmp_path, library):
    # Pause the first process after validation but before atomic replacement.
    # A second editor can still load v5. Only one may publish v6.
    first = launch(tmp_path, "first")
    try:
        wait_for(tmp_path / "first.at-replace")
        second = launch(tmp_path, "second")
        wait_for(tmp_path / "second.loaded")
        assert (tmp_path / "second.loaded").read_text() == "5"
        try:
            second.wait(timeout=0.8)
        except subprocess.TimeoutExpired:
            pass
    finally:
        (tmp_path / "release").touch()
    assert collect(first) == "ok 6"
    assert collect(second) == "conflict"
    data = json.loads(library.read_text(encoding="utf-8"))
    assert data["revision"] == 6 and data["builds"][0]["name"] == "first"
    assert list(library.parent.iterdir()) == [library]


@pytest.mark.parametrize("kind", ["crash", "error"])
def test_exception_or_process_death_does_not_strand_lock(tmp_path, library, kind):
    original = library.read_bytes()
    assert collect(launch(tmp_path, kind), 23 if kind == "crash" else 0) == ("" if kind == "crash" else "error")
    assert (tmp_path / (kind + ".at-replace")).is_file()
    assert library.read_bytes() == original
    assert collect(launch(tmp_path, "recovered")) == "ok 6"
    assert json.loads(library.read_text(encoding="utf-8"))["builds"][0]["name"] == "recovered"
    assert list(library.parent.iterdir()) == [library]


if __name__ == "__main__":
    worker(Path(sys.argv[1]), sys.argv[2])
