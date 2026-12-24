"""Lossy face comparisons shared by JP character icons and native TW training tiles."""

from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np


DEFAULT_AVATAR_BANK_PATH = Path(__file__).resolve().parents[2] / "data/uaf/jp_character_avatar_bank_v1.json"
_SCHEMA = "uma.uaf.character_avatar_bank.v1"
_NPC_ROLES = dict(director=9002, reporter=9003, tazuna=9001, mei=9043, ryoka=9044)
_CARD_TYPES = ("speed", "stamina", "power", "guts", "intelligence", "friend", "group")

# The JP export lists only the lead character. Additional support_card_group
# members belong to the same deck slot when any of their faces is observed.
_GROUP_MEMBERS = {
    30067: (1017, 1003, 1073),                    # Heirs to the Throne
    30081: (1001, 1002, 1013, 1016, 1030, 1035),  # Team Sirius
    30137: (9040, 9041, 9042),                    # Ancestors & Guides
    30180: (1068, 1003, 1001),                    # Carvers of History
    30241: (9047, 9046, 9048),                    # Embodiment of Legends
}

# V1 compares pairs of blurred regions in a central disc. Only the order
# (-1, 0, +1) survives. Absolute colors, pixel intensities and alpha are lost.
# Omit the upper corners where the type and hint badges can overlay the face.
_POINTS = np.array([(x, y) for y in range(-24, 25, 4) for x in range(-24, 25, 4)
                    if x*x + y*y <= 24**2 and not (y < -10 and abs(x) > 12)])
_PAIRS = np.random.RandomState(1).randint(len(_POINTS), size=(2, 768), dtype=np.int32)
_CHANNEL = np.repeat([0, 1, 2], [384, 192, 192])  # Lab lightness and opponent colors
_DEADBAND = np.choose(_CHANNEL, [7, 3, 3])


def _sampling_grid(poses):
    """Project the same facial landmarks at each (centre x, centre y, icon width)."""
    poses = np.asarray(poses)
    xy = poses[:, None, :2] + _POINTS * poses[:, None, 2:] / 92
    xy = np.rint(xy).astype(np.intp)
    return xy[:, :, 1], xy[:, :, 0]


_ICON_GRID = _sampling_grid([(45.5, 45.5, 92)])
# Support and unbadged NPC discs have different diameters. Search translation
# around the native lane centre for both tile widths and shifted captures.
_TILE_GRID = _sampling_grid([(42 + dx, 46 + dy, width) for width in range(80, 101, 4)
                             for dy in range(-6, 7, 2) for dx in range(-6, 7, 2)])


def _signatures(bgr, grid):
    blurred = cv2.GaussianBlur(bgr, (7, 7), 1.6)
    pixels = cv2.cvtColor(blurred, cv2.COLOR_BGR2LAB)[grid].astype(np.int16)
    delta = pixels[:, _PAIRS[0], _CHANNEL] - pixels[:, _PAIRS[1], _CHANNEL]
    return (delta > _DEADBAND).astype(np.int8) - (delta < -_DEADBAND)


def _icon_signature(path):
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.shape != (256, 256, 4):
        raise ValueError(f"expected a 256x256 RGBA character icon: {path.name}")
    alpha = image[:, :, 3:4].astype(np.float32) / 255
    disc = np.rint(image[:, :, :3] * alpha + 255 * (1 - alpha)).astype(np.uint8)
    resized = cv2.resize(disc, (92, 92), interpolation=cv2.INTER_AREA)
    return _signatures(resized, _ICON_GRID)[0].tolist()


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def build_character_avatar_bank(icons_dir, characters_json, support_cards_json, output_path):
    """Build the v1 numeric bank from the character and support catalogue exports."""
    characters = {}
    for row in _json(characters_json):
        cid = int(row["char_id"])
        signature = _icon_signature(Path(icons_dir) / f"chr_icon_{cid}.png")
        characters[str(cid)] = {"variants": [signature]}

    cards = {}
    for row in _json(support_cards_json):
        sid = int(row["support_id"])
        members = row.get("char_ids")
        if members is None:
            members = _GROUP_MEMBERS.get(sid, (row["char_id"],))
        cards[str(sid)] = dict(card_type=_CARD_TYPES.index(row["type"]), char_ids=list(map(int, members)))

    payload = dict(schema=_SCHEMA, characters=characters, card_to_chars=cards, npc_roles=_NPC_ROLES)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii"))


@dataclass
class CharacterAvatarBank:
    characters: dict
    card_to_chars: dict
    npc_roles: dict

    @classmethod
    def load(cls, path=DEFAULT_AVATAR_BANK_PATH):
        data = _json(path)
        if data["schema"] != _SCHEMA:
            raise ValueError("unsupported character avatar bank schema")
        return cls(data["characters"], data["card_to_chars"], data["npc_roles"])

    def card(self, card_id):
        """Look up a support ID, including the encoder's packed limit-break form."""
        return self.card_to_chars.get(str(card_id // 10 if card_id >= 100000 else card_id), {})

    def scores(self, tile, char_ids):
        """Best cosine agreement over all poses and costume variants for each character."""
        ids = [cid for cid in dict.fromkeys(char_ids) if str(cid) in self.characters]
        if not ids:
            return {}
        observed = _signatures(tile, _TILE_GRID).astype(np.float32)
        observed /= np.maximum(np.linalg.norm(observed, axis=1, keepdims=True), 1)
        scores = {}
        for cid in ids:
            variants = np.asarray(self.characters[str(cid)]["variants"], dtype=np.float32)
            agreement = np.einsum("ij,kj->ik", observed, variants)
            peak = (agreement / np.maximum(np.linalg.norm(variants, axis=1), 1)).max()
            # Discount agreement shared by generic face structure. This puts
            # the result on the same evidence scale as the painted-art fallback.
            scores[cid] = float(np.clip((peak - .30) / .70, 0, 1))
        return scores
