"""Read the chooser and finish the inspection or the selected outing."""


def handle_chooser(op):
    run_id = op.run_id
    candidate = op.candidate
    report = op.report
    session_path = op.session_path
    pending_at_start = op.pending_at_start
    path, image, source = op.chooser_frame
    menu = op.menu
    chooser_waits = (.15, .15, .25, .35, .5, .7, .9)
    report["chooser_read_budget"] = len(chooser_waits) + 1
    for attempt in range(report["chooser_read_budget"]):
        report["stage"] = "reading_chooser"
        if op.handoff_event("after_open", image, source):
            return report
        choice = op.router.reader.read(image) or {}
        other_character = (choice.get("status") == "accepted"
            and choice.get("screen") in {"outing_chooser", "mei_outing_chooser"}
            and isinstance(choice.get("character"), str)
            and bool(choice["character"]) and choice["character"] != op.hooks.CHARACTER)
        observation = {
            'source': source, **{key: choice.get(key) for key in
                ('status', 'screen', 'reason', 'character', 'completed', 'evidence')},
            'identity_state': ('other_character' if other_character else
                'mei' if choice.get("character") == op.hooks.CHARACTER else 'unresolved')}
        report.setdefault('chooser_observations', []).append(observation)
        safe_to_cancel = (candidate is None and not pending_at_start
            and op.session.data["pending"] is None and not report.get("selection_reserved"))
        inspect_only = (safe_to_cancel
            and choice.get("screen") in {"outing_chooser", "mei_outing_confirm"}
            and choice.get("cancel") is not None)
        # A cancel-only list proves navigation, not that its fading
        # name/progress is finished. Give the successful Open time to
        # render Mei before retaining the existing cancel-only exit.
        cancel_ready = (inspect_only and (other_character
            or choice.get("screen") == "mei_outing_confirm"
            or attempt == report["chooser_read_budget"] - 1))
        if (choice.get("screen") == "mei_outing_chooser" and not other_character) or cancel_ready:
            break
        if other_character or attempt == report["chooser_read_budget"] - 1:
            raise ValueError("mei_outing_chooser_unverified")
        # One successful Open already owns this transition. A faded
        # name or progress row needs a fresh read, never another Open.
        observation['wait_seconds'] = chooser_waits[attempt]
        op.router.sleep(chooser_waits[attempt])
        path, image, source = op.capture()
    choice_screen = "modal" if choice.get("screen") == "mei_outing_confirm" else "mei_outing_chooser"
    unresolved_exit = (inspect_only and not other_character
        and choice.get("screen") == "outing_chooser" and choice.get("status") != "accepted")
    unresolved_source = source if unresolved_exit else None
    op.observe(choice_screen, source)
    if not inspect_only:
        try:
            op.session.observe_chooser(choice, source, menu_snapshot=menu,
                recover_interrupted_selection=candidate is None)
        except ValueError as exc:
            if (str(exc) != 'mei_outing_progress_disagrees'
                    or not op.hooks.menu_recollection_allowed(report,op.session,
                        pending_at_start=pending_at_start,friend_navigation=True)
                    or op.hooks.MeiOutingSession.load(session_path,run_id).data != op.session.data):
                raise
            # This is a fresh identified chooser, before any selection.
            # Cancel it; keep the conflicting ledger unchanged and omit
            # the optional candidate instead of inventing its progress.
            report['progress_conflict']={'recorded_completed':op.session.data['completed'],
                'observed_completed':choice.get('completed'),'ledger_changed':False}
            op.tap('mei_outing.cancel',choice.get('cancel'),choice_screen,('main_menu',),path,source)
            for attempt in range(4):
                path, image, source = op.capture()
                try:
                    op.read_nav(image)
                    returned = op.read_menu(path)
                    break
                except ValueError as fade_exc:
                    if attempt == 3 or str(fade_exc) not in {
                        "mei_outing_main_menu_unverified",
                        "mei_outing_main_menu_unverified_or_overseas",
                    }:
                        raise
                    op.router.sleep(.35)
            if (not op.hooks.same_career_position(menu,returned) or op.hooks.menu_identity_conflicts(menu,returned)
                    or op.hooks.MeiOutingSession.load(session_path,run_id).data != op.session.data):
                raise ValueError('mei_outing_inspection_changed_turn')
            return op.recollect('mei_outing_progress_recollect',returned,path,source,unavailable=True)
    if not unresolved_exit:
        op.session.data["last_inspection_turn"] = op.turn
        op.session.data["last_inspection_result"] = choice.get("reason", choice.get("screen"))
        op.session.save(session_path)
    if candidate is None:
        return cancel_inspection(op, choice, choice_screen, path, source, inspect_only, unresolved_exit, unresolved_source)
    return confirm_selection(op, choice, path, source)


