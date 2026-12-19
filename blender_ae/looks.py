# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply native, independently editable shader recipes and parameter animations."""

from . import animation, catalog, materials
from .timing import nearest, rate


def linear(text):
    def decode(byte):
        v = byte / 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return (*[decode(i) for i in bytes.fromhex(text)], 1.0)


def steps(code):
    if code in catalog.TRANSITIONS:
        kind, values = catalog.TRANSITIONS[code]
        keys = {"完成度": [100, 0]}
        if code in {"P35.18", "P35.20"}:
            keys.update({"旋转": [-90, 0], "凹陷": [0.76, 0.17]})
        if kind in {"WIPE_VAPOR", "WIPE_BUBBLE"}:
            keys["演化"] = [0, 0.62]
        return [(kind, values, keys)]
    return catalog.SHADER_PRESETS[code]


def apply(scene, row, code):
    if row.locked or not row.obj or row.kind in {"SOUND", "ADJUST", "COMP", "LIGHT", "CAMERA", "FIELD"}:
        raise ValueError("这个预设需要未锁定的画面图层")
    if 15 <= int(code[1:3]) <= 32 and row.obj.type != "FONT":
        raise ValueError("请先选择文字图层")
    recipe = steps(code)
    start = scene.frame_current
    animated = any(len(item) == 3 for item in recipe)
    duration = min(row.end - 1, scene.frame_end) - start
    if animated and not (start >= row.first and duration > 0):
        raise ValueError("请将播放头放在图层内并留出至少两帧")
    if code.startswith(("P33", "P35", "P08")):
        duration = min(duration, nearest(rate(scene) * 0.8))
    elif not code.startswith(("P03", "P14")):
        duration = min(duration, nearest(rate(scene) * 1.5))
    added = []
    try:
        for item in recipe:
            kind, values = item[:2]
            n = materials.add(row.obj, kind)
            added.append(n)
            if len(recipe) == 1:
                n.label = catalog.RECORDS[code].label
            n["bae_preset"] = code
            for name, val in values.items():
                n.inputs[name].default_value = linear(val) if isinstance(val, str) else val
            if len(item) == 3:
                for label, values in item[2].items():
                    sock = n.inputs[label]
                    ch = animation.Channel(sock, "default_value", label)
                    for i, value in enumerate(values):
                        frame = start + nearest(duration * i / (len(values) - 1))
                        ch.set(0, value)
                        ch.insert(frame)
                    if len(values) > 2 and label not in {"随机种子", "相位", "方向"}:
                        for frame in ch.times():
                            ch.ease(frame, "BEZIER")
    except Exception:
        for n in reversed(added):
            materials.change(row.obj, n["bae_fx"], "delete")
        raise
    if animated:
        row.expanded = "U"
        scene.frame_set(start)
    return added[-1]
