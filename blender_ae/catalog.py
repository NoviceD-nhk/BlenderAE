# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline product-name index, linked only to explicit native implementations.
Identifiers refer to this snapshot, never to a user's installation. Sources and
scope are in README.md. The list contains no plug-in code or preset data.
"""

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .recipes import SHADER_PRESETS, TRANSITIONS


@dataclass(frozen=True)
class Item:
    code: str
    category: str
    label: str
    alias: str


with Path(__file__).with_name("catalog.tsv").open(encoding="utf8", newline="") as stream:
    RECORDS = {
        r["id"]: Item(r["id"], r["category"], r["label"], r["alias"])
        for r in csv.DictReader(stream, delimiter="\t")
    }

# A mapping means that the named operation actually runs, not that binary
# interchange or a pixel-identical renderer exists. Keep unsupported rows inert.
FX = {
    "E13.02": "NOISE",
    "E09.11": "CHECK",
    "E06.04": "BRIGHT",
    "E06.22": "HUE",
    "E06.03": "MONO",
    "E04.06": "INVERT",
    "E02.11": "BLUR",
    "E06.20": "EXPOSURE",
    "E17.16": "GLOW",
}
FX.update(
    {
        "E04.00": "ARITHMETIC",
        "E04.11": "SHIFT_CHANNELS",
        "E04.12": "SOLID_COMP",
        "E06.05": "BROADCAST",
        "E06.07": "OFFSET_RGB",
        "E06.09": "TONER",
        "E06.10": "RECOLOR",
        "E06.11": "REPLACE",
        "E06.12": "CHANNEL_MIX",
        "E06.13": "BALANCE",
        "E06.14": "HLS",
        "E06.17": "COLORAMA",
        "E06.18": "CURVES",
        "E06.21": "GAIN",
        "E06.23": "LEAVE",
        "E06.24": "LEVELS",
        "E06.25": "LEVELS_RGB",
        "E06.27": "FILTER",
        "E06.29": "SELECTIVE",
        "E06.30": "SHADOW_HIGHLIGHT",
        "E06.31": "TINT",
        "E06.32": "TRITONE",
        "E06.33": "VIBRANCE",
        "E06.34": "LIMITER",
        "E09.00": "FOUR",
        "E09.04": "BEAM",
        "E09.08": "SWEEP",
        "E09.10": "CELL",
        "E09.12": "CIRCLE",
        "E09.13": "ELLIPSE",
        "E09.15": "FILL",
        "E09.17": "RAMP",
        "E09.18": "GRID",
        "E09.19": "FLARE",
        "E09.21": "WAVES",
        "E11.00": "SPILL",
        "E11.02": "KEY_DIFF",
        "E11.03": "KEY_RANGE",
        "E11.05": "EXTRACT",
        "E11.09": "KEY_LINEAR",
        "E13.00": "GRAIN",
        "E13.06": "RANDOM",
        "E13.07": "RANDOM_ALPHA",
        "E13.08": "RANDOM_HLS",
        "E13.11": "TURBULENCE",
        "E14.02": "KEY",
        "E14.05": "LUMA_KEY",
        "E14.08": "SPILL_SIMPLE",
        "E15.07": "SPOT",
        "E17.10": "CC_THRESHOLD",
        "E17.11": "THRESHOLD_RGB",
        "E17.12": "VIGNETTE",
        "E17.19": "POSTERIZE",
        "E17.24": "THRESHOLD",
        "E20.00": "BLOCK",
        "E20.03": "WIPE_GRID",
        "E20.05": "JAWS",
        "E20.06": "WIPE_LIGHT",
        "E20.07": "WIPE_LINES",
        "E20.12": "GRADIENT_WIPE",
        "E20.13": "IRIS",
        "E20.14": "LINEAR_WIPE",
        "E20.15": "RADIAL",
        "E20.16": "BLINDS",
        "E21.01": "OVERBRIGHT",
        "E21.05": "COMPAND",
        "E21.06": "HIGHLIGHTS",
    }
)
ADJUST_ONLY = {"BLUR", "GLOW"}
BASIC = {"INVERT", "CHECK", "BRIGHT", "HUE", "EXPOSURE", "MONO"}
ANIM = {}
for i, mode in enumerate(("bungee", "fade", "flicker", "grow", "pop", "shrink", "slide", "spin", "tumble")):
    ANIM[f"P00.{i:02}"] = (mode, "in")
    ANIM[f"P02.{i:02}"] = (mode, "out")
for i, mode in enumerate(
    ("blink", "bob", "breathe", "flicker", "jitter", "pulse", "spin", "wiggle", "yoyo")
):
    ANIM[f"P01.{i:02}"] = (mode, "loop")
for i, mode in {
    0: "scroll_x",
    1: "scroll_y",
    2: "blink",
    3: "drift",
    5: "fade_both",
    6: "fade_both",
    10: "flicker",
    11: "spin",
    13: "bounce",
    16: "jelly",
    17: "jitter",
    18: "wiggle",
    19: "pulse",
    21: "shake",
    23: "switch",
}.items():
    ANIM[f"P04.{i:02}"] = (mode, "run")
for i, mode in {
    3: "inset",
    4: "drop",
    5: "slide",
    6: "swoop",
    7: "drift_in",
    9: "stretch_slide",
    10: "diagonal_down",
    11: "diagonal_up",
    12: "stretch_x",
    13: "stretch_y",
    14: "over_x",
    15: "over_y",
    16: "zoom_spin",
    17: "zoom_flip",
    18: "pop",
    19: "spiral",
    20: "wobble",
}.items():
    ANIM[f"P34.{i:02}"] = (mode, "in")
ANIM.update(
    {
        "P08.15": ("squeeze", "in"),
        "P08.18": ("bungee", "in"),
        "P08.23": ("inset", "in"),
        "P16.00": ("spiral", "in"),
        "P16.09": ("bottom", "in"),
        "P16.10": ("zoom_flip", "in"),
        "P16.16": ("slowfade", "in"),
        "P16.17": ("drift_in", "in"),
        "P17.02": ("slowfade", "out"),
        "P27.00": ("shrink", "in"),
        "P27.03": ("grow", "out"),
        "P27.05": ("grow", "in"),
        "P27.07": ("shrink", "out"),
        "P27.08": ("grow", "in"),
        "P28.01": ("tumble", "in"),
        "P28.02": ("spin", "run"),
        "P28.07": ("spin", "in"),
        "P29.00": ("contract", "in"),
        "P29.01": ("tracking_down", "in"),
        "P29.02": ("extend", "in"),
        "P29.03": ("tracking_up", "in"),
        "P29.05": ("spasm", "loop"),
        "P07.03": ("flip_x", "static"),
        "P07.04": ("flip_xy", "static"),
        "P07.05": ("flip_y", "static"),
    }
)


def status(code):
    if code in FX:
        return "可用" if FX[code] in BASIC else "近似"
    if any(code in d for d in (ANIM, SHADER_PRESETS, TRANSITIONS)):
        return "近似"
    return "待实现"


@lru_cache(maxsize=2)
def coverage(prefix):
    records = [key for key in RECORDS if key.startswith(prefix)]
    return sum(status(code) != "待实现" for code in records), len(records)


def normalize(text):
    return "".join(c for c in text.casefold() if c.isalnum())


@lru_cache(maxsize=80)
def search(tab, query="", all_items=False):
    query = normalize(query)
    for_preset = tab == "PRESET"
    result = []
    for code, item in RECORDS.items():
        if code.startswith("P") != for_preset:
            continue
        if not all_items and not query and status(code) == "待实现":
            continue
        if query and query not in normalize(item.category + item.label + item.alias):
            continue
        result.append(item)
    return tuple(result)


def apply(scene, row, code):
    from . import materials

    if status(code) == "待实现":
        raise ValueError("该项目仍待实现")
    if code in FX:
        kind = FX[code]
        if kind in ADJUST_ONLY and row.kind != "ADJUST":
            raise ValueError("请新建或选择调整图层，再添加这个效果")
        return materials.add(row.obj, kind)
    if code in ANIM:
        from . import presets

        return presets.apply(scene, row, code)
    if code in SHADER_PRESETS or code in TRANSITIONS:
        from . import looks

        return looks.apply(scene, row, code)
    raise ValueError("当前图层不支持这个预设")
