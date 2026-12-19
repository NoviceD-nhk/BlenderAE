# SPDX-License-Identifier: GPL-3.0-or-later
"""Full-frame adjustment layers using Blender 5.3 Scene Compositor Effects."""

import bpy

from . import animation, catalog, materials, model

PRESETS = {
    "BLUR": ("模糊和锐化", "高斯模糊", "cloud"),
    "GLOW": ("风格化", "辉光", "sun"),
    "BLOOM": ("风格化", "泛光", "sun"),
    "EXPOSURE": ("颜色校正", "曝光度", "curve"),
    **{key: materials.LIBRARY[key] for key in ("BRIGHT", "HUE", "MONO", "INVERT", "CUSTOM")},
    **{
        k: (catalog.RECORDS[code].category, catalog.RECORDS[code].label, "SEQ_STRIP_MODIFIER")
        for code, k in catalog.COMPOSITOR.items()
    },
}


def tree(obj):
    name = obj.get("bae_adjust_tree") if obj else None
    if not name:
        return None
    t = bpy.data.node_groups.get(name)
    if not t or t.get("bae_adjust") != obj.get("bae_id"):
        t = next((g for g in bpy.data.node_groups if g.get("bae_adjust") == obj.get("bae_id")), None)
    return t


def make(name):
    t = bpy.data.node_groups.new(name, "CompositorNodeTree")
    t.interface.new_socket(name="画面", in_out="INPUT", socket_type="NodeSocketColor")
    t.interface.new_socket(name="画面", in_out="OUTPUT", socket_type="NodeSocketColor")
    src = materials.node(t, "NodeGroupInput", -540, 100, "Input")
    out = materials.node(t, "NodeGroupOutput", 510, 100, "Output")
    return t, src, out


def attach(scene, row, original=None):
    if original:
        t = original.copy()
        animation.isolate(t)
        for n in t.nodes:
            if n.get("bae_fx") and n.node_tree:
                n.node_tree = n.node_tree.copy()
                animation.isolate(n.node_tree)
    else:
        t, src, out = make("全画面调整")
        mix = materials.node(t, "ShaderNodeMix", 190, 100, "Result")
        mix.data_type = "RGBA"
        t.links.new(src.outputs[0], mix.inputs[6])
        t.links.new(src.outputs[0], mix.inputs[7])
        t.links.new(mix.outputs[2], out.inputs[0])
    t.allow_usage_in_scene_compositor_effect = True
    t["bae_adjust"] = row.name
    effect = scene.compositor_effects.new(row.title)
    effect.node_group = t
    row.obj["bae_adjust_tree"] = t.name
    row.obj.color[3] = 1 if not original else row.obj.color[3]
    update(scene, row, True)


def update(scene, row, enabled):
    t = tree(row.obj)
    mix = t.nodes.get("BA.Result") if t else None
    if not mix:
        return
    fc = mix.inputs[0].driver_add("default_value")
    d = fc.driver
    if not d.variables or d.variables[0].targets[0].id != row.obj:
        from .engine import bind

        bind(d, row.obj, "color[3]", "amount")
    expr = f"amount if {row.first} <= frame < {row.end} else 0" if enabled else "0"
    if d.expression != expr:
        d.expression = expr
        t.update_tag()


def remove(scene, row):
    t = tree(row.obj)
    effect = next((e for e in scene.compositor_effects if e.node_group == t), None)
    if effect:
        scene.compositor_effects.remove(effect)
    if t and not t.users:
        bpy.data.node_groups.remove(t)


def rewire(obj, stack):
    t = tree(obj)
    if not t or not t.nodes.get("BA.Input") or not t.nodes.get("BA.Result"):
        raise ValueError("调整图层主链已被修改")
    src = t.nodes["BA.Input"]
    src.location.x = -290 - 240 * len(stack)
    socket = src.outputs[0]
    for i, n in enumerate(stack):
        n["order"] = i
        n.location = (-40 - (len(stack) - 1 - i) * 240, 100)
        t.links.new(socket, n.inputs[0])
        socket = n.outputs[0]
    t.links.new(socket, t.nodes["BA.Result"].inputs[7])


def group(kind):
    t, src, out = make(PRESETS[kind][1] if kind != "CUSTOM" else "自制合成效果")

    def param(name, inp, value, lo, hi):
        slot = t.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocketFloat")
        slot.min_value, slot.max_value, slot.default_value = lo, hi, value
        t.links.new(src.outputs[name], inp)

    if kind == "CUSTOM":
        t.links.new(src.outputs[0], out.inputs[0])
    elif kind in catalog.COMPOSITOR.values():
        from . import compositor_fx

        try:
            compositor_fx.fill(t, src, out, kind)
        except Exception:
            bpy.data.node_groups.remove(t)
            raise
    else:
        kind_node = {
            "BLUR": "CompositorNodeBlur",
            "GLOW": "CompositorNodeGlare",
            "BLOOM": "CompositorNodeGlare",
            "BRIGHT": "CompositorNodeBrightContrast",
            "HUE": "CompositorNodeHueSat",
            "MONO": "CompositorNodeHueSat",
            "INVERT": "CompositorNodeInvert",
            "EXPOSURE": "CompositorNodeExposure",
        }[kind]
        n = materials.node(t, kind_node, -30, 120)
        t.links.new(src.outputs[0], n.inputs[0])
        t.links.new(n.outputs[0], out.inputs[0])
        if kind == "BLUR":
            param("模糊半径", n.inputs["Size"], 8, 0, 1000)
        elif kind in {"GLOW", "BLOOM"}:
            n.inputs["Type"].default_value = "Fog Glow" if kind == "GLOW" else "Bloom"
            param("阈值", n.inputs["Threshold"], 0.65, 0, 100)
            param("强度", n.inputs["Strength"], 0.8, 0, 10)
            param("大小", n.inputs["Size"], 0.6, 0.01, 1)
        elif kind == "BRIGHT":
            param("亮度", n.inputs["Brightness"], 4, -100, 100)
            param("对比度", n.inputs["Contrast"], 10, -100, 100)
        elif kind == "INVERT":
            param("强度", n.inputs["Factor"], 1, 0, 1)
        elif kind == "EXPOSURE":
            param("曝光度", n.inputs["Exposure"], 0.5, -10, 10)
        elif kind == "HUE":
            param("色相", n.inputs["Hue"], 0.55, 0, 1)
            param("饱和度", n.inputs["Saturation"], 1, 0, 2)
            param("明度", n.inputs["Value"], 1, 0, 2)
        elif kind == "MONO":
            param("饱和度", n.inputs["Saturation"], 0, 0, 1)
    t["bae_original"] = materials.fingerprint(t)
    return t


def add(obj, kind):
    if kind not in PRESETS:
        raise ValueError("该效果需要普通画面图层")
    t = tree(obj)
    stack = materials.effects(obj)
    built = group(kind)
    n = materials.node(t, "CompositorNodeGroup", -200, 50)
    n.node_tree = built
    n.label = n.node_tree.name.split(".")[0]
    n["bae_fx"] = model.unique()
    n["kind"] = kind
    rewire(obj, stack + [n])
    return n
