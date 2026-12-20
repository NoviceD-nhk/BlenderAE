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
    if code in {"P08.34", "P08.35"}:
        pass
    elif code.startswith(("P33", "P35", "P08")):
        duration = min(duration, nearest(rate(scene) * 0.8))
    elif not code.startswith(("P03", "P14")):
        duration = min(duration, nearest(rate(scene) * 1.5))
    added = []

    def fit(kind, label, value):
        if kind == "NOISE" and code.startswith("P03") and label.startswith("缩放"):
            from .layerfx import pixel_size

            w, h = row.obj.get("bae_size", (1, 1))
            return max(1, value * min(1, w / (720 * pixel_size(row.obj)), h / (480 * pixel_size(row.obj))))
        return value

    try:
        for item in recipe:
            kind, values = item[:2]
            n = materials.add(row.obj, kind, defer=code == "P07.09")
            added.append(n)
            if hasattr(n, "node_group"):
                channels = {ch.label: ch for _, ch in materials.mod_controls(n)}
                for label, val in values.items():
                    channels[label].set(0, val)
                n.node_group["bae_preset"] = code
                continue
            if len(recipe) == 1:
                n.label = catalog.RECORDS[code].label
            n["bae_preset"] = code
            if code == "P05.13" and kind == "CURVES":
                from . import tonality

                tonality.set_points(n.node_tree, 0, [(0, 0), (0.23, 0.15), (0.75, 0.86), (1, 1)])
            if code in {"P14.05", "P08.34"}:
                width = row.obj.get("bae_size", (scene.bae.width,))[0]
                n.inputs["源点"].default_value = (-width * 0.518, 0, 0)
                n.inputs["方向"].default_value = (width * 0.519, 0, 0)
            controlled = {ch.label: ch for _, ch in materials.fx_controls(n) if ch.custom}
            for name, val in values.items():
                val = fit(kind, name, val)
                if name in controlled:
                    controlled[name].set(0, val)
                    continue
                n.inputs[name].default_value = linear(val) if isinstance(val, str) else val
            if len(item) == 3:
                for label, values in item[2].items():
                    sock = n.inputs[label]
                    indices = tuple(range(len(values[0]))) if isinstance(values[0], tuple) else ()
                    ch = controlled.get(label) or animation.Channel(
                        sock, "default_value", label, indices or (0,), indexed=bool(indices)
                    )
                    for i, value in enumerate(values):
                        frame = start + nearest(duration * i / (len(values) - 1))
                        if indices:
                            for j, coord in enumerate(value):
                                if kind == "NOISE" and label in {"偏移（湍流）", "子位移"}:
                                    from .layerfx import pixel_size

                                    dim = row.obj.get(
                                        "bae_size",
                                        (
                                            scene.bae.width,
                                            scene.bae.width
                                            * scene.render.resolution_y
                                            / scene.render.resolution_x,
                                        ),
                                    )
                                    coord = coord * dim[j] / pixel_size(row.obj)
                                if kind == "RADIAL_BLUR" and label == "中心" and j < 2:
                                    dim = row.obj.get(
                                        "bae_size",
                                        (
                                            scene.bae.width,
                                            scene.bae.width
                                            * scene.render.resolution_y
                                            / scene.render.resolution_x,
                                        ),
                                    )
                                    coord = (coord - 0.5) * dim[j] * (1 if j == 0 else -1)
                                ch.set(j, coord)
                        else:
                            ch.set(0, fit(kind, label, value))
                        ch.insert(frame)
                    if len(values) > 2 and label not in {"随机种子", "相位", "方向"}:
                        for frame in ch.times():
                            ch.ease(frame, "BEZIER")
        if code == "P07.09":
            added[-1].mute = True
            materials.rewire(row.obj, materials.effects(row.obj))
    except Exception:
        for n in reversed(added):
            key = "m:" + n.name if hasattr(n, "node_group") else n["bae_fx"]
            materials.change(row.obj, key, "delete")
        raise
    if code in {"P05.19", "P05.20", "P08.30", "P08.31"}:
        w, h = row.obj.get("bae_size", (scene.bae.width, scene.bae.width * 0.5625))
        row.obj.scale[:2] = (0.33, 0.33)
        row.obj.location[:2] = (w * (528 / 720 - 0.5), h * (0.5 - 130 / 480))
    if code == "P05.15":
        row.obj.scale[:2] = (0.9, 0.9)
    if animated:
        row.expanded = "U"
        scene.frame_set(start)
    return added[-1]
