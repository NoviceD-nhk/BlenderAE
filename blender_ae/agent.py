# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, structured edits through the same layer, channel and effect APIs as the UI."""

from collections import Counter

from . import agent_effects as fx
from . import agent_mcp as api
from . import animation, engine, fx_stack, materials, model
from .dialogs import finish


def summary(row):
    parent = row.obj.parent if row.obj else None
    return {
        "id": row.name,
        "name": row.title,
        "type": row.kind,
        "locked": row.locked,
        "selected": row.selected,
        "enabled": row.enabled,
        "first": row.first,
        "end": row.end,
        "parent": parent.get("bae_id") if parent else None,
    }


def channel(tag, ch):
    times = ch.times()
    keys = [
        {
            "index": ch.indices.index(curve.array_index),
            "frame": round(point.co.x, 4),
            "value": point.co.y * ch.factor,
            "interpolation": point.interpolation,
        }
        for curve in ch.fcurves()
        for point in curve.keyframe_points[:64]
    ]
    values = ch.values()
    return {
        "tag": tag,
        "name": ch.label,
        "value": values if len(values) > 1 else values[0],
        "unit": ch.unit,
        "min": ch.lower,
        "max": ch.upper,
        "color": ch.is_color,
        "keyable": ch.keyable,
        "frames": times[:64],
        "key_count": len(times),
        "keys": keys,
        "driven": bool(ch.drivers()),
    }


def effect(n, detail=False):
    info = {
        "id": n["bae_fx"],
        "name": n.label or n.name,
        "kind": n.get("kind"),
        "enabled": not n.mute,
        "edited": materials.edited(n),
    }
    if detail:
        info["controls"] = [channel(k, ch) for k, ch in materials.fx_controls(n, shown=True)]
        if n.get("kind") == "CUSTOM":
            info["graph"] = fx.graph(n.node_tree)
    return info


def layer(row):
    info = summary(row)
    if row.obj and row.obj.type == "FONT":
        info["text"] = row.obj.data.body
    info["accept_lights"] = materials.accepts_lights(row)
    info["channels"] = [channel(k, ch) for k, ch in transforms(row).items()]
    info["effects"] = [effect(n) for n in materials.effects(row.obj)]
    return info


def transforms(row):
    channels = {k: v for k, v in animation.channels(row).items() if k in {"P", "S", "R", "A", "T", "L"}}
    if row.kind in {"TEXT", "MESH", "SOLID", "SHAPE", "GEOMETRY"} and row.obj:
        channels["color"] = animation.Channel(
            row.obj, "color", "颜色", (0, 1, 2), lower=0, upper=1, indexed=True, is_color=True
        )
    return channels


def dense(times):
    return any(b - a <= 8 for a, b in zip(times, times[8:]))


def audit(rows, all_rows):
    issues, guide = [], []
    counts = Counter(r.title for r in all_rows)
    for r in rows:
        if counts[r.title] > 1:
            issues.append(f"图层「{r.title}」重名，建议按用途区分")
        if not r.obj:
            issues.append(f"图层「{r.title}」缺少源物体")
            continue
        try:
            fx.title(r.title, chinese=False)
        except ValueError as exc:
            issues.append(str(exc))
        channels = list(transforms(r).values())
        groups = []
        for n in materials.effects(r.obj):
            if n.get("kind") != "CUSTOM":
                continue
            label = n.label or n.name
            controls = [ch for _, ch in materials.fx_controls(n, shown=True)]
            channels.extend(controls)
            groups.append({"name": label, "controls": [ch.label for ch in controls], "enabled": not n.mute})
            tree = n.node_tree
            if not controls or label in {"自制效果", "自制合成效果"}:
                issues.append(f"{r.title} / {label} 请补充效果名称和可调控件")
            if any(not link.is_valid for link in tree.links) or not any(
                node.is_active_output and node.inputs[0].is_linked
                for node in tree.nodes
                if node.type == "GROUP_OUTPUT" and node.inputs
            ):
                issues.append(f"{r.title} / {label} 请检查效果输出")
            linked = {
                link.from_socket.identifier for link in tree.links if link.from_node.type == "GROUP_INPUT"
            }
            for port in n.inputs:
                if port.identifier not in linked and not port.hide_value:
                    issues.append(f"{r.title} / {label} 未连接「{port.name}」")
        keys = []
        for ch in channels:
            times = ch.times()
            if times:
                keys.append({"name": ch.label, "frames": times[:64], "count": len(times)})
                if dense(times):
                    issues.append(f"{r.title} / {ch.label} 关键帧密集，建议使用少量关键帧配合缓动")
        guide.append(
            {"id": r.name, "name": r.title, "type": r.kind, "custom_effects": groups, "animation": keys}
        )
    return {"issues": issues, "guide": guide}


