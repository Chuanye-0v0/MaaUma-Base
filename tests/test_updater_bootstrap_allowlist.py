from pathlib import Path

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]


def test_bootstrap_includes_component_modules():
    with backend_imports(ROOT / "backend", ("desktop",)):
        from desktop import maauma_updater_bootstrap

        modules = (ROOT / "backend/desktop/maauma_components_parts").glob("*.py")
        required = {module.relative_to(ROOT).as_posix() for module in modules}
        assert required
        assert required <= maauma_updater_bootstrap.ALLOWLIST
