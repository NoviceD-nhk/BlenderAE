# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable motion recipes in scene units. No expressions or frame callbacks."""

import math

from . import animation, catalog
from .timing import nearest, rate


def schedule(mode, direction, width, height):
    """Each row is tag, axis, relative key locations and offset/scale."""
    keys = []

    def add(tag, axis, *values, interpolation="BEZIER"):
        for i, val in enumerate(values):
            u, v = val if isinstance(val, tuple) else (i / (len(values) - 1), val)
            if direction == "out":
                u = 1 - u
            keys.append((tag, axis, u, v, interpolation))

    def scale(*values):
        for i in (0, 1, 2):
            add("S", i, *values)

    if direction == "static":
        for i, token in enumerate("xy"):
            if token in mode.split("_")[1]:
                add("S", i, (0, -1))
    elif mode in ("fade", "slowfade"):
        add("T", 3, 0, 1)
    elif mode == "fade_both":
        add("T", 3, (0, 0), (0.16, 1), (0.84, 1), (1, 0))
    elif mode == "bungee":
        add(
            "P",
            1,
            (0, 0.7 * height),
            (0.44, 0),
            (0.6, 0.17 * height),
            (0.74, 0),
            (0.86, 0.04 * height),
            (1, 0),
        )
        add("S", 1, (0, 1), (0.39, 1.04), (0.44, 0.82), (0.61, 1.02), (0.74, 0.95), (1, 1))
    elif mode == "grow":
        scale(0.02, 1)
    elif mode == "squeeze":
        scale(1, 0.35, 1)
    elif mode == "shrink":
        scale(2.2, 1)
        add("T", 3, 0, 1)
    elif mode == "pop":
        scale((0, 0.005), (0.55, 1.18), (0.77, 0.94), (1, 1))
    elif mode in ("slide", "bottom", "drop", "swoop", "stretch_slide", "drift_in", "inset"):
        add("T", 3, (0, 0), (0.3, 1), (1, 1))
        if mode in ("slide", "swoop", "stretch_slide"):
            add("P", 0, -width, 0)
        if mode == "swoop":
            add("P", 1, -height * 0.38, height * 0.1, 0)
        if mode == "stretch_slide":
            add("S", 0, 0.15, 1.15, 1)
        if mode == "bottom":
            add("P", 1, -height, 0)
        if mode == "drop":
            add("P", 1, height, 0)
        if mode == "inset":
            add("P", 0, -width, 0.29 * width)
            add("P", 1, 0.15 * height, 0.23 * height)
            scale(1, 0.35)
        if mode == "drift_in":
            add("P", 0, -width * 0.20, 0)
    elif mode.startswith(("diagonal_", "stretch_", "over_")):
        if mode.startswith("diagonal"):
            add("P", 1, height * (1 if mode.endswith("up") else -1), 0)
            add("P", 0, -width * 0.45, 0)
            scale(0.04, 1)
        else:
            i = 0 if mode.endswith("x") else 1
            add("S", i, 0.001, 1)
            if mode.startswith("over"):
                add("P", i, -0.5 * (width if i == 0 else height), 0)
    elif mode == "tumble":
        add("R", 0, -100, 0)
        add("R", 2, 22, 0)
        add("T", 3, 0, 1)
    elif mode in ("spin", "zoom_spin", "zoom_flip", "spiral", "wobble"):
        if direction in ("loop", "run"):
            add("R", 2, 0, 360, interpolation="LINEAR")
        else:
            add(
                "R",
                1 if mode == "zoom_flip" else 2,
                *{
                    "zoom_spin": [-180, 0],
                    "spin": [-360, 0],
                    "zoom_flip": [-200, 0],
                    "spiral": [-720, 0],
                    "wobble": [-48, 20, -9, 4, 0],
                }[mode],
            )
            scale(0.005, 1)
    elif mode in ("blink", "flicker", "switch"):
        values = {
            "blink": [1, 0, 1],
            "flicker": [0, 1, 0.12, 0.72, 0.25, 0.95, 0.6, 1],
            "switch": [1, 0, 1, 1, 0, 0, 1, 0, 1],
        }[mode]
        if direction in ("loop", "run"):
            values[0] = values[-1]
        add("T", 3, *values, interpolation="CONSTANT")
    elif mode == "bob":
        add("P", 1, 0, 0.09 * height, 0, -0.09 * height, 0)
    elif mode == "yoyo":
        add("P", 1, 0, -0.4 * height, 0)
    elif mode == "breathe":
        scale(1, 1.08, 1)
    elif mode == "pulse":
        scale(1, 1.2, 1, 1.08, 1)
    elif mode == "bounce":
        scale(1, 1.22, 0.91, 1.05, 1, 1)
    elif mode == "jelly":
        add("S", 0, 1, 0.89, 1.13, 0.94, 1)
        add("S", 1, 1, 1.13, 0.9, 1.08, 1)
    elif mode in ("jitter", "shake"):
        for i, offsets in enumerate(([0, -1, 2, 1, -2, 1, 0], [0, 1, -0.5, -1, 1, -1, 0])):
            add("P", i, *[p * 0.01 * width for p in offsets], interpolation="LINEAR")
        if mode == "shake":
            add("R", 2, 0, 6, -7, 3, -5, 0)
    elif mode == "wiggle":
        add("R", 2, 0, 11, -8, 5, -5, 0)
    elif mode == "drift":
        add("P", 0, 0, 0.15 * width, interpolation="LINEAR")
        add("P", 1, 0, 0.12 * height, interpolation="LINEAR")
    elif mode.startswith("scroll_"):
        axis = 0 if mode.endswith("x") else 1
        add("P", axis, 0, width if axis == 0 else height, interpolation="LINEAR")
    elif mode == "contract":
        add("L", 0, 0.85, 0)
    elif mode == "extend":
        add("L", 0, -0.45, 0)
    elif mode == "tracking_down":
        add("L", 0, 0, -0.35)
    elif mode == "tracking_up":
        add("L", 0, 0, 0.55)
    elif mode == "spasm":
        add("L", 0, 0, 0.22, -0.14, 0.12, -0.06, 0)
    if not keys:
        raise ValueError("该动画预设还没有实现")
    return keys


