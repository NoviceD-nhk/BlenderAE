# SPDX-License-Identifier: GPL-3.0-or-later
"""Effects & Presets selection and application.

A drop has one target. Double-click and Repeat use the selected layers.
Keep stable layer IDs throughout, as a preset can create a new object.
"""

from functools import lru_cache

import bpy

from . import canvas, catalog, engine, fx_stack, materials, model, workspace

recent = {}


@lru_cache(maxsize=2)
def quick_items(adjusting):
    """Keep the enum strings alive while Blender owns the search popup."""
    from .adjustment import PRESETS

    # Use the same effect IDs as the panel. NOISE already has a catalog entry.
    items = []
    records = catalog.search("EFFECT")
    for index, effect in enumerate(records):
        code = effect.code
        kind = catalog.FX.get(code)
        if adjusting and kind not in PRESETS:
            continue
        names = [effect.label, effect.alias]
        if kind in PRESETS:
            names.append(PRESETS[kind][1])
        # Blender ranks short standalone words ahead of partial matches.
        # Keep VR qualified in Chinese, but allow both "VR 模糊" and "VR Blur".
        if effect.category == "沉浸式视频":
            names = [effect.alias, effect.label.replace("VR ", "VR"), effect.category]
        elif code == "E19.04":
            names.append(effect.category)  # Distinguish Posterize Time from Posterize.
        title = "   ".join(dict.fromkeys(names))
        items.append((code, title, effect.category, "SHADERFX", index))
    library = PRESETS if adjusting else materials.LIBRARY
    extra = ("CUSTOM", "BLOOM", "GAMMA", "FINE", "CLOUD")
    for index, kind in enumerate(extra, len(records)):
        if kind not in library:
            continue
        category, label, _ = library[kind]
        english = kind.title()
        if kind in {"FINE", "CLOUD"}:
            english = "Fractal Noise · " + english
        items.append((kind, label + "   " + english, category, "SHADERFX", index))
    # Empty searches start on familiar effects. Keep the numeric IDs stable.
    first = ("E02.11", "E17.16", "E15.08", "E13.02", "E06.18", "E06.24", "E06.20")
    items.sort(key=lambda item: first.index(item[0]) if item[0] in first else len(first))
    return items


def clear(p):
    p.library_chosen = ""
    p.library_anchor = ""


def select(p, c, key, ctrl=False, shift=False):
    order = c.library_order
    chosen = [k for k in p.library_chosen.split("|") if k in order]
    if shift and p.library_anchor in order and key in order:
        a, b = sorted((order.index(p.library_anchor), order.index(key)))
        span = order[a : b + 1]
        chosen = list(dict.fromkeys(chosen + span)) if ctrl else span
    else:
        p.library_anchor = key
        if ctrl:
            if key in chosen:
                chosen.remove(key)
            else:
                chosen.append(key)
        elif key not in chosen:
            chosen = [key]
    p.library_chosen = "|".join(chosen)
    return tuple(chosen)


def repeat(ctx, prefix):
    code = recent.get(prefix)
    if not code:
        raise ValueError("本次还没有应用过" + ("效果" if prefix == "E" else "动画预设"))
    return apply(ctx, (code,))


def automatic(code):
    if code in catalog.VECTORS or code in catalog.TRIM:
        return "RECT"
    if code in catalog.AUDIO:
        return "SOUND"
    if code in catalog.TEXT_PRESETS or 15 <= int(code[1:3]) <= 32:
        return "TEXT"
    return "SOLID"


def apply_one(s, row, code, table):
    if not row or not row.obj or row.locked:
        raise ValueError("图层已锁定或不在当前合成中")
    if code in catalog.RECORDS:
        result = catalog.apply(s, row, code)
    else:
        result = materials.add(row.obj, code)
    if table is not None:
        from . import color_tables

        try:
            color_tables.apply(result, *table)
        except Exception:
            materials.change(row.obj, result["bae_fx"], "delete")
            raise
    return result


def prepare(ctx, codes, single):
    s = ctx.scene
    row = model.active(s)
    ids = [row.name] if single and row and row.obj and not row.locked else [r.name for r in model.picked(s)]
    if ids and codes == ("E05.00",) and not any(s.bae.layers[k].kind == "COMP" for k in ids):
        bpy.ops.bae.load("INVOKE_DEFAULT", filter_glob="*.c4d")
        return None
    if not ids and not all(code in catalog.RECORDS and code.startswith("P") for code in codes):
        if single:
            raise ValueError("请拖到一个可编辑的图层")
        # A double-click on an effect with no target does not create a solid.
        canvas.status["text"] = "请先选择要添加效果的图层"
        return None
    return ids


