"""Built-in L'Arc strategies and example configurations. No plug-in discovery."""
from __future__ import annotations

from typing import Any
import json
from pathlib import Path

from .hooks import V29StrategyExtensionProvider
from .presets import (
    AUTO_28_REVISIONS,
    AUTO_29_REVISIONS,
    AUTO_ROUTED_REVISIONS,
    EXT_PRESETS,
    HEAD_BONUSES_EXT,
    PRESET_2_4,
    PRESET_2_5,
    PRESET_2_5_1,
    PRESET_2_6_1,
    PRESET_2_6_2,
    PRESET_2_7,
    PRESET_2_7_A,
    PRESET_2_7_B,
    PRESET_2_7_C,
    PRESET_2_7_ENG,
    PRESET_2_8,
    PRESET_2_8_1,
    PRESET_2_8_2,
    PRESET_2_8_A1,
    PRESET_2_8_A2,
    PRESET_2_8_AUTO,
    PRESET_2_8_BASE,
    PRESET_2_8_C6,
    PRESET_2_8_MEI,
    PRESET_2_8_MEI_F50,
    PRESET_2_8_MEI_F55,
    PRESET_2_8_W,
    PRESET_2_9_1,
    PRESET_2_9_2,
    PRESET_2_9_3,
    PRESET_2_9_3_3S,
    PRESET_2_9_4_OGURI,
    PRESET_2_9_4_OGURI_FESTA,
    PRESET_2_9_4_RICKEY,
    PRESET_2_9_5_FALCON,
    PRESET_2_9_5_FALCON_TARUMAE,
    PRESET_2_9_AUTO,
    PRESET_2_9_LOH_A,
    PRESET_2_9_LOH_A_W124,
    REVISION_POLICY_VERSIONS_EXT,
    c6_weak_train_enabled,
    mei_comparison_enabled,
    resolve_auto_28_preset,
    resolve_auto_29_preset,
)


def register_builtin(registry: Any) -> None:
    """Register all 2.4 ~ 2.9 presets, versions, heads, and evaluation hooks."""
    for key, preset in EXT_PRESETS.items():
        registry.register_preset(key, preset)

    registry.register_auto_routed(AUTO_ROUTED_REVISIONS)

    for rev, pv in REVISION_POLICY_VERSIONS_EXT.items():
        registry.register_policy_version(rev, pv)

    registry.register_head_bonuses(HEAD_BONUSES_EXT)

    # A built-in catalog must not change a saved selection or the community default.
    catalog = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))
    for category, register in (
        ("weight_presets", registry.register_weight_preset),
        ("skill_ladder_presets", registry.register_skill_ladder_preset),
        ("build_presets", registry.register_build_preset),
    ):
        for row in catalog[category]:
            register(dict(row, pack_id=catalog["pack_id"]))

    symbols = {
        "PRESET_2_4": PRESET_2_4,
        "PRESET_2_5": PRESET_2_5,
        "PRESET_2_5_1": PRESET_2_5_1,
        "PRESET_2_6_1": PRESET_2_6_1,
        "PRESET_2_6_2": PRESET_2_6_2,
        "PRESET_2_7_ENG": PRESET_2_7_ENG,
        "PRESET_2_7_A": PRESET_2_7_A,
        "PRESET_2_7_B": PRESET_2_7_B,
        "PRESET_2_7_C": PRESET_2_7_C,
        "PRESET_2_7": PRESET_2_7,
        "PRESET_2_8_BASE": PRESET_2_8_BASE,
        "PRESET_2_8_MEI": PRESET_2_8_MEI,
        "PRESET_2_8_MEI_F50": PRESET_2_8_MEI_F50,
        "PRESET_2_8_MEI_F55": PRESET_2_8_MEI_F55,
        "PRESET_2_8_C6": PRESET_2_8_C6,
        "PRESET_2_8": PRESET_2_8,
        "PRESET_2_8_A1": PRESET_2_8_A1,
        "PRESET_2_8_A2": PRESET_2_8_A2,
        "PRESET_2_8_W": PRESET_2_8_W,
        "PRESET_2_8_1": PRESET_2_8_1,
        "PRESET_2_8_2": PRESET_2_8_2,
        "PRESET_2_8_AUTO": PRESET_2_8_AUTO,
        "PRESET_2_9_1": PRESET_2_9_1,
        "PRESET_2_9_2": PRESET_2_9_2,
        "PRESET_2_9_AUTO": PRESET_2_9_AUTO,
        "PRESET_2_9_LOH_A": PRESET_2_9_LOH_A,
        "PRESET_2_9_LOH_A_W124": PRESET_2_9_LOH_A_W124,
        "PRESET_2_9_3": PRESET_2_9_3,
        "PRESET_2_9_3_3S": PRESET_2_9_3_3S,
        "PRESET_2_9_4_RICKEY": PRESET_2_9_4_RICKEY,
        "PRESET_2_9_4_OGURI": PRESET_2_9_4_OGURI,
        "PRESET_2_9_4_OGURI_FESTA": PRESET_2_9_4_OGURI_FESTA,
        "PRESET_2_9_5_FALCON": PRESET_2_9_5_FALCON,
        "PRESET_2_9_5_FALCON_TARUMAE": PRESET_2_9_5_FALCON_TARUMAE,
        "AUTO_28_REVISIONS": AUTO_28_REVISIONS,
        "AUTO_29_REVISIONS": AUTO_29_REVISIONS,
        "resolve_auto_28_preset": resolve_auto_28_preset,
        "resolve_auto_29_preset": resolve_auto_29_preset,
        "mei_comparison_enabled": mei_comparison_enabled,
        "c6_weak_train_enabled": c6_weak_train_enabled,
    }
    for name, value in symbols.items():
        registry.export_symbol(name, value)

    registry.set_provider(V29StrategyExtensionProvider(symbols))