def apply(scene, row, code):
    from .engine import aspect

    if not row.obj or row.locked or row.kind in {"SOUND", "LIGHT", "CAMERA", "FIELD", "ADJUST"}:
        raise ValueError("请先选中可编辑的画面图层")
    group = int(code[1:3])
    if 15 <= group <= 32 and row.obj.type != "FONT":
        raise ValueError("该预设需要文字图层")
    start = scene.frame_current
    last = min(row.end - 1, scene.frame_end)
    if not row.first <= start < last:
        raise ValueError("请将播放头放在可见时段，至少留出两帧")
    mode, direction = catalog.ANIM[code]
    w = scene.bae.width
    channels = animation.channels(row)
    slots = schedule(mode, direction, w, w * aspect(scene))
    if any(tag not in channels for tag, *_ in slots):
        raise ValueError("该图层缺少预设需要的变换或不透明度通道")
    duration = min(last - start, max(1, nearest(rate(scene) * (1.5 if mode == "slowfade" else 0.72))))
    if direction in {"run", "loop"}:
        duration = min(last - start, max(1, nearest(rate(scene) * (2 if mode == "spin" else 1.25))))
    if mode in ("drift", "scroll_x", "scroll_y", "fade_both"):
        duration = last - start
    repeats = math.ceil((last - start) / duration) if direction in ("run", "loop") else 1
    if repeats * len(slots) > 20000:
        raise ValueError("请先裁短图层时段再添加循环动画")
    base = {
        k: dict(zip(ch.indices, ch.values())) for k, ch in channels.items() if k in {v[0] for v in slots}
    }
    compiled = {}
    for cycle in range(repeats):
        for tag, idx, u, value, curve in slots:
            t = start + nearest((cycle + u) * duration)
            if t > last:
                continue
            original = base[tag][idx]
            if mode == "spin" and direction in ("loop", "run"):
                value += 360 * cycle
            value = original * value if tag in ("T", "S") else original + value
            compiled[(tag, idx, t)] = (value, curve)
    # Insert directly into the native action once per channel, avoiding a frame_set
    # or an O(n²) scan for every generated point in a long loop.
    for tag in base:
        ch = channels[tag]
        animation.isolate(ch.owner)
        for idx in sorted({i for key, i, t in compiled if key == tag}):
            values = sorted(
                (t, v, curve) for (key, i, t), (v, curve) in compiled.items() if tag == key and i == idx
            )
            ch.insert(values[0][0], idx)
            fc = ch.fcurves(idx)[0]
            for t, value, curve in values:
                v = max(ch.lower, min(ch.upper, value)) / ch.factor
                pt = fc.keyframe_points.insert(t, v, options={"FAST"})
                pt.interpolation = curve
                if curve == "BEZIER":
                    pt.handle_left_type = pt.handle_right_type = "AUTO_CLAMPED"
            fc.update()
        ch.owner.update_tag()
    row.expanded = "U"
    scene.frame_set(start)
    return len(compiled)
