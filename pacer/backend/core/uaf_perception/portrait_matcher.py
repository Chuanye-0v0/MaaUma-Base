"""Run-local portrait gallery for native TW PC BGR screenshots."""

from dataclasses import dataclass
import os

import cv2
import numpy as np

from .character_avatar_bank import CharacterAvatarBank
from .layout_profiles import TW_PC_1920X1080
from ..uaf.contracts import UafDeckCard
from ..uaf.feature_encoder import _database


BADGES = ("speed", "stamina", "power", "guts", "wisdom", "friend")


def _tile(image):
    # Accept both the 87-pixel appendix ROI and the parser's wider bond-bar ROI.
    if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("expected a BGR portrait tile")
    if image.shape[1] not in (87, 91) or image.shape[0] < 91:
        raise ValueError("expected a native training portrait tile")
    left = (image.shape[1] - 87) // 2
    return image[:91, left:left+87]


def classify_badge(tile):
    """Find a compact, near-square type marker in the top left of an occupied tile."""
    return _badge_in_window(_tile(tile)[4:37, :34])


def _badge_in_window(crop):
    h, s, v = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    # The friend icon has an amber person on a cream square. Power has a
    # white arm on an orange square. Hue alone confuses these two.
    for badge, ink in (
        ("speed", (h >= 93) & (h <= 112)), ("wisdom", (h >= 60) & (h <= 86)),
        ("stamina", (h <= 8) | (h >= 177)), ("guts", (h >= 151) & (h <= 175)),
        ("power", (h >= 9) & (h <= 36)),
    ):
        mask = np.uint8(ink & (s >= 90) & (v >= 165))
        # A matching sky or rainbow rim can join the outer contour. Check
        # for the compact white pictogram inside its saturated surround.
        center = np.s_[9:24, 8:22]
        saturation = 174 if badge == "speed" else 112
        if (badge != "power"
                and (mask[8:25, 6:23] & (s[8:25, 6:23] > saturation)).mean() > .4
                and ((s[center] < 55) & (v[center] > 230)).sum() >= 16):
            return badge
        for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            x, y, w, height = cv2.boundingRect(contour)
            if not (13 <= w <= 27 and 15 <= height <= 28 and abs(w-height) <= 7
                    and x <= 11 and 2 <= y <= 12 and cv2.contourArea(contour) >= .35*w*height):
                continue
            region = np.s_[y:y+height, x:x+w]
            if badge == "power":
                pale = (s < 78) & (v > 220)
                border = pale[region]
                surround = pale[max(0,y-2):y+height+2, max(0,x-2):x+w+2]
                if ((border[:4].mean() > .32 and border[:, :4].mean() > .32)
                        or (surround[:3].mean() > .62 and surround[:, :3].mean() > .62)):
                    return "friend"
            return badge
    return "npc_untyped"


def _nearby_badges(tile):
    # A displaced type marker can be clipped by the nominal badge window.
    # Keep the untyped NPC candidates in contention with any recovered type.
    padded = cv2.copyMakeBorder(tile[:41, :38], 0, 0, 4, 0, cv2.BORDER_REPLICATE)
    badges = set()
    for y in (0, 4, 8):
        for x in (0, 4, 8):
            badges.add(_badge_in_window(padded[y:y+33, x:x+34]))
    return sorted(badges - {"npc_untyped"})


@dataclass(frozen=True)
class GalleryCard:
    slot_index: int
    card_id: int
    card_type: int
    face_crop: np.ndarray | None = None
    char_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class UafPortraitGallery:
    cards: tuple[GalleryCard, ...]
    avatar_bank: CharacterAvatarBank | None = None

    @classmethod
    def build_gallery_from_home_deck(cls, frame, deck_cards, profile=TW_PC_1920X1080, *, card_db_path=None):
        return build_gallery_from_home_deck(frame, deck_cards, profile, card_db_path=card_db_path)

    @classmethod
    def from_deck_cards(cls, deck_cards, *, avatar_bank=None, home_deck_frame=None,
                        profile=TW_PC_1920X1080, card_db_path=None):
        """Bind opening slots to JP characters and crop art only for missing faces."""
        bank = CharacterAvatarBank.load() if avatar_bank is None else avatar_bank
        return _build_gallery(deck_cards, bank, home_deck_frame, profile, card_db_path)


def build_gallery_from_home_deck(frame, deck_cards, profile=TW_PC_1920X1080, *, card_db_path=None):
    """Bind the six painted faces to opening deck slots in screen order."""
    if frame is None or profile != TW_PC_1920X1080 or len(deck_cards) != 6:
        raise ValueError("expected six ordered cards and native TW deck geometry")
    return _build_gallery(deck_cards, None, frame, profile, card_db_path)


def _painted_face(panel, slot):
    left = round(8 + slot*94.5)
    # Localize skin above the level strip, excluding the two header badges.
    art = panel[4:78, left:left+78]
    h, s, v = cv2.split(cv2.cvtColor(art, cv2.COLOR_BGR2HSV))
    skin = ((h < 19) | (h > 173)) & (s > 16) & (s < 137) & (v > 157)
    skin[:18, :25] = skin[:18, -25:] = False
    y, x = np.nonzero(skin)
    cx, cy = (np.median(x), np.median(y)) if len(x) >= 24 else (39, 37)
    x0, y0 = int(np.clip(cx-30, 0, 18)), int(np.clip(cy-33, 0, 12))
    return art[y0:y0+62, x0:x0+60].copy()


