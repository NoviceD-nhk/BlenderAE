# SPDX-License-Identifier: GPL-3.0-or-later
"""Adjust the layers beneath a timeline row. Its surface defines optional coverage."""

import bpy

from . import animation, catalog, materials, model

LEGACY = {key: materials.LIBRARY[key] for key in ("BRIGHT", "HUE", "MONO", "INVERT")}
PRESETS = {
    "BLUR": ("模糊和锐化", "高斯模糊", "cloud"),
    "GLOW": ("风格化", "辉光", "sun"),
    "BLOOM": ("风格化", "泛光", "sun"),
    "EXPOSURE": ("颜色校正", "曝光度", "curve"),
    **{
        catalog.FX[code]: (catalog.RECORDS[code].category, catalog.RECORDS[code].label, "SHADERFX")
        for code in (
            "E06.18",
            "E06.24",
            "E06.25",
            "E06.26",
            "E06.04",
            "E06.22",
            "E06.03",
            "E04.06",
            "E11.00",
        )
    },
    "CUSTOM": materials.LIBRARY["CUSTOM"],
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


def copy_tree(original):
    t = original.copy()
    animation.isolate(t)
    for n in t.nodes:
        if n.get("bae_fx") and n.node_tree:
            n.node_tree = materials.clone_graph(n.node_tree)
    return t


def attach(scene, row, original=None):
    if original:
        t = copy_tree(original)
    else:
        t, src, out = make("调整图层")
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
    if not original and row.obj.type == "MESH":
        # Opacity is already animated on the final mix. A transformed mask
        # contributes coverage only, or it would square that opacity.
        material = row.obj.active_material
        material.surface_render_method = "BLENDED"
        mt = materials.surface_tree(row.obj)
        mask = materials.node(mt, "ShaderNodeValue", -470, -310, "Coverage")
        mask.outputs[0].default_value = 1.0
        mt.links.new(mask.outputs[0], mt.nodes["BA.Opacity"].inputs[0])
    if original:
        from . import adjust_masks

        adjust_masks.relink(t, row.obj)
    update(scene, row, True)


def region(row):
    """A transformed or masked adjustment needs its own coverage pass."""
    obj = row.obj
    if not obj or obj.type != "MESH":
        return False
    from . import deform

    if obj.parent or obj.constraints or deform.mask_node(obj):
        return True
    if len(obj.modifiers) > 1:
        return True
    location = obj.get("bae_plane_location", (0.0, 0.0, 0.0))
    rotation = obj.get("bae_plane_rotation", (0.0, 0.0, 0.0))
    if any(abs(v - base) > 1.0e-6 for v, base in zip(obj.location, location)):
        return True
    if any(abs(v - base) > 1.0e-6 for v, base in zip(obj.rotation_euler, rotation)):
        return True
    if any(abs(v - 1) > 1.0e-6 for v in obj.scale):
        return True
    mod, key = animation.anchor_info(obj)
    if mod and any(abs(v) > 1.0e-6 for v in getattr(mod.properties.inputs, key).value):
        return True
    bag = animation.bag(obj)
    if bag and any(fc.data_path != "color" for fc in bag.fcurves):
        return True
    return bool(
        obj.animation_data
        and any(
            fc.data_path in {"location", "scale", "rotation_euler"} or fc.data_path.startswith("modifiers")
            for fc in obj.animation_data.drivers
        )
    )


def visibility(scene, parts):
    from . import compositions, engine

    for part in parts:
        if part.mode != "ADJUST":
            continue
        r = part.row
        if part.path:
            if not part.objects:
                continue
            obj = part.objects[0]
            if bool(obj.get("bae_mask_pass")) != bool(part.index):
                obj["bae_mask_pass"] = bool(part.index)
                compositions.visible_driver(obj, [(p.id_data, p) for p in part.path], r.id_data, r)
            continue
        if bool(r.obj.get("bae_mask_pass")) != bool(part.index):
            r.obj["bae_mask_pass"] = bool(part.index)
            engine.set_range(r, compositions.permitted(scene, r))


def direct(scene, parts):
    """Native viewport compositor for consecutive, unrestricted top adjustments."""
    records = [e for e in scene.compositor_effects if e.node_group and e.node_group.get("bae_adjust")]
    ordered = [p.row for p in parts if p.mode == "ADJUST" and not p.path]
    if len(records) != len(ordered):
        return
    content = any(p.mode != "ADJUST" for p in parts)
    for record, row in zip(records, ordered):
        group = tree(row.obj)
        if record.node_group != group:
            record.node_group = group
        if record.name != row.title:
            record.name = row.title
        if record.enable_for_render != content:
            record.enable_for_render = content
        if record.enable_for_preview != content:
            record.enable_for_preview = content


def dispose(t):
    if not t or t.users:
        return
    owned = {n.node_tree for n in t.nodes if n.get("bae_fx") and n.node_tree}
    bpy.data.node_groups.remove(t)
    for child in owned:
        materials.release_graph(child)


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


def detach(scene, t):
    if not t:
        return
    if not bpy.app.background:
        from . import live_adjust

        for stage in live_adjust.sources(scene).values():
            if live_adjust.body(stage) == t:
                live_adjust.remove(stage)
    effect = next((e for e in scene.compositor_effects if e.node_group == t), None)
    if effect:
        scene.compositor_effects.remove(effect)
    from . import layer_stack

    record = layer_stack.current(scene)
    if record:
        nodes = record.node_group.nodes
        for n in list(nodes):
            if getattr(n, "node_tree", None) == t:
                nodes.remove(n)
                record.node_group["bae_plan"] = ""


def remove(scene, row):
    t = tree(row.obj)
    detach(scene, t)
    dispose(t)


def instance(child, obj, path):
    from . import compositions

    group = tree(child.obj).copy()
    group["bae_instance"] = True
    group.name = child.title + " · 内部调整"
    obj["bae_adjust_tree"] = group.name
    from . import adjust_masks

    adjust_masks.relink(group, obj)
    compositions.native_time_curve(group, path)
    for n in group.nodes:
        if n.get("bae_fx") and n.node_tree and n.node_tree.animation_data:
            n.node_tree = n.node_tree.copy()
            n.node_tree["bae_instance"] = True
            compositions.native_time_curve(n.node_tree, path)


def owners(obj):
    group = tree(obj)
    if group and group.get("bae_instance"):
        yield group
        for n in group.nodes:
            if n.get("bae_fx") and n.node_tree and n.node_tree.get("bae_instance"):
                yield n.node_tree


def rewire(obj, stack):
    if any(n.node_tree.get("bae_curves") or n.node_tree.get("bae_lumetri") for n in stack):
        obj["bae_tone_curves"] = True
    elif "bae_tone_curves" in obj:
        del obj["bae_tone_curves"]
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
    from . import adjust_masks, spill

    adjust_masks.route(obj, t, stack)
    spill.route(t, stack)
    t.links.new(socket, t.nodes["BA.Result"].inputs[7])


def group(kind, obj=None):
    from . import basic_color

    t, src, out = make((PRESETS.get(kind) or LEGACY.get(kind))[1] if kind != "CUSTOM" else "自制合成效果")
    if kind == "DENOISE":
        from . import adjust_grain, denoise

        try:
            g = adjust_grain.Composite(t, kind, src, out, obj)
            g.finish(denoise.build(g))
            return t
        except Exception:
            materials.release_graph(t)
            raise
    if kind == "LUMETRI":
        from . import colorfx, keylight

        try:
            g = keylight.Composite(t, kind, src, out)
            g.finish(colorfx.lumetri(g))
            return t
        except Exception:
            bpy.data.node_groups.remove(t)
            raise
    if kind in {"SPACE", "KEYLIGHT", "SPILL", "KEY_CLEAN", "HARD_MATTE", "SOFT_MATTE"}:
        from . import icc_fx, keylight, refine, spill

        try:
            if kind in {"KEYLIGHT", "KEY_CLEAN"} | refine.KINDS:
                g = keylight.Composite(t, kind, src, out)
                build = {"KEYLIGHT": keylight.build, "KEY_CLEAN": spill.cleaner}.get(kind, refine.build)
                g.finish(build(g))
            elif kind == "SPILL":
                g = basic_color.Adjust(t, kind, src, out)
                g.finish(spill.spill(g))
            else:
                g = basic_color.Adjust(t, kind, src, out)
                g.finish(icc_fx.build(g))
            return t
        except Exception:
            bpy.data.node_groups.remove(t)
            raise
    if kind in basic_color.ALIAS:
        try:
            return basic_color.build(t, kind, src, out)
        except Exception:
            bpy.data.node_groups.remove(t)
            raise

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
        elif kind == "HUE":
            param("色相", n.inputs["Hue"], 0.55, 0, 1)
            param("饱和度", n.inputs["Saturation"], 1, 0, 2)
            param("明度", n.inputs["Value"], 1, 0, 2)
        elif kind == "MONO":
            param("饱和度", n.inputs["Saturation"], 0, 0, 1)
    materials.seal(t)
    return t


def add(obj, kind):
    if kind not in PRESETS and kind not in LEGACY:
        raise ValueError("该效果需要普通画面图层")
    t = tree(obj)
    stack = materials.effects(obj)
    built = group(kind, obj)
    n = materials.node(t, "CompositorNodeGroup", -200, 50)
    n.node_tree = built
    n.label = n.node_tree.name.split(".")[0]
    n["bae_fx"] = model.unique()
    n["kind"] = kind
    rewire(obj, stack + [n])
    return n
