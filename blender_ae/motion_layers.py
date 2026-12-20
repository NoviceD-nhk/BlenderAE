# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer and selection tools shared by the animation dock and the layer menu."""

from types import SimpleNamespace

from mathutils import Vector

from . import animation, canvas, engine, keys, model, project, property_groups
from .timing import Span


def rows(scene, count=1):
    items = model.picked(scene)
    if len(items) < count:
        raise ValueError("请至少选中两个未锁定的图层" if count > 1 else "请先在时间轴选中图层")
    return items


def reverse(scene):
    chosen = {r.name for r in rows(scene, 2)}
    layers = scene.bae.layers
    new = reversed([r.name for r in layers if r.name in chosen])
    order = [next(new) if r.name in chosen else r.name for r in layers]
    for pos, key in enumerate(order):
        if layers[pos].name != key:
            layers.move(layers.find(key), pos)
    engine.refresh(scene)


def rename(scene, base="", prefix="", suffix="", separator=" ", serial="AFTER", start=1, padding=2):
    for i, row in enumerate(rows(scene)):
        text = base.strip() or row.title
        number = str(i + start).zfill(padding)
        if serial == "BEFORE":
            text = number + separator + text
        elif serial == "AFTER":
            text += separator + number
        row.label = prefix + text + suffix


def flip(scene, axis):
    for r in rows(scene):
        ch = animation.channels(r)["S"]
        if ch.drivers(axis):
            raise ValueError("缩放正由控制器驱动")
    for r in rows(scene):
        ch = animation.channels(r)["S"]
        ch.set(axis, -ch.values()[axis])
        ch.auto(scene.frame_current_final, axis)


def parent(scene, alt=False):
    group = rows(scene, 2)
    if alt:
        group.reverse()
    # Simulate the final graph before touching the existing hierarchy.
    target = {a.obj: b.obj for a, b in zip(group, group[1:])}
    for item in target:
        seen = set()
        while item:
            if item in seen:
                raise ValueError("所选顺序会形成循环，请先解除末层的父级")
            seen.add(item)
            item = target.get(item, item.parent)
    for a, b in zip(group, group[1:]):
        engine.set_parent(a, b)
    scene.bae.column_parent = True


def null(scene, *, label="空对象", attach=True, selection=None, select=True):
    chosen = model.picked(scene) if selection is None else selection
    first = min((r.first for r in chosen), default=scene.frame_start)
    end = max((r.end for r in chosen), default=scene.frame_end + 1)
    ids = [r.name for r in chosen]
    items = {r.obj for r in chosen if r.obj}
    roots = [r.name for r in chosen if r.obj and r.obj.parent not in items]
    center = sum((o.matrix_world.translation for o in items), Vector((0, 0, 0))) / max(1, len(items))
    row = engine.create(scene, "NULL", label, first=first, duration=end - first)
    uid = row.name
    row.obj.location = center
    row.obj.matrix_world.translation = center
    layers = scene.bae.layers
    if attach and roots:
        for key in roots:
            engine.set_parent(layers[key], row)
        scene.bae.column_parent = True
    if ids:
        pos = min(layers.find(s) for s in ids)
        if pos > 1:
            layers.move(layers.find(uid), pos - 1)
    if select:
        model.select(scene, layers[uid])
    return layers[uid]