def _build_gallery(deck_cards, bank, frame, profile, card_db_path):
    if profile != TW_PC_1920X1080 or not 1 <= len(deck_cards) <= 6:
        raise ValueError("expected ordered cards and native TW deck geometry")
    cards, panel = [], None
    for i, card in enumerate(deck_cards):
        if isinstance(card, UafDeckCard):
            card = dict(card_id=card.card_id, card_type=card.card_type)
        elif isinstance(card, int):
            card = dict(card_id=card)
        typ = card.get("card_type", card.get("type"))
        card_id = int(card["card_id"])
        entry = bank.card(card_id) if bank is not None else {}
        if typ is None:
            typ = entry.get("card_type")
        if typ is None:
            database = _database(card_db_path or os.getenv("UAF_CARD_DB_PATH"))
            base_id = card_id // 10 if card_id >= 100000 else card_id
            typ = database.get(str(base_id), {}).get("cardType")
        if typ in BADGES + ("group",):
            typ = (BADGES + ("group",)).index(typ)
        if typ not in range(7) or card.get("slot_index", i) != i:
            raise ValueError("invalid opening deck slot or card type")
        ids = ()
        if bank is not None:
            ids = entry.get("char_ids", ())
            if "char_id" in card and int(card["char_id"]) not in ids:
                ids = (card["char_id"],)
            ids = tuple(map(int, card.get("char_ids", ids)))
        face = None
        if frame is not None and (bank is None or not ids or any(str(cid) not in bank.characters for cid in ids)):
            if panel is None:
                panel = profile.crop(frame, (1072, 634, 1644, 750))
            face = _painted_face(panel, i)
        cards.append(GalleryCard(i, card_id, typ, face, ids))
    return UafPortraitGallery(tuple(cards), bank)


_Y, _X = np.ogrid[:48, :48]
_CORE = np.uint8(((_X-23.5)/22)**2 + ((_Y-23.5)/23)**2 <= 1)


def _histogram(image, mask):
    # Lab retains hair brightness and separates warm/cool eye and hair tones.
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    hist = cv2.calcHist([lab], [0, 1, 2], mask, [6, 6, 6], [0, 256, 0, 256, 0, 256])
    return cv2.normalize(hist, hist, alpha=1, norm_type=cv2.NORM_L1)


def _eye_ink(image):
    height, width = image.shape[:2]
    eyes = image[height//3:2*height//3, width//6:5*width//6]
    h, s, v = cv2.split(cv2.cvtColor(eyes, cv2.COLOR_BGR2HSV))
    ink = (s > 50) & (v > 60)
    return np.array([np.mean(ink & (h >= lo) & (h <= hi))
                     for lo, hi in ((72, 109), (110, 147))])


def _similarity(search, face, mask, eye_ink=None):
    gray = cv2.cvtColor(search, cv2.COLOR_BGR2GRAY)
    target = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)
    if target[mask != 0].std() < 8:
        return 0.
    ncc = cv2.matchTemplate(gray, target, cv2.TM_CCOEFF_NORMED, mask=mask)
    ncc[~np.isfinite(ncc)] = -1
    _, peak, _, (x, y) = cv2.minMaxLoc(ncc)
    if peak < .15 or peak > 1.01:
        return 0.
    patch = search[y:y+face.shape[0], x:x+face.shape[1]]
    distance = cv2.compareHist(_histogram(patch, mask), _histogram(face, mask),
                               cv2.HISTCMP_BHATTACHARYYA)
    score = .60*min(1., peak) + .40*(1-distance**2)
    if eye_ink is not None and max(eye_ink) > .025:
        # Small cyan/violet irises survive a costume change better than a
        # global hair-color histogram. Compare at the localized face only.
        observed = _eye_ink(patch)[int(np.argmax(eye_ink))]
        score *= .73 + .27*min(1., observed/max(.025, max(eye_ink)*.5))
    return score


