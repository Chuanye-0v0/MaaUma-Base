"""Reach the home menu and verify the friend badge before opening the chooser."""


def open_from_home(op, expected_menu):
    run_id = op.run_id
    turn = op.turn
    route = op.route
    candidate = op.candidate
    report = op.report
    session_path = op.session_path
    pending_at_start = op.pending_at_start

    report["stage"] = "connecting"
    if not op.frames.connect():
        raise ValueError("mei_outing_adb_connect_failed")
    report["stage"] = "initial_capture"
    path, image, source = op.capture()
    if candidate is not None:
        checked = op.router.training.check(path)
        report["training_precheck"] = op.hooks.asdict(checked)
        if not checked.accepted:
            from core.auto_trainer.larc_ss_information_probe import _close_only_navigation
            from core.auto_trainer.larc_preview_text import default_local_reader
            ss_close = _close_only_navigation(image)
            if ss_close is not None and ss_close.get("page_verified") and ss_close.get("close") is not None:
                need_resync = (
                    route.status.value != "mismatch"
                    and (
                        (route.expected_next_states and "larc_ss_information" not in route.expected_next_states)
                        or (not route.expected_next_states and route.current_state not in (None, "larc_ss_information"))
                    )
                )
                op.tap(
                    "mei_outing.close_ss_info",
                    [int(ss_close["close"][0]), int(ss_close["close"][1])],
                    "larc_ss_information",
                    ("training_menu",),
                    path,
                    source,
                    resync=need_resync,
                    supplied_text=ss_close["verified_text"] if default_local_reader(op.router.safety) else None,
                )
                report["closed_ss_information"] = {"close": list(ss_close["close"])}
                for retry_idx in range(3):
                    path, image, source = op.capture()
                    checked = op.router.training.check(path)
                    report["training_precheck"] = op.hooks.asdict(checked)
                    if checked.accepted:
                        break
                    if retry_idx < 2:
                        op.router.sleep(.35)
            if not checked.accepted:
                raise ValueError("mei_outing_training_entry_unverified")
        x, y = op.hooks.CoordinateConfig().point("training_menu", "back")
        op.tap("mei_outing.back_to_menu", [round(x*image.shape[1]/1440), round(y*image.shape[0]/2560)],
            "training_menu", ("main_menu",), path, source)
        path, image, source = op.capture()
    for attempt in range(4):
        report["stage"] = "main_menu"
        if op.handoff_event("before_open", image, source):
            return report
        try:
            menu = op.read_menu(path)
            nav = op.read_nav(image)
            break
        except ValueError:
            if attempt == 3:
                raise
            op.router.sleep(.35)
            path, image, source = op.capture()
    expected = candidate.get("menu_snapshot") if candidate is not None else expected_menu
    if op.hooks.menu_identity_conflicts(expected,menu):
        raise ValueError('mei_outing_identity_changed')
    if expected is not None and not op.hooks.menu_information_matches(expected,menu):
        comparison = {'schema_version': 'larc.outing_menu_comparison.v1',
            'run_session_id': run_id, 'turn_index': turn, 'observations': []}
        report['menu_identity_comparison'] = comparison
        def record_menu():
            comparison['observations'].append({'source_sha256': source['sha256'],
                **op.hooks.menu_information_diff(expected, menu)})
        record_menu()
        safe_recollect = op.hooks.menu_recollection_allowed(report, op.session, pending_at_start=pending_at_start)
        # The first home frame after a confirmed outing can still show the
        # old countdown. Read again without reopening the chooser or tapping.
        pending = op.session.data.get('pending') or {}
        prior_tap = (pending.get('tap_performed') is True and pending.get('turn_index') == turn - 1)
        if candidate is None and not report['steps'] and (safe_recollect or prior_tap):
            comparison['reobserved'] = True
            for retry in range(2):
                op.router.sleep(1.0)
                path, image, source = op.capture()
                if op.handoff_event('before_open', image, source):
                    return report
                try:
                    menu = op.read_menu(path)
                    nav = op.read_nav(image)
                except ValueError as exc:
                    if retry or str(exc) not in {'mei_outing_main_menu_unverified',
                                                'mei_outing_main_menu_unverified_or_overseas'}:
                        raise
                    continue
                record_menu()
                if op.hooks.menu_identity_conflicts(expected, menu):
                    raise ValueError('mei_outing_identity_changed')
                if op.hooks.menu_information_matches(expected, menu):
                    break
                if prior_tap:
                    if op.hooks.MeiOutingSession.load(session_path, run_id).data != op.session.data:
                        raise ValueError('mei_outing_replan_input_unverified')
                    try:
                        advanced = op.session.confirm_return(menu, source)
                    except ValueError as exc:
                        if str(exc) != 'mei_outing_return_did_not_advance':
                            raise
                        continue
                    if advanced:
                        op.session.save(session_path)
                        comparison['prior_return_confirmed'] = True
                        return op.handoff_menu('mei_outing_menu_recollect', menu, path, source)
        unchanged_session = op.hooks.MeiOutingSession.load(session_path, run_id).data == op.session.data
        if not op.hooks.menu_information_matches(expected,menu) or not unchanged_session:
            same_position = op.hooks.same_career_position(expected, menu)
            comparison.update(same_career_position=same_position, session_unchanged=unchanged_session)
            if safe_recollect and unchanged_session and not op.hooks.menu_identity_conflicts(expected,menu):
                # Discard this candidate. The existing caller/outer page
                # handoff builds a fresh plan; this route does not Open,
                # select, consume a turn, acknowledge or edit its ledger.
                return op.recollect('mei_outing_menu_recollect',menu,path,source)
            raise ValueError("mei_outing_main_menu_changed")
        comparison['recovered'] = True
    # With the game's second confirmation disabled, opening an ordinary
    # outing may consume the turn immediately. Only the current frame's
    # friend marker proves that this button leads to a chooser. Historical
    # unlocks, old inspections and a strategy candidate cannot supply it.
    for badge_read in range(2):
        hint = nav.get('friend_outing_hint')
        report['friend_badge_observation'] = {
            'status':'accepted' if isinstance(hint,dict) and hint.get('status')=='accepted' else 'unknown',
            'available':hint.get('available') if isinstance(hint,dict) and type(hint.get('available')) is bool else None,
            'source_sha256':source['sha256']}
        if (op.hooks.friend_badge_available(hint) or badge_read or candidate is None
                or not op.hooks.menu_recollection_allowed(report, op.session, pending_at_start=pending_at_start)):
            break
        # A selected outing can reach the main menu before its badge
        # renders. Read one fresh frame without pressing Open.
        report['friend_badge_recheck'] = {
            'first_observation': report.pop('friend_badge_observation'), 'wait_seconds': .15}
        previous_menu, previous_path, previous_source = menu, path, source
        op.router.sleep(.15)
        observation_error = None
        try:
            path, image, source = op.capture()
            menu = op.read_menu(path, badge_recheck=True)
            if op.hooks.menu_identity_conflicts(previous_menu, menu) or op.hooks.menu_identity_conflicts(expected, menu):
                raise ValueError('mei_outing_identity_changed')
            if not op.hooks.same_career_position(previous_menu, menu):
                raise ValueError('mei_outing_main_menu_changed')
            nav = op.read_nav(image)
        except (OSError, ValueError) as exc:
            if isinstance(exc, ValueError) and str(exc) not in {
                'mei_outing_capture_failed', 'mei_outing_capture_size',
                'mei_outing_main_menu_unverified', 'mei_outing_main_menu_unverified_or_overseas',
            }:
                raise
            observation_error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        current_session = op.hooks.MeiOutingSession.load(session_path, run_id)
        if current_session.data != op.session.data:
            op.session = current_session
            raise ValueError('mei_outing_replan_input_unverified')
        if observation_error is not None:
            # Hand back the last verified menu for provenance. The
            # caller reads the current page again before any input.
            report['friend_badge_recheck']['observation_error'] = observation_error
            report['returned_source'] = previous_source
            return op.recollect('mei_outing_friend_entry_not_observed',
                             previous_menu, previous_path, previous_source, unavailable=True)
        if not op.hooks.verified_source(candidate.get('source'), run_id=run_id, turn=turn):
            raise ValueError('mei_outing_candidate_stale')
        if not op.hooks.menu_information_matches(previous_menu, menu) or not op.hooks.menu_information_matches(expected, menu):
            return op.recollect('mei_outing_menu_recollect', menu, path, source)
    if not op.hooks.friend_badge_available(hint):
        report.update(reason='mei_outing_friend_entry_not_observed',
            returned_main_menu_path=str(path),returned_source=source,inspection_status='unknown')
        if op.hooks.menu_recollection_allowed(report,op.session,pending_at_start=pending_at_start):
            return op.recollect('mei_outing_friend_entry_not_observed',menu,path,source,unavailable=True)
        return report
    successors = ("mei_outing_chooser", "modal", "event_choice") if candidate is None and op.session.data["pending"] is None else ("mei_outing_chooser", "modal")
    report["stage"] = "opening_chooser"
    op.tap("mei_outing.open", nav.get("open"), "main_menu", successors, path, source)
    path, image, source = op.capture()
    op.menu = menu
    op.chooser_frame = path, image, source