def cancel_inspection(op, choice, choice_screen, path, source, inspect_only, unresolved_exit, unresolved_source):
    report = op.report
    menu = op.menu
    packet = None if inspect_only else op.session.packet(turn=op.turn, session_path=op.session_path, transition_path=op.transition_path)
    if packet is not None:
        packet["menu_snapshot"] = menu
    report["stage"] = "cancelling_inspection"
    op.tap("mei_outing.cancel", choice.get("cancel"), choice_screen, ("main_menu",), path, source)
    path, image, source = op.capture()
    report["stage"] = "verifying_return"
    for attempt in range(4):
        observed = op.router.reader.read(image)
        try:
            returned_menu = op.read_menu(path) if isinstance(observed, dict) and observed.get("screen") == "main_menu" else None
        except ValueError:
            returned_menu = None
        if op.hooks.menu_identity_conflicts(menu,returned_menu):
            raise ValueError('mei_outing_identity_changed')
        same_turn = (op.hooks.same_career_position(menu,returned_menu) if inspect_only
                     else op.hooks.menu_information_matches(menu,returned_menu))
        if same_turn:
            break
        if attempt == 3:
            raise ValueError("mei_outing_inspection_changed_turn")
        op.router.sleep(.35)
        path, image, source = op.capture()
    op.observe("main_menu", source)
    report.update(is_valid=True, reason="mei_outing_not_available" if inspect_only else "mei_outing_inspected", packet=packet,
                  returned_main_menu_path=str(path), returned_source=source, stage="returned_main_menu",
                  inspection_skipped=inspect_only,
                  skip_reason=choice.get("reason") if inspect_only else None)
    if unresolved_exit:
        # Returning safely does not make the unreadable name or
        # arrows a negative friend observation. The existing
        # packet=None return rebuilds the menu provider and lets
        # ordinary actions continue without an outing candidate.
        report.update(is_valid=True, reason="mei_outing_inspection_deferred",
            inspection_status="unknown", unresolved_chooser_source=unresolved_source,
            failure_source=unresolved_source, cleanup_stage="returned_main_menu")
        return op.recollect('mei_outing_inspection_deferred',returned_menu,path,source)


def confirm_selection(op, choice, path, source):
    route = op.route
    candidate = op.candidate
    report = op.report
    report["stage"] = "selecting_outing"
    if choice.get("completed") != candidate["completed"] or choice.get("completed") == 5:
        raise ValueError("mei_outing_progress_changed")
    op.tap("mei_outing.select", choice.get("select"), "mei_outing_chooser",
        op.hooks.POST_ACTION_ROUTE_SUCCESSORS, path, source, reserve=True)
    path, image, source = op.capture()
    from core.auto_trainer.transition_wait import (
        career_comic_loading_visible,
        connecting_overlay_visible,
    )
    confirmation_waits = (.15, .15, .25, .35, .5, .7, .9)
    report["confirmation_read_budget"] = len(confirmation_waits) + 1
    report["confirmation_loading_extra_waits"] = 0
    normal_used = 0
    extra_loading_used = 0
    while True:
        report["stage"] = "reading_confirmation"
        confirmation = op.router.reader.read(image) or {}
        if confirmation.get("screen") not in {"mei_outing_confirm", "mei_outing_chooser"}:
            selected_reader = getattr(op.router.reader, "read_selected_confirmation", None)
            if selected_reader is not None:
                selected = selected_reader(image) or {}
                if selected.get("screen") == "mei_outing_confirm":
                    confirmation = selected
        observation = {
            'source': source, **{key: confirmation.get(key) for key in
                ('status', 'screen', 'reason', 'evidence')}}
        report.setdefault('confirmation_observations', []).append(observation)
        if confirmation.get("screen") == "mei_outing_confirm":
            break
        if confirmation.get('screen') not in {'mei_outing_chooser', 'outing_chooser'}:
            from core.auto_trainer.optional_confirmation import direct_action_started
            started = direct_action_started(path, before_menu=op.menu)
            observation['direct_start_observation'] = started
            if started is not None:
                # With the game's second confirmation disabled,
                # selecting Mei is itself the consuming input.
                receipt = op.session.record_tap(True)
                op.session.save(op.session_path)
                route.commit_action(receipt['action_id'],
                    expected_next_states=op.hooks.POST_ACTION_ROUTE_SUCCESSORS,
                    source_sha256=receipt['source']['sha256'])
                op.observe(started['screen'], source)
                route.save(op.transition_path)
                report.update(performed=True, tap_performed=True, turn_consumed=True,
                    is_valid=True, reason='executed_mei_outing',
                    target=f"satake_mei:{receipt['stage']}", outing_receipt=receipt,
                    required_event_choice='top' if receipt['stage']==3 else None,
                    confirmation_mode='disabled', direct_start_source=source,
                    direct_start_observation=started, page_handoff=started['screen'],
                    handoff_stage='after_selection', handoff_source=source)
                return report
        is_loading = image is not None and (
            connecting_overlay_visible(image) or career_comic_loading_visible(image)
        )
        if is_loading and extra_loading_used < op.hooks.MEI_OUTING_LOADING_EXTRA_WAITS:
            extra_loading_used += 1
            observation['loading_overlay'] = True
            observation['loading_extra_attempt'] = extra_loading_used
            observation['wait_seconds'] = op.hooks.MEI_OUTING_LOADING_WAIT_SECONDS
            report['confirmation_loading_extra_waits'] = extra_loading_used
            op.router.sleep(op.hooks.MEI_OUTING_LOADING_WAIT_SECONDS)
            path, image, source = op.capture()
            continue
        normal_used += 1
        report['confirmation_loading_extra_waits'] = extra_loading_used
        if normal_used >= report["confirmation_read_budget"]:
            raise ValueError("mei_outing_confirmation_unverified")
        # A fast renderer can return multiple frames before the
        # confirmation body fades in. Wait only on an unreadable
        # frame; never replay the selection or confirmation tap.
        wait_seconds = confirmation_waits[normal_used - 1]
        observation['wait_seconds'] = wait_seconds
        op.router.sleep(wait_seconds)
        path, image, source = op.capture()
    op.tap(f"outing.satake_mei.{candidate['completed']+1}", confirmation.get("confirm"),
        "modal", op.hooks.POST_ACTION_ROUTE_SUCCESSORS, path, source, consume=True)
    report["confirmation_source"] = source
    report["is_valid"] = True
