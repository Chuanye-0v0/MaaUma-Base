"""Synthetic support-deck navigation regressions; no device input."""
import importlib.util
from pathlib import Path

import cv2
import numpy as np
import pytest


@pytest.fixture
def support(monkeypatch):
    source = Path(__file__).resolve().parents[1] / 'backend/core/autonomous_training/plant_support.py'
    spec = importlib.util.spec_from_file_location('_test_current_support_deck', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'card_details', lambda *args, **kwargs: dict(card_id=None, level=None, limit_break=None))
    return module


def frame(index=None, *, saturation=180, ambiguous=False, own_full=True, slot_frame=True):
    hsv = np.full((1280, 720, 3), (0, 0, 245), dtype=np.uint8)
    if own_full:
        for x, y in ((50, 260), (265, 260), (478, 260), (50, 535), (265, 535)):
            cv2.rectangle(hsv, (x, y), (x + 196, y + 260), (120, 180, 180), -1)
    if slot_frame:
        cv2.rectangle(hsv, (478, 535), (674, 795), (0, 0, 110), 3)
    if index is not None:
        for n in range(1, 11):
            hue = 55 if n == index or (ambiguous and n == 1) else 15
            cv2.circle(hsv[970:998, 275:448], (10 + (n - 1) * 16, 14), 5, (hue, saturation, 235), -1)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def observation(*, full=False):
    return dict(page='support_deck', support_full=full, actions={'plan_back_support_deck': {}}, frame_sha256='a' * 64)


def borrowed_context(deck=None):
    options = dict(borrow_card_id=12345, borrow_min_level=40, borrow_min_break=2)
    if deck is not None:
        options['support_deck'] = deck
    return dict(mode='start', support_options=options)


@pytest.mark.parametrize('index', range(1, 11))
@pytest.mark.parametrize('saturation', [180, 45])
def test_numbered_dots(support, index, saturation):
    assert support.deck_index(frame(index, saturation=saturation)) == index


def test_no_active_color_or_ambiguous_dots_does_not_guess(support):
    assert support.deck_index(frame()) is None
    assert support.deck_index(frame(7, saturation=0)) is None
    assert support.deck_index(frame(7, ambiguous=True)) is None
    assert support.deck_index(np.zeros((640, 360, 3), dtype=np.uint8)) is None


@pytest.mark.parametrize('index', range(1, 11))
def test_neutral_inactive_dots_require_geometric_outlines_and_green_core(support, index):
    img = frame()
    roi = img[970:998, 275:448]
    green = tuple(int(v) for v in cv2.cvtColor(np.array([[[55, 90, 235]]], np.uint8), cv2.COLOR_HSV2BGR)[0, 0])
    for n in range(1, 11):
        center = (10 + (n - 1) * 16, 14)
        cv2.circle(roi, center, 5, (165, 165, 165), -1)
        cv2.circle(roi, center, 4, green if n == index else (225, 225, 225), -1)
    assert support._deck_index_evidence(img) == (index, 'page_dots_neutral_outline')
    cv2.circle(roi, (10 + (index - 1) * 16, 14), 4, (255, 255, 255), -1)
    assert support.deck_index(img) is None  # Brightness alone cannot identify the selected group.


