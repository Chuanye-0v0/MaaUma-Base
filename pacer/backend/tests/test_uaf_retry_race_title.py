"""A race title is not a currency quote. Only simulated input is used here."""
from unittest.mock import patch

import pytest

from test_uaf_race_retry import Hold, clock, frame, host, ledger, modal, names


TITLE = ('钻石锦标赛', 164, 523)
COURSE = ('东京草地3400米(长距离)逆', 195, 567)
POPULARITY = ('人气第1', 623, 733)


def race_host(tmp_path):
    h = host(tmp_path)
    h.plan['race_retry']['rules']['other'] = 'clock'
    h.state.update(turn=51, pending=dict(turn=51, action='race:钻石锦标赛'),
                   race=dict(turn=51, name='钻石锦标赛', goal=False, phase='result'))
    return h


def standings(*labels):
    return frame(*labels, ('重新挑战', 234, 1179), ('下一页', 510, 1178))


def test_diamond_stakes_winner_advances_with_fragmented_rank(tmp_path):
    h = race_host(tmp_path)
    page = standings(('1.', 197, 313), ('第', 132, 331), ('名', 267, 331),
                     ('GIL', 70, 523), TITLE, COURSE, POPULARITY)
    assert h.race_screen(page)
    assert names(h) == ['rank-next'] and h.state['race']['phase'] == 'ranked'
    assert ledger(h).used == 0 and not ledger(h).retry_pending


def test_losing_result_can_only_open_retry_then_rechecks_full_prompt(tmp_path):
    h = race_host(tmp_path)
    page = standings(('第2名', 200, 330), TITLE, COURSE, POPULARITY)
    proof = dict(rank=2, box=[66, 1139, 284, 78], screen_size=[720, 1280])
    with patch.object(clock, 'read_result_entry_and_candidate', return_value=(proof, None)) as read:
        assert h.race_screen(page)
        assert '钻石' not in read.call_args.args[1]
    with pytest.raises(Hold, match='购买'):
        h.race_screen(modal(TITLE, COURSE, POPULARITY))
    assert names(h) == ['open-race-retry'] and ledger(h).used == 0


@pytest.mark.parametrize('labels', [
    (('钻石', 164, 523), COURSE, POPULARITY),
    (('钻石锦标赛×10', 164, 523), COURSE, POPULARITY),
    (('钻石锦标赛', 164, 710), COURSE, POPULARITY),
    (TITLE, ('东京草地1600米', 195, 567), POPULARITY),
    (TITLE, COURSE),
    (TITLE, COURSE, POPULARITY, ('支付', 320, 480)),
    (TITLE, COURSE, POPULARITY, ('购买萝卜', 320, 480)),
    (TITLE, COURSE, POPULARITY, ('钻石', 320, 480)),
])
def test_resource_checks_survive_missing_anchors_and_separate_warnings(tmp_path, labels):
    h = race_host(tmp_path)
    with pytest.raises(Hold, match='购买'):
        h.race_screen(standings(('第1名', 200, 330), *labels))
    assert not names(h) and ledger(h).used == 0
