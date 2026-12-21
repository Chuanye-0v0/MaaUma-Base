"""Build-first workflow configuration library (V2).

Primary user entity is a named Build ('培养方案', owning trainee, deck,
targets, strategy revision, races, skills, event preferences, AI/failure limits).
Each Build owns one scenario and purpose. Old shared builds are expanded
only for purposes that carry user settings or have evidence of actual use.

At runtime and preflight validation, any (build, mode_id) compiles deterministically
into an immutable `uma.career_workflow.v1` execution document without altering
v1 `normalize()` semantics or breaking in-flight `runs/`.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
from core.auto_trainer import larc_strategy_versions as _strategy_versions
from core.auto_trainer.ace_graduation import normalize_ace_cycle
from core.career_execution_guard import ADVANCED_MESSAGE, SCENARIO_MESSAGE, require_mode
from core.career_workflow import (
    ACE_CYCLE_MODE,
    PREVIEW_ONLY,
    SS_SIEVE_MODE,
    normalize as normalize_document,
    normalize_ss_sieve,
    templates as workflow_templates,
)
from core.career_workflow_library import (
    LEGACY_WORKFLOW,
    LIBRARY as LIBRARY_V1,
    LibraryStore,
    _read as _read_json_obj,
    _resolved as _resolve_v1_profile,
    deepmerge,
    normalize_library as normalize_library_v1,
)
from .career_workflow_library_v2_parts.compiler import (
    _compile_career_options,
    _compile_cut_options,
    _preview_document,
    compile_v2_document,
)
from .career_workflow_library_v2_parts.typed_plans import (
    TYPED_BACKUP, import_plan, migrate_shared_builds, needs_migration,
    preserve_hidden, purpose_id, scope, unused_name,
)
from .career_workflow_library_v2_parts.migration import (
    _slug_build_id,
    _missing_revisions,
    _policy_slots,
    _sanitize_unregistered_revisions,
    _validate_editable,
    _v1_for_migration,
    is_empty_skeleton_recipe,
    migrate_v1_to_v2,
    normalize_library_v2,
    recipe_fingerprint,
)
from .career_workflow_library_v2_parts.recipes import (
    BUILTIN_MODES,
    BUILTIN_MODE_IDS,
    BUILTIN_MODE_NAMES,
    CAREER_PURPOSES,
    CAREER_MODE_ONLY_KEYS,
    CAREER_PHASE_ONLY_KEYS,
    CUT_INNER_MODE_ONLY_KEYS,
    CUT_INNER_SHARED_KEYS,
    DOC_RESERVED_KEYS,
    LIBRARY_V2,
    MODE_SHORT_SUFFIX,
    RECIPE_TOP_KEYS,
    SCHEMA_V2,
    SETUP_KEYS,
    V1_BACKUP,
    _MIGRATION_PRIORITY,
    _mode_catalog,
    _clean_cycle_budget,
    _clean_setup_from_dict,
    _coerce_int_opt,
    _extract_career_phase_recipe,
    _extract_cut_phase_recipe_and_params,
    _graph_signature,
    _strip_phase_horizon,
    builtin_templates,
    default_mode_settings,
    extract_from_v1_document,
    same_builtin_topology,
    scenario_id,
    visible_modes,
)


@contextmanager
def _save_lock(path: Path):
    """Serialize read/compare/backup/replace, including first creation.

    The JSON file itself is replaced so locking its handle would protect the
    wrong object. Neither OS primitive needs a persistent lock file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt':
        import fcntl
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            yield
        finally:
            os.close(directory)
        return

    import ctypes
    from ctypes import wintypes
    from hashlib import sha256

    key = sha256(os.fsencode(os.path.normcase(path.resolve()))).hexdigest()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, 'Global\\MaaUma.Workflow.' + key)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        status = kernel.WaitForSingleObject(handle, 15000)
        if status == 0x102:  # WAIT_TIMEOUT
            raise ValueError('其他窗口正在保存培养方案库，请稍后刷新后再保存。')
        if status not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def _atomic_write_bytes(path: Path, raw: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb', dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _atomic_json(path: Path, value: object) -> None:
    raw = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
    _atomic_write_bytes(path, raw)


def _v1_selection(custom_modes: list[dict], mode_id: str, profile_id: str | None) -> tuple[dict, dict]:
    mode = next((m for m in custom_modes if m.get('id') == mode_id), None)
    if mode is None:
        raise ValueError('自定义流程模式不存在。')
    profiles = mode.get('profiles') or []
    pid = mode.get('selected_profile_id') if profile_id is None else profile_id
    profile = next((p for p in profiles if p.get('id') == pid), None)
    if profile is None and profile_id is None and profiles:
        profile = profiles[0]
    if profile is None:
        raise ValueError('该流程的命名配置不存在。')
    return mode, profile


def _editable_library(value, *, existing=None):
    # Expand before indexing unavailable revisions, so each new sibling
    # preserves its own original strategy, even after a partial repair.
    return _validate_editable(migrate_shared_builds(value), normalize_library_v2,
                              existing=migrate_shared_builds(existing))


class BuildLibraryStore:
    """Build-first V2 library storage. `.load`/`.resolve`/`.payload` are strictly read-only."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / LIBRARY_V2
        self.v1_path = self.root / LIBRARY_V1
        self.v1_backup_path = self.root / V1_BACKUP
        self.typed_backup_path = self.path.with_name(TYPED_BACKUP)
        self._last_load_warnings: list[str] = []

    def _has_any_v1_source(self) -> bool:
        panel = self.v1_path.parent
        return (
            self.v1_path.is_file()
            or (panel / 'career-settings.json').is_file()
            or (panel / 'settings.json').is_file()
            or (self.root / LEGACY_WORKFLOW).is_file()
        )

    def _initial_v2(self, initial_policies=None) -> dict:
        v1_store = LibraryStore(self.root)
        v1_initial = v1_store._initial(initial_policies)
        # No saved V1 rows here. The old wizard synthesized five unedited
        # templates from the same preferences; only seed the ordinary plan.
        v1_initial['modes'] = [m for m in v1_initial['modes'] if m['id'] == 'direct_career']
        v1_initial['selected_mode_id'] = 'direct_career'
        v2 = migrate_v1_to_v2(v1_initial)
        v2.setdefault('migration_meta', {})['migrated_from_schema'] = 'initial'
        return v2

    def load(self, initial_policies=None) -> dict:
        self._last_load_warnings = []
        value = _read_json_obj(self.path)
        if value is not None:
            result, missing = _editable_library(value)
        elif self.v1_path.is_file():
            # Migrate the real profiles, before the legacy reader synthesizes
            # cycle modes. Otherwise an artificial ACE null can hide an old SS.
            result = _v1_for_migration(_read_json_obj(self.v1_path))
            missing = sorted(set(_missing_revisions(result).values()))
        elif self._has_any_v1_source():
            try:
                v1_loaded = LibraryStore(self.root).load(initial_policies)
            except ValueError:
                if initial_policies is None:
                    raise
                v1_loaded = LibraryStore(self.root).load(None)
            result = migrate_v1_to_v2(v1_loaded)
            missing = sorted(set(_missing_revisions(result).values()))
        else:
            return self._load_initial(initial_policies)
        if missing:
            self._last_load_warnings.append(
                f"部分方案的策略暂不可用（{'、'.join(missing)}）。原配置已保留。"
                "可切换方案，或选中受影响的方案后点击「复制并改用 2.3」。"
            )
        return result

    def _load_initial(self, initial_policies):
        try:
            return self._initial_v2(initial_policies)
        except ValueError:
            if initial_policies is None:
                raise
            return self._initial_v2(None)

    def _current_disk_revision(self) -> int:
        existing_v2 = _read_json_obj(self.path)
        if isinstance(existing_v2, dict):
            rev = existing_v2.get('revision', 0)
            return rev if type(rev) is int and rev >= 0 else 0
        existing_v1 = _read_json_obj(self.v1_path)
        if isinstance(existing_v1, dict):
            rev = existing_v1.get('revision', 0)
            return rev if type(rev) is int and rev >= 0 else 0
        return 0

    def save(self, library: dict, *, backup_reason: str | None = None) -> dict:
        with _save_lock(self.path):
            return self._save_locked(library, backup_reason)

    def _save_locked(self, library, backup_reason):
        disk_rev = self._current_disk_revision()
        existing_v2 = _read_json_obj(self.path)
        has_existing = existing_v2 is not None or self.v1_path.is_file()
        if has_existing and isinstance(library, dict):
            client_rev = library.get('revision', 0)
            if type(client_rev) is not int or client_rev != disk_rev:
                raise ValueError(
                    f'培养方案库已被其他窗口更新（磁盘 v{disk_rev}，提交 v{client_rev}），请刷新后再保存。'
                )
        existing = self.load() if existing_v2 is not None or self._has_any_v1_source() else None
        library = preserve_hidden(migrate_shared_builds(library), existing)
        value, _ = _editable_library(library, existing=existing or {})
        value['revision'] = disk_rev + 1

        # Preserve exact byte-for-byte backup of pre-V2 library before first V2 write.
        if self.v1_path.is_file() and not self.v1_backup_path.is_file():
            _atomic_write_bytes(self.v1_backup_path, self.v1_path.read_bytes())
        if needs_migration(existing_v2) and not self.typed_backup_path.exists():
            _atomic_write_bytes(self.typed_backup_path, self.path.read_bytes())

        if isinstance(backup_reason, str) and backup_reason.strip() and self.path.is_file():
            safe_reason = re.sub(r'[^0-9A-Za-z_-]+', '-', backup_reason.strip()).strip('-')
            if safe_reason:
                stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
                backup_dir = self.root / 'backup' / f'{safe_reason}-{stamp}'
                idx = 1
                while backup_dir.exists():
                    idx += 1
                    backup_dir = self.root / 'backup' / f'{safe_reason}-{stamp}-{idx}'
                backup_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.path, backup_dir / self.path.name)

        _atomic_json(self.path, value)
        return deepcopy(value)

    def resolve(
        self,
        mode_id=None,
        build_id=None,
        profile_id=None,
        *,
        library=None,
        initial_policies=None,
    ) -> dict:
        lib = self.load(initial_policies) if library is None else _editable_library(library)[0]
        return self._resolve_selected(lib, mode_id, build_id, profile_id)

    @staticmethod
    def _purpose(lib, mode_id, build_id):
        if mode_id is not None:
            return mode_id
        if build_id is None:
            return lib['selected_mode_id']
        build = next((b for b in lib['builds'] if b['id'] == build_id), None)
        if build is None:
            raise ValueError('所选培养方案不存在：' + str(build_id))
        return purpose_id(build)

    @staticmethod
    def _resolve_selected(lib, mode_id, build_id, profile_id, *, preview=False):
        """Resolve exactly the selected document. Preview and startup have separate guards."""
        eff_mode = BuildLibraryStore._purpose(lib, mode_id, build_id)
        if eff_mode in BUILTIN_MODE_NAMES:
            eff_build = lib['selected_build_id'] if build_id is None else build_id
            build = next((b for b in lib['builds'] if b['id'] == eff_build), None)
            if build is None:
                raise ValueError('所选培养方案不存在：' + str(eff_build))
            return (_preview_document if preview else compile_v2_document)(build, eff_mode)
        if not preview:
            require_mode(eff_mode)
        mode, profile = _v1_selection(lib.get('custom_modes') or [], eff_mode, profile_id)
        document = _resolve_v1_profile(mode, profile)
        for policy in document.get('policies', {}).values():
            # Keep original custom data editable, but never carry its old
            # reroll budget into a newly compiled non-parent workflow.
            policy.get('career_options', {}).pop('factor_plan', None)
        scenario = scenario_id(document)
        if not preview and scenario == 'uaf':
            raise ValueError(SCENARIO_MESSAGE)
        document.update(scenario_id=scenario, purpose_id=eff_mode)
        return document

    def payload(self, mode_id=None, build_id=None, profile_id=None, *, initial_policies=None) -> dict:
        lib = self.load(initial_policies)
        advanced, modes, templates = _mode_catalog()
        eff_mode = self._purpose(lib, mode_id, build_id)
        eff_build = lib['selected_build_id'] if build_id is None else build_id
        warnings = list(self._last_load_warnings)
        if not advanced and eff_mode not in CAREER_PURPOSES:
            if mode_id is not None or build_id is not None:
                raise ValueError(ADVANCED_MESSAGE)
            warnings.append('已保留原方案。请选择当前可用的方案后再启动。')
            return {
                'library': lib, 'document': None, 'mode_id': None, 'scenario_id': None,
                'build_id': None, 'profile_id': None, 'selection_required': True,
                'advanced_available': False, 'builtin_modes': modes, 'builtin_templates': templates,
                'warnings': warnings, 'unavailable_revisions': sorted(set(_missing_revisions(lib).values())),
            }
        try:
            document = self._resolve_selected(lib, eff_mode, eff_build, profile_id, preview=True)
        except ValueError as err:
            if 'larc_policy_revision_unknown' not in str(err):
                raise
            preview, missing = _sanitize_unregistered_revisions(lib)
            document = self._resolve_selected(preview, eff_mode, eff_build, profile_id, preview=True)
            document[PREVIEW_ONLY] = missing
        if document['scenario_id'] == 'uaf':
            warnings.append(SCENARIO_MESSAGE)
        eff_profile = None
        if eff_mode not in BUILTIN_MODE_NAMES:
            mode, profile = _v1_selection(lib.get('custom_modes') or [], eff_mode, profile_id)
            eff_profile = profile['id']
        result = {
            'library': lib,
            'document': document,
            'mode_id': eff_mode,
            'advanced_available': advanced,
            'scenario_id': document['scenario_id'],
            'build_id': eff_build,
            'profile_id': eff_profile,
            'builtin_modes': modes,
            'builtin_templates': templates,
        }
        if warnings:
            result['warnings'] = warnings
        if self._last_load_warnings:
            result['unavailable_revisions'] = sorted(set(_missing_revisions(lib).values()))
        return result


def create_build_from_preset(
    preset_build: dict,
    *,
    name: str | None = None,
    existing_names: set[str] | None = None,
    preserve_support_deck: int | str | None = None,
) -> dict:
    """Materialize an isolated V2 Build dict from an external template without mutating the source."""
    if not isinstance(preset_build, dict):
        raise ValueError("培养方案模板应为 JSON 对象。")
    copied = deepcopy(preset_build)
    copied.pop("legacy_slots", None)
    copied["scenario_id"] = scenario_id(copied)

    base_name = str(name or copied.get("name") or "扩展包培养方案").strip() or "扩展包培养方案"

    copied["id"] = "build_" + uuid.uuid4().hex[:12]
    copied["name"] = unused_name(base_name, existing_names or ())

    recipe = copied.get("recipe")
    if not isinstance(recipe, dict):
        recipe = {"setup": {}}
        copied["recipe"] = recipe
    setup = recipe.get("setup")
    if not isinstance(setup, dict):
        setup = {}
        recipe["setup"] = setup
    if preserve_support_deck is not None:
        setup["support_deck"] = preserve_support_deck

    return import_plan(copied)


def prepare_import(library, preset_build, *, name=None, preserve_current_deck=False):
    """Single path for the dry-run and real named-preset import."""
    new_build = create_build_from_preset(preset_build, name=name)
    group = scope(new_build)
    previous = library.get("selected_build_id")
    used = set()
    for current in library.get("builds", []):
        if scope(current) == group:
            used.add(current["name"])
        if preserve_current_deck and current["id"] == previous:
            slot = (current["recipe"].get("setup") or {}).get("support_deck")
            if slot is not None:
                new_build["recipe"]["setup"]["support_deck"] = slot
    new_build["name"] = unused_name(new_build["name"], used)
    return new_build


def append_build_preset_to_store(
    store: BuildLibraryStore,
    preset_build: dict,
    *,
    name: str | None = None,
    select: bool = True,
    preserve_current_deck: bool = False,
) -> tuple[dict, dict]:
    """Append a preset Build as a brand-new Build inside ``store`` (preserving existing builds)."""
    library = store.load()
    new_build = prepare_import(library, preset_build, name=name, preserve_current_deck=preserve_current_deck)
    candidate = deepcopy(library)
    candidate.setdefault("builds", []).append(new_build)
    if select:
        candidate["selected_build_id"] = new_build["id"]
        candidate["selected_mode_id"] = new_build["purpose_id"]
    saved = store.save(candidate)
    created = next(b for b in saved["builds"] if b["id"] == new_build["id"])
    return saved, created