def test_unknown_index_current_group_opens_friend_slot_and_binds_return(support):
    ctx = borrowed_context()
    obs = observation()
    support.enrich(obs, frame(), [{'text': '卡组 7', 'confidence': .99, 'bbox': [30, 180, 150, 220]}], ctx)
    assert obs['support_deck_index'] is None
    assert obs['support_deck_title_index'] == 7
    assert obs['support_friend_slot_basis'] == 'visible_friend_slot_frame'
    assert support.choose(obs, ctx) == 'support_open_friend'
    support.authorize('support_open_friend', obs, ctx)
    support.after_action('support_open_friend', obs, {'page': 'support_friend'}, ctx)
    assert ctx['support_origin_deck'] is None
    after = observation(full=True)
    after.update(owned_support_full=True, support_deck_index=None,
                 borrowed_support={'card_id': 12345, 'level': 40, 'limit_break': 2})
    support.after_action('support_select_friend', {'page': 'support_friend'}, after, ctx)
    assert support.choose(after, ctx) == 'continue_support'
    support.authorize('continue_support', after, ctx)
    support.after_action('continue_support', after, {'page': 'final_autonomous'}, ctx)
    assert ctx['verified_support']['deck'] is None
    assert ctx['verified_support']['deck_basis'] == 'current_deck_without_index'
    assert ctx['verified_support']['source_frame_sha256'] == after['frame_sha256']
    support.authorize('start_autonomous', {'page': 'final_autonomous'}, ctx)


def test_unknown_index_localized_empty_slot_label(support):
    ctx, obs = borrowed_context(), observation()
    tokens = [{'text': '请选择', 'confidence': .99, 'bbox': [525, 620, 635, 657]}]
    support.enrich(obs, frame(slot_frame=False), tokens, ctx)
    assert obs['support_friend_slot_basis'] == 'visible_friend_slot_label'
    assert support.choose(obs, ctx) == 'support_open_friend'


def test_unknown_index_no_visible_sixth_slot_does_not_tap(support):
    ctx, obs = borrowed_context(), observation()
    support.enrich(obs, frame(slot_frame=False), [], ctx)
    assert 'support_open_friend' not in obs['actions']
    with pytest.raises(RuntimeError, match='support_friend_slot_unverified'):
        support.choose(obs, ctx)


def test_missing_owned_card_does_not_open_friend(support):
    ctx, obs = borrowed_context(), observation()
    support.enrich(obs, frame(own_full=False), [], ctx)
    assert 'support_open_friend' not in obs['actions']
    with pytest.raises(RuntimeError, match='owned_support_incomplete'):
        support.choose(obs, ctx)


def test_explicit_deck_title_alone_and_conflict_do_not_authorize(support):
    ctx, obs = borrowed_context(7), observation()
    tokens = [{'text': '卡组7', 'confidence': .99, 'bbox': [30, 180, 150, 220]}]
    support.enrich(obs, frame(), tokens, ctx)
    assert obs['support_deck_title_index'] == 7
    assert 'support_open_friend' not in obs['actions']
    with pytest.raises(RuntimeError, match='support_deck_index_unverified'):
        support.choose(obs, ctx)
    obs = observation()
    support.enrich(obs, frame(6), tokens, ctx)
    assert obs['support_deck_index'] == 6
    assert obs['support_deck_title_matches'] is False
    assert support.choose(obs, ctx) == 'support_next'
    assert 'support_open_friend' not in obs['actions']
    with pytest.raises(RuntimeError):
        support.authorize('support_open_friend', obs, ctx)


def test_explicit_correct_group_preserves_existing_numbered_grid_path(support):
    ctx, obs = borrowed_context(7), observation()
    support.enrich(obs, frame(7, slot_frame=False), [], ctx)
    assert obs['support_friend_slot_basis'] == 'verified_numbered_deck_grid'
    assert support.choose(obs, ctx) == 'support_open_friend'
    support.authorize('support_open_friend', obs, ctx)
    support.after_action('support_open_friend', obs, {'page': 'support_friend'}, ctx)
    assert ctx['support_origin_deck'] == 7
    after = observation(full=True)
    after.update(owned_support_full=True, support_deck_index=6,
                 borrowed_support=dict(card_id=12345, level=50, limit_break=4))
    with pytest.raises(RuntimeError, match='support_deck_unverified'):
        support.after_action('support_select_friend', {'page': 'support_friend'}, after, ctx)


@pytest.mark.parametrize('card', [dict(card_id=12345, level=39, limit_break=4),
                                  dict(card_id=12345, level=50, limit_break=1),
                                  dict(card_id=12346, level=50, limit_break=4)])