def create_layer(scene, data):
    form = data["form"]
    name = fx.title(data["name"], chinese=False)
    if any(r.title == name for r in scene.bae.layers):
        raise ValueError("请使用能区分图层用途的新名称")
    if form == "TEXT" and not data.get("text", "").strip():
        raise ValueError("文字层需要可编辑的 text 文案")
    if "text" in data and form != "TEXT" or "light_type" in data and form != "LIGHT":
        raise ValueError("图层类型与参数不符")
    if "size" in data and (
        form not in {"SOLID", "RECT", "ELLIPSE", "STAR", "TRIANGLE"} or min(data["size"]) <= 0
    ):
        raise ValueError("size 仅适用于平面图层，宽高必须为正数")
    if not all(0 <= v <= 1 for v in data.get("color", [])):
        raise ValueError("颜色范围为 0 到 1")
    first, end = data.get("first", scene.frame_start), data.get("end", scene.frame_end + 1)
    if not scene.frame_start <= first < end <= scene.frame_end + 1:
        raise ValueError("入点和出点应在合成范围内，出点不含该帧")
    opts = {k: data[k] for k in ("text", "color", "size", "light_type") if k in data}
    return engine.create(scene, form, name, first=first, duration=end - first, **opts)


def edit_layer(scene, row, data):
    if not any(k in data for k in ("name", "text", "accept_lights", "parent")):
        raise ValueError("请指定要修改的内容")
    obj = row.obj
    if "name" in data:
        name = fx.title(data["name"], chinese=False)
        if any(r.title == name and r.name != row.name for r in scene.bae.layers):
            raise ValueError("已有同名图层")
    if "text" in data and (obj.type != "FONT" or not data["text"].strip() or obj.data.users > 1):
        raise ValueError("请指定具有独立数据的文字层和非空文案")
    if "parent" in data:
        parent = None if data["parent"] == "none" else scene.bae.layers.get(data["parent"])
        if data["parent"] != "none" and (not parent or not parent.obj):
            raise ValueError("父级不在当前合成")
        engine.validate_parent(row, parent)
    if "accept_lights" in data:
        if materials.accepts_lights(row) is None:
            raise ValueError("该图层没有受灯光影响开关")
        materials.set_accepts_lights(row, data["accept_lights"])
    if "parent" in data:
        engine.set_parent(row, parent)
    if "name" in data:
        obj.name = name
        if row.label:
            row.label = name
    if "text" in data:
        from . import lettering, text_motion

        obj.data.body = data["text"]
        engine.ensure_text_font(obj.data)
        text_motion.sync(obj)
        lettering.sync_text(obj)


def set_property(scene, row, data):
    tag = data["tag"]
    ch = transforms(row).get(tag)
    if tag.startswith("fx:"):
        ch = next(
            (
                ch
                for n in materials.effects(row.obj)
                for k, ch in materials.fx_controls(n, shown=True)
                if k == tag
            ),
            None,
        )
    if not ch or ch.drivers():
        raise ValueError("属性不存在、未公开或由驱动器控制，请重新检查图层")
    if ("keys" in data) == ("value" in data):
        raise ValueError("请指定 value 或 keys 其中一项")
    keys = data.get("keys", [])
    times = ch.times()
    if not keys and times:
        raise ValueError("已有动画，请指定关键帧，保留原有曲线")
    if keys and not ch.keyable:
        raise ValueError("此控件不可打帧")
    frames = [k["frame"] for k in keys]
    if frames != sorted(set(frames)) or any(not scene.frame_start <= t <= scene.frame_end for t in frames):
        raise ValueError("关键帧必须在合成范围内，帧号递增且不能重复")
    if dense(sorted(set(times + frames))) and set(frames) - set(times):
        raise ValueError("不允许逐帧堆叠，请改用关键姿势配合缓动")
    if not data.get("replace_keys") and set(frames).intersection(times):
        raise ValueError("目标帧已有动画，先检查原值，确认需要覆盖时显式指定 replace_keys")
    samples = keys or [data]
    for sample in samples:
        value = sample["value"]
        values = value if isinstance(value, list) else [value]
        if len(values) != len(ch.indices) or any(not ch.lower <= v <= ch.upper for v in values):
            raise ValueError(f"「{ch.label}」需要 {len(ch.indices)} 项，范围 {ch.lower} 到 {ch.upper}")
        if (ch.integer or ch.boolean) and any(v != int(v) for v in values):
            raise ValueError("此控件只接受整数")
    for sample in samples:
        value = sample["value"]
        for i, v in zip(ch.indices, value if isinstance(value, list) else [value]):
            ch.set(i, v)
        if keys:
            ch.insert(sample["frame"])
            if "interpolation" in sample and not (ch.boolean or ch.choices):
                ch.ease(sample["frame"], sample["interpolation"])
    ch.owner.update_tag()
    return ch