def apply(ctx, codes, *, single=False, before="", targets=None, table=None):
    from . import fx_geometry as geo
    from . import layerfx, point_tools, tracking
    from .dialogs import finish

    s = ctx.scene
    p = s.bae
    codes = tuple(codes)
    if not codes:
        return False
    ids = list(targets) if targets is not None else prepare(ctx, codes, single)
    if ids is None:
        return False
    if len(codes) == 1 and table is None and catalog.FX.get(codes[0]) in {"AMP", "LUT"}:
        bpy.ops.bae.color_table(
            "INVOKE_DEFAULT", uid=ids[0], targets="|".join(ids), before=before, kind=catalog.FX[codes[0]]
        )
        return False
    # A preset can be applied on an empty selection. Group compatible
    # presets onto one new layer without trying text animation on a solid.
    if not p.tool:
        canvas.status.clear()
    wanted = {}
    generated = {}
    success = {}
    failures = []
    handles = {}
    analyze = []
    open_tree = None
    nkeys = 0
    for code in codes:
        destinations = ids
        if not destinations:
            form = automatic(code)
            if form not in generated:
                label = catalog.RECORDS[code].label
                row = engine.create(s, form, label, first=s.frame_current, color=(1, 1, 1, 1))
                generated[form] = row.name
            destinations = [generated[form]]
        for name in destinations:
            row = p.layers.get(name)
            title = row.title if row else "已移除图层"
            if (
                code in catalog.VECTORS
                and len(destinations) > 1
                and row
                and (
                    row.kind not in {"SOLID", "SHAPE"}
                    or any(layerfx.kind_of(m) == "VECTOR_ART" for m in row.obj.modifiers)
                )
            ):
                failures.append(f"{title}  需要空白平面形状或纯色层")
                continue
            old = {geo.key(n) for n in geo.entries(row.obj)} if row and row.obj else set()
            try:
                item = apply_one(s, row, code, table)
            except ValueError as e:
                failures.append(f"{title}  {e}")
                continue
            if code in catalog.VECTORS:
                name = item.id_data.get("bae_id", name)
            row = p.layers[name]
            success.setdefault(name, []).append(code)
            if code in catalog.RECORDS:
                recent[code[0]] = code
            elif code in {"NOISE", "CLOUD", "FINE", "GAMMA"} or code in catalog.FX.values():
                recent["E"] = next((k for k, kind in catalog.FX.items() if kind == code), code)
            if code in catalog.ANIM:
                nkeys += int(item)
            new = [n for n in geo.entries(row.obj) if geo.key(n) not in old]
            if new:
                if before:
                    fx_stack.move(row.obj, new, before)
                wanted.setdefault(name, []).extend(geo.key(n) for n in new)
            if catalog.FX.get(code, code) in layerfx.CORNERS | {"PATH_TEXT"} and row.kind != "ADJUST":
                handles[name] = item.name
            if catalog.TRACK.get(code) in {"STABILIZE", "CAMERA_TRACK"}:
                analyze.append((name, item.name))
            if code in {"CUSTOM", "NODES"} and name == p.focus:
                open_tree = (item.node_tree if code == "CUSTOM" else item.node_group, row.obj)
    for name in generated.values():
        if name not in success and name in p.layers:
            from . import project

            asset = p.layers[name].asset_id
            engine.delete(s, p.layers[name])
            if asset:
                project.remove([asset])
    if not success:
        raise ValueError(failures[0] if failures else "没有可用的图层")
    if generated:
        model.select_ids(s, list(success), sync=False)
    elif p.focus not in success:
        p.focus = next(iter(success))
    row = model.active(s)
    selected = wanted.get(p.focus, [])
    fx_stack.focus(p, row, selected)
    canvas.key_selection.clear()
    if any(code not in catalog.ANIM for group in success.values() for code in group):
        p.tab = "FX"
    if selected:
        fx_stack.reveal(ctx, selected[0], remeasure=True)
    else:
        p.inspector_scroll = 0
    if nkeys:
        p.scroll = max(0, (p.layers.find(row.name) - 2) * 19)
    if p.focus in handles:
        point_tools.activate(s, "CORNER", handles[p.focus])
    if open_tree:
        workspace.show_nodes(ctx, *open_tree)
        p.library_scroll = 0
        p.query = ""
    if failures or len(success) > 1 or len(codes) > 1:
        message = f"已应用至 {len(success)} 个图层"
        if failures:
            message += f"    跳过 {len(failures)} 项    {failures[0]}"
        canvas.status["text"] = message
    elif nkeys:
        canvas.status["text"] = f"{catalog.RECORDS[codes[0]].label} · 已写入 {nkeys} 个关键帧"
    elif codes[0] in catalog.CONTROLLERS and codes[0] != "P04.08":
        canvas.status["text"] = "右键单击要控制的参数或秒表，选择关联控件"
    finish(ctx)
    for name, mod in analyze:
        tracking.action(ctx, p.layers[name], mod, "analyze")
    return True


def remove_all(ctx):
    from . import audiofx, cineware, expressions, layerfx, point_tools
    from .dialogs import finish

    s = ctx.scene
    count = 0
    for row in model.selection(s, unlocked=True):
        obj = row.obj
        if not obj:
            continue
        # Delete image effects, including native geometry-based effects.
        # Preserve shape content, text animators and ordinary modifiers.
        mods = [
            m.name
            for m in materials.modifiers(obj)
            if layerfx.kind_of(m) and layerfx.kind_of(m) not in {"TEXT_MOTION", "VECTOR_ART", "TRIM_PATHS"}
        ]
        if point_tools.state.get("uid") == row.name and s.bae.tool in {"POINT", "CORNER"}:
            point_tools.stop(s)
        for uid in reversed([n["bae_fx"] for n in materials.effects(obj)]):
            materials.change(obj, uid, "delete")
            count += 1
        for name in reversed(mods):
            materials.change(obj, "m:" + name, "delete")
            count += 1
        for controller in reversed(expressions.stack(obj)):
            expressions.change(s, row, "ctrl:" + controller["id"], "delete")
            count += 1
        for audio in reversed(audiofx.stack(obj)):
            audiofx.change(s, row, "au:" + audio["id"], "delete")
            count += 1
        if cineware.enabled(row):
            cineware.action(s, row, "remove")
            count += 1
    if not count:
        return False
    fx_stack.focus(s.bae, model.active(s), [])
    canvas.key_selection.clear()
    canvas.status["text"] = f"已移除 {count} 个效果"
    s.bae.inspector_scroll = 0
    finish(ctx)
    return True