def test_unconfirmed_or_mismatched_friend_never_continues(support, card):
    ctx = borrowed_context()
    ctx['support_selected'] = True
    obs = observation(full=True)
    obs.update(owned_support_full=True, support_deck_index=None, borrowed_support=card)
    with pytest.raises(RuntimeError, match='borrowed_support_selection_unverified'):
        support.choose(obs, ctx)
    with pytest.raises(RuntimeError, match='borrowed_support_unverified'):
        support.authorize('continue_support', obs, ctx)



@pytest.mark.parametrize("deck",range(1,11))
def test_track_background_pager_can_read_each_deck_without_its_title(support,deck):
    image = frame()
    image[970:998,275:448] = (69,95,192)
    image[970:998,389:394] = (252,253,255)
    for i in range(10):
        rgb = (29,220,158) if i+1==deck else (24,63,122)
        cv2.circle(image,(288+16*i,984),4,rgb,-1)
    assert support.deck_index(image)==deck
    cv2.circle(image,(288+16*(deck%10),984),4,(29,220,158),-1)
    assert support.deck_index(image) is None


def test_single_green_object_without_a_pager_is_not_a_deck(support):
    image=frame()
    image[970:998,275:448]=(69,95,192)
    cv2.circle(image,(320,984),4,(29,220,158),-1)
    assert support.deck_index(image) is None

@pytest.mark.parametrize('slot', range(6))
def test_greyscale_illustration_is_not_an_empty_slot(support,slot):
    image=frame(index=3)
    x,y=(50,265,478)[slot%3],(260,535)[slot//3]
    # A neutral illustration across the card, no hue, no OCR level.
    cells=np.indices((260,196)).sum(axis=0)
    image[y:y+260,x:x+196]=np.where((cells//9)%2,180,85)[:,:,None]
    assert support.occupied_slots(image)[slot]
    if slot < 5:
        obs=observation()
        ctx=borrowed_context(3)
        support.enrich(obs,image,[],ctx)
        assert obs['owned_support_full'] and support.choose(obs,ctx)=='support_open_friend'
        support.authorize('support_open_friend',obs,ctx)
    # The plus, edge, and bottom label are not card artwork.
    image[y:y+260,x:x+196]=248
    cv2.rectangle(image,(x,y),(x+195,y+259),(120,80,215),5)
    cv2.drawMarker(image,(x+98,y+125),(10,220,150),cv2.MARKER_CROSS,40,10)
    cv2.rectangle(image,(x,y+230),(x+195,y+259),(0,90,230),-1)
    assert not support.occupied_slots(image)[slot]
    if slot<5:
        obs=observation()
        support.enrich(obs,image,[],ctx)
        with pytest.raises(RuntimeError,match='owned_support_incomplete'):
            support.choose(obs,ctx)
        assert 'support_open_friend' not in obs['actions']


def test_numbered_deck_without_specific_friend_fills_only_sixth(support):
    ctx=dict(mode='start',support_options={'support_deck':3})
    obs=observation()
    support.enrich(obs,frame(index=3),[],ctx)
    assert support.choose(obs,ctx)=='support_open_friend'
    support.authorize('support_open_friend',obs,ctx)
    friend={'page':'support_friend','actions':{'support_select_friend':{'card':{'selectable':True}}}}
    assert support.choose(friend,ctx)=='support_select_friend'
    support.authorize('support_select_friend',friend,ctx)
    friend['actions']['support_select_friend']['card']['selectable']=False
    with pytest.raises(RuntimeError,match='borrow_candidate_unverified'):
        support.authorize('support_select_friend',friend,ctx)
    with pytest.raises(RuntimeError,match='explicit_support_forbids_auto_compilation'):
        support.authorize('auto_support',obs,ctx)
    with pytest.raises(RuntimeError,match='borrowed_support_unverified'):
        support.authorize('continue_support',obs,ctx)
    obs['support_full']=True
    assert support.choose(obs,ctx)=='continue_support'