def run(ctx, name, data, session):
    api.check(name, data)
    s = ctx.scene
    layers = s.bae.layers
    scope = f"{session}:{s.session_uid}"
    if name != "bae_project" and data["composition"] != scope:
        raise ValueError("当前合成已改变，请重新读取 bae_project")
    if name in {"bae_project", "bae_audit"}:
        offset = data.get("offset", 0)
        page = layers[offset : offset + 50]
        result = {
            "composition": scope,
            "total": len(layers),
            "next_offset": offset + 50 if offset + 50 < len(layers) else None,
        }
        if name == "bae_audit":
            return {**result, **audit(page, layers)}
        return {
            **result,
            "name": s.name,
            "frame": s.frame_current,
            "fps": s.render.fps / s.render.fps_base,
            "start": s.frame_start,
            "end": s.frame_end + 1,
            "width": s.render.resolution_x,
            "height": s.render.resolution_y,
            "layers": [summary(r) for r in page],
        }
    if name == "bae_create_composition":
        opts = {k: data[k] for k in ("width", "height", "fps", "duration") if k in data}
        ctx.window.scene = engine.new_scene(fx.title(data["name"], chinese=False), **opts)
        finish(ctx)
        return run(ctx, "bae_project", {}, session)
    if name == "bae_frame":
        if not s.frame_start <= data["frame"] <= s.frame_end:
            raise ValueError("帧号超出合成范围")
        s.frame_set(data["frame"])
        return {"frame": s.frame_current}
    if name == "bae_create_layer":
        row = create_layer(s, data)
        finish(ctx)
        return layer(row)
    row = layers.get(data["layer"])
    if not row or not row.obj:
        raise ValueError("图层不存在，请重新读取 bae_project")
    if name == "bae_layer":
        return layer(row)
    if name == "bae_nodes":
        return fx.describe(row, data)
    if "effect" in data:
        node = next((n for n in materials.effects(row.obj) if n["bae_fx"] == data["effect"]), None)
        if not node:
            raise ValueError("本层没有这个效果")
        if name == "bae_effect":
            return effect(node, True)
    if row.locked or not row.managed or row.native_parts or not row.obj.is_editable:
        raise ValueError("请使用未锁定、可独立编辑的 Blender AE 图层")
    effect_edits = {"bae_add_effect", "bae_custom_effect", "bae_toggle_effect"}
    if name in effect_edits or data.get("tag", "").startswith("fx:"):
        mat = row.obj.active_material
        if mat and (not mat.is_editable or mat.users > 1) and row.kind != "ADJUST":
            raise ValueError("材质只读或由多个物体共用，请先在 Blender 中设为独立材质")
    if name in effect_edits:
        fx.check_chain(row)
    if name == "bae_add_effect":
        if data["kind"] not in fx.builtins_for(row):
            raise ValueError("请从本层 bae_nodes 返回的 builtins 中选择")
        node = materials.add(row.obj, data["kind"])
    elif name == "bae_custom_effect":
        node = fx.custom(row, data)
        if data.get("validate_only"):
            return node
    elif name == "bae_toggle_effect":
        if bool(node.mute) == data["enabled"]:
            materials.change(row.obj, node["bae_fx"], "toggle")
    elif name == "bae_edit_layer":
        edit_layer(s, row, data)
    elif name == "bae_set_property":
        ch = set_property(s, row, data)
    else:
        raise ValueError("不支持的操作")
    model.select(s, row, sync=False)
    if name in effect_edits:
        s.bae.tab = "FX"
        fx_stack.focus(s.bae, row, [node["bae_fx"]])
    finish(ctx)
    if name == "bae_set_property":
        return channel(data["tag"], ch)
    if name in effect_edits:
        return effect(node, True)
    return layer(row)
