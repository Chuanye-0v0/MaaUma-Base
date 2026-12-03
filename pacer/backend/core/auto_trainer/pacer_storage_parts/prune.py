"""Prune consumed captures after a normally completed attempt."""


def prune_completed_attempt(hooks, attempt_root, *, outcome='completed', dry_run=False):
    """Prune intermediate turn PNGs and large JSONs after a normal/screened attempt ends.

    Abnormal stops/failures are intentionally preserved for post-mortem triage.
    """
    report = {
        'schema_version': 'pacer.attempt_prune.v1',
        'status': 'skipped',
        'outcome': str(outcome or ''),
        'removed_files': 0,
        'removed_bytes': 0,
        'kept_protected_images': 0,
        'errors': 0,
    }
    if outcome not in hooks._PRUNE_NORMAL_OUTCOMES:
        report['status'] = 'skipped_abnormal_outcome'
        return report
    try:
        root = hooks.Path(attempt_root).absolute()
        if not hooks._io(root).is_dir() or hooks._linked(root):
            report['status'] = 'unavailable'
            return report
        # Ownership check: attempt_root must live under a runs directory with no reparse links.
        runs_ancestor = next((p for p in root.parents if p.name == 'runs'), None)
        if runs_ancestor is None or not hooks._owned_path(root, runs_ancestor, runs_ancestor):
            report['status'] = 'outside_runs'
            return report
        has_marker = (
            hooks._io(root / 'progress.json').is_file()
            or hooks._io(root / 'session/pacer_center_run.json').is_file()
            or any(hooks._io(p).is_dir() for p in hooks._glob(root, 'autonomous_*'))
        )
        if not has_marker:
            report['status'] = 'not_attempt_root'
            return report

        protected_images = set()
        terminal_state = hooks._read(root / 'session/larc_terminal_settlement.json')
        if isinstance(terminal_state, dict):
            rp = terminal_state.get('report_path')
            if isinstance(rp, str) and rp:
                rpath = hooks.Path(rp).absolute()
                if rpath.is_relative_to(root) and hooks._io(rpath).is_file():
                    trep = hooks._read(rpath)
                    if isinstance(trep, dict):
                        protected_images.update(hooks._refs(trep, rpath.parent, root))

        prune_roots = []
        for entry in hooks._glob(root, '*'):
            nm = entry.name
            if not hooks._io(entry).is_dir() or hooks._linked(entry):
                continue
            if nm in {'exports', 'review_exports', 'session', 'skill_policy'}:
                continue
            if nm.startswith('autonomous_'):
                for sub in hooks._glob(entry, '*'):
                    if not hooks._io(sub).is_dir() or hooks._linked(sub):
                        continue
                    if sub.name.startswith(('turn_', 'capture', 'training_review')):
                        prune_roots.append(sub)
            elif nm == 's':
                for batch in hooks._glob(entry, 'batch_*'):
                    if not hooks._io(batch).is_dir() or hooks._linked(batch):
                        continue
                    for subname in ('capture', 'transaction'):
                        sub = batch / subname
                        if hooks._io(sub).is_dir() and not hooks._linked(sub):
                            prune_roots.append(sub)
            elif nm == 'z':
                for sub in hooks._glob(entry, 'capture*'):
                    if hooks._io(sub).is_dir() and not hooks._linked(sub):
                        prune_roots.append(sub)
            elif nm.startswith(('cut_restart', 'ss_sieve_abandon')):
                prune_roots.append(entry)

        pruned_dirs = []
        for p_root in prune_roots:
            for item in hooks._rglob(p_root, '*'):
                if not hooks._io(item).is_file():
                    continue
                try:
                    if not hooks._owned_path(item, root, p_root):
                        continue
                    rel = item.relative_to(root)
                    if any(part in hooks._EXCLUDED or part == 'session' for part in rel.parts):
                        continue
                    resolved = item.resolve()
                    if resolved in protected_images:
                        report['kept_protected_images'] += 1
                        continue
                    suf = item.suffix.lower()
                    nm = item.name
                    is_target = (
                        suf in hooks._IMAGE
                        or nm in hooks._LARGE_JSON
                        or nm == 'capture_manifest.json'
                        or bool(hooks._PRUNE_JSON_RE.match(nm))
                    )
                    if not is_target:
                        continue
                    sz = hooks._io(item).stat().st_size
                    if not dry_run:
                        hooks._io(item).unlink()
                    report['removed_files'] += 1
                    report['removed_bytes'] += sz
                except OSError:
                    report['errors'] += 1
            pruned_dirs.append(p_root)

        if not dry_run:
            for p_root in pruned_dirs:
                for sub in sorted(hooks._rglob(p_root, '*'), key=lambda p: len(p.parts), reverse=True):
                    if hooks._io(sub).is_dir() and not hooks._linked(sub):
                        try:
                            if not any(hooks._io(sub).iterdir()):
                                hooks._io(sub).rmdir()
                        except OSError:
                            hooks._logger.debug("Could not remove an empty capture subdirectory", exc_info=True)
                if hooks._io(p_root).is_dir() and not hooks._linked(p_root):
                    try:
                        if not any(hooks._io(p_root).iterdir()):
                            hooks._io(p_root).rmdir()
                    except OSError:
                        hooks._logger.debug("Could not remove an empty capture directory", exc_info=True)
            session_dir = root / 'session'
            if hooks._io(session_dir).is_dir() and not hooks._linked(session_dir):
                receipt_path = session_dir / 'attempt_prune_receipt.json'
                try:
                    tmp = receipt_path.with_name(f'.attempt_prune.{hooks.uuid.uuid4().hex[:8]}.tmp')
                    hooks._io(tmp).write_text(
                        hooks.json.dumps({**report, 'status': 'pruned', 'recorded_at': int(hooks.time.time())},
                                   ensure_ascii=False, separators=(',', ':')),
                        encoding='utf-8',
                    )
                    hooks.os.replace(hooks._io(tmp), hooks._io(receipt_path))
                except OSError:
                    hooks._logger.debug("Could not write the optional attempt prune receipt", exc_info=True)
        report['status'] = 'dry_run' if dry_run else 'pruned'
    except Exception:
        report['errors'] += 1
        report['status'] = 'error'
    return report