def _art_score(art, face):
    scores = []
    eye_ink = _eye_ink(face)
    for width in (16, 22, 30, 40, 48, 58):
        small = cv2.resize(face, (width, width), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(_CORE, (width, width), interpolation=cv2.INTER_NEAREST)
        scores.append(_similarity(art, small, mask, eye_ink))
    return max(scores)


def _npc_scores(tile):
    h, s, v = cv2.split(cv2.cvtColor(tile, cv2.COLOR_BGR2HSV))
    # Akikawa's wide white hat, blue ribbon/flower and orange side locks.
    hat = np.s_[17:36, 22:64]
    flower = np.s_[17:31, 23:43]
    hair = np.s_[37:66, 17:66]
    white = ((s[hat] < 63) & (v[hat] > 181)).mean()
    blue = ((h[flower] >= 89) & (h[flower] <= 123) & (s[flower] > 63)).mean()
    warm = ((h[hair] < 22) & (s[hair] > 65) & (v[hair] > 135)).mean()
    director = min(1., white/.36, blue/.19, warm/.20)
    # Otonashi's chestnut bob frames blue eyes against a plain white disc.
    crown = np.s_[24:40, 32:54]
    eyes = np.s_[40:55, 24:61]
    brown = (((h[crown] <= 18) | (h[crown] >= 173))
             & (s[crown] > 35) & (v[crown] < 175)).mean()
    iris = ((h[eyes] >= 102) & (h[eyes] <= 136) & (s[eyes] > 65)).mean()
    disc = ((s[32:53, 10:17] < 35) & (v[32:53, 10:17] > 205)).mean()
    reporter = min(1., brown/.48, iris/.033, disc/.55)
    return {"director": director, "reporter": reporter}


class UafPortraitMatcher:
    """Call begin_turn(T) before parsing its tabs to enable forward-only adaptation.

    With no turn clock, matching uses the immutable opening gallery alone.
    """

    def __init__(self, gallery, avatar_bank: CharacterAvatarBank | None = None):
        self.gallery = gallery
        self.avatar_bank = avatar_bank if avatar_bank is not None else getattr(gallery, "avatar_bank", None)
        self.turn = None
        self._prototypes = {}
        self._pending = {}

    @classmethod
    def from_deck(cls, deck_cards, *, avatar_bank=None, home_deck_frame=None,
                  profile=TW_PC_1920X1080, card_db_path=None):
        gallery = UafPortraitGallery.from_deck_cards(
            deck_cards, avatar_bank=avatar_bank, home_deck_frame=home_deck_frame,
            profile=profile, card_db_path=card_db_path)
        return cls(gallery)

    def begin_turn(self, turn):
        if type(turn) is not int or turn < 0 or (self.turn is not None and turn < self.turn):
            raise ValueError("portrait matcher requires chronological turns")
        if turn != self.turn:
            self._prototypes.update(self._pending)
            self._pending.clear()
            self.turn = turn

    def _candidate_scores(self, tile, badges, face):
        """Score each eligible character once, retaining its slot and badge."""
        bank = self.avatar_bank
        candidates = []
        if "npc_untyped" in badges:
            if bank is None:
                for role, score in _npc_scores(tile).items():
                    yield role, role, "npc_untyped", score
            else:
                candidates.extend((role, bank.npc_roles[role], "npc_untyped")
                                  for role in ("director", "reporter") if role in bank.npc_roles)
        for card in self.gallery.cards:
            badge = BADGES[min(card.card_type, 5)]
            if bank is not None and card.card_type == 6 and badge not in badges:
                badge = "npc_untyped"  # Group tiles can lack a single-stat marker.
            if badge not in badges:
                continue
            if bank is not None:
                ids = card.char_ids or bank.card(card.card_id).get("char_ids", ())
                known = [cid for cid in ids if str(cid) in bank.characters]
                candidates.extend((card.slot_index, cid, badge) for cid in known)
                if known and len(known) == len(ids):
                    continue
            if card.face_crop is not None:
                yield card.slot_index, card.slot_index, badge, _art_score(card.face_crop, face)
        if candidates:
            static = bank.scores(tile, (cid for _, cid, _ in candidates))
            for key, cid, badge in candidates:
                if cid in static:
                    yield key, (key, cid), badge, static[cid]

    def match(self, tile, *, clean=True):
        tile = _tile(tile)
        badge = classify_badge(tile)
        face = tile[22:70, 19:67]
        scores = {}
        winners = {}
        badges = [badge]
        if self.avatar_bank is not None and badge == "npc_untyped":
            badges.extend(_nearby_badges(tile))
        for key, proto, observed, score in self._candidate_scores(tile, badges, face):
            if proto in self._prototypes:
                score = max(score, _similarity(tile[18:74, 15:71], self._prototypes[proto], _CORE))
            # Competing members or variants of a group all explain the same slot.
            if key not in scores or score > scores[key]:
                scores[key] = score
                winners[key] = proto, observed
        ranked = sorted(scores, key=scores.get, reverse=True)
        score = float(scores[ranked[0]]) if ranked else 0.
        lead = score - (float(scores[ranked[1]]) if len(ranked) > 1 else 0.)
        result = dict(badge_type=badge, matched_kind=None, card_slot=None, card_id=None,
                      match_score=score, match_margin=lead)
        if not ranked:
            return result
        key = ranked[0]
        proto, badge = winners[key]
        threshold, margin = .48, .045
        if badge == "npc_untyped":
            threshold, margin = (.72 if self.avatar_bank is None else .62), .15
        if score >= threshold and lead >= margin:
            result["badge_type"] = badge
            if isinstance(key, int):
                result.update(matched_kind="support_card", card_slot=key,
                              card_id=self.gallery.cards[key].card_id)
            else:
                result["matched_kind"] = key
            if (self.turn is not None and clean and score >= threshold+.04 and lead >= margin+.025
                    and proto not in self._prototypes and proto not in self._pending):
                self._pending[proto] = face.copy()
        return result