def grab(scene):
    target = canvas.key_selection.target
    if not target:
        target = next(((r, k) for r, k, t in canvas.key_selection), None)
    if not target:
        raise ValueError("请先点一个属性名称或关键帧")
    uid, tag = target
    src = scene.bae.layers.get(uid)
    if not src:
        raise ValueError("找不到选中的属性")
    orig = animation.resolve(src, tag)
    if not orig:
        raise ValueError("无法识别这个属性")
    info = SimpleNamespace(tag=tag, effect=keys.identify(src, tag))
    selected = rows(scene)
    if len(selected) == 1:
        selected = [r for r in scene.bae.layers if not r.locked]
    matches = set()
    active = []
    for r in selected:
        candidate = keys.destination(r, info, None)
        dst = animation.resolve(r, candidate)
        if not dst or dst.label != orig.label or keys.signature(dst) != keys.signature(orig):
            continue
        r.expanded = (
            candidate
            if len(candidate) == 1
            else ("I" if tag.startswith("pin:") else "V" if tag.startswith("mask:") else "E")
        )
        if r.expanded == "E":
            property_groups.reveal(r, property_groups.item_id(candidate))
        r.hidden_props = ""
        matches.update((r.name, candidate, t) for t in dst.times())
        active.append(r.name)
    model.select_ids(scene, active, focus=uid)
    keys.highlight(scene, matches, target, sync=False)


def sort_project(scene, include_nested=False):
    categories = {
        "COMP": "合成",
        "MOVIE": "视频",
        "SOUND": "音频",
        "PSD": "分层图片",
        "IMAGE": "图片",
        "C4D": "三维文件",
    }
    groups = {}
    selected = project.selection(scene)
    for uid, item in project.items().items():
        if item.kind == "FOLDER" or (item.parent and not include_nested):
            continue
        if selected and uid not in selected:
            continue
        group = categories.get(item.kind, "其他")
        if item.scene and item.scene.bae.is_source:
            group = "预合成"
        if item.asset and item.asset.sequence:
            group = "图片序列"
        groups.setdefault(group, []).append(uid)
    if not groups:
        raise ValueError("没有需要归类的项目，已整理的文件夹会保留")
    for title, ids in groups.items():
        key = project.folder(scene, title, "motion/" + title).name
        project.organize(scene, ids, key)
    scene.bae.tab = "PROJECT"
    canvas.status["text"] = f"已将 {sum(map(len, groups.values()))} 个项目归入 {len(groups)} 个文件夹"


def stagger(scene, distance, mode="FIRST", end=False, reverse=False):
    group = rows(scene, 2)
    if reverse:
        group.reverse()
    start = group[0].end if end else group[0].first
    plans = []
    for i, r in enumerate(group):
        span = Span.read(r)
        if mode == "OFFSET":
            shift = distance * i
        elif mode == "QUEUE" and i:
            shift = plans[-1][1].end + distance - span.first
        elif mode == "RANGE":
            shift = start + round(i * distance / (len(group) - 1)) - (span.end if end else span.first)
        else:
            shift = start + distance * i - (span.end if end else span.first)
        plans.append((r, span.shift(shift)))
    for r, span in plans:
        engine.change_span(scene, r, span)


def echo(scene, count, delay, falloff=0.76):
    originals = [r.name for r in rows(scene)]
    layers = scene.bae.layers
    added = []
    try:
        for uid in originals:
            original = layers[uid]
            if original.kind in {"LIGHT", "CAMERA", "SOUND", "ADJUST"}:
                raise ValueError("请选中画面或空对象")
        for uid in originals:
            for i in range(1, count + 1):
                source = layers[uid]
                name = source.title
                span = Span.read(source).shift(i * delay)
                child = engine.duplicate(scene, source)
                cid = child.name
                added.append(cid)
                child.label = f"{name} · 残影 {i}"
                child.obj["bae_echo_source"] = uid
                engine.change_span(scene, child, span)
                opacity = animation.channels(child).get("T")
                if opacity and opacity.label == "不透明度" and not opacity.drivers():
                    animation.isolate(opacity.owner)
                    weight = falloff**i
                    for curve in opacity.fcurves():
                        for pt in curve.keyframe_points:
                            pt.co.y *= weight
                            pt.handle_left.y *= weight
                            pt.handle_right.y *= weight
                        curve.update()
                    opacity.set(3, opacity.values()[0] * weight)
                layers.move(layers.find(cid), layers.find(uid) + i - 1)
    except Exception:
        for cid in reversed(added):
            if cid in layers:
                engine.delete(scene, layers[cid])
        raise
    engine.refresh(scene)
    model.select_ids(scene, added)
