# SPDX-License-Identifier: GPL-3.0-or-later
"""Linked performances. Build native strip-time curves at edit time, never on playback."""
import bpy

from . import animation, engine, model, sequences
from .timing import Span, rate


def validate(root, items):
    if not items or not root.obj or not root.managed:
        raise ValueError("请选择含有图层的集合预合成")
    members = {root.obj, *(r.obj for r in items)}
    for r in items:
        obj = r.obj
        if (not obj or obj.parent not in members or not r.managed or r.native_parts or r.source
                or r.matte_id or r.is_matte or r.sound or r.media_length or obj.rigid_body
                or r.kind in {"INSTANCE", "CAMERA", "ADJUST", "MOVIE", "SOUND", "SHOT"}):
            raise ValueError("关联副本支持由物体、骨骼和普通子集合组成的预合成，请移出媒体、遮罩或外部依赖")
        for owner in animation.owners(obj):
            ad = owner.animation_data
            if ad and (ad.nla_tracks or (ad.action and owner != obj)):
                raise ValueError("关联副本目前支持物体及骨骼的活动动作，请先移出多轨或材质动画")


def duplicate(scene, row):
    from . import layer_clip

    p = scene.bae
    source = p.layers.get(row.get("source_group", "")) if row.kind == "INSTANCE" else row
    if not source or source.kind != "GROUP":
        raise ValueError("找不到源集合预合成")
    items = list(sequences.contents(p, source))
    validate(source, items)
    uid = source.name
    title = source.title + " · 关联"
    collection = bpy.data.collections.new(title)
    collection["bae_objects"] = True
    parent = p.layers.get(p.scope)
    (parent.collection if parent else engine.container(scene)).children.link(collection)
    control = engine.copy_object(row.obj)
    control.name = title
    objects = {source.obj: control}
    for item in items:
        obj = item.obj.copy()
        collection.objects.link(obj)
        obj["bae_helper"] = True
        obj["bae_link"] = item.name
        if "bae_id" in obj:
            del obj["bae_id"]
        obj.hide_select = True
        if obj.animation_data:
            obj.animation_data.action = None
        objects[item.obj] = obj
    layer_clip.relink(objects)
    fields = {key: getattr(row, key) for key in ("first", "end", "origin", "stretch", "enabled",
                                                "remap", "expanded", "vis_channels", "scale_linked")}
    linked = engine.insert_copy(scene, control, p.layers.find(row.name), dict(kind="INSTANCE", **fields))
    linked["source_group"] = uid
    linked.instance_group = collection
    engine.refresh(scene)
    model.select(scene, linked, sync=False)
    return linked


def timing(scene, row, source):
    # X is master time. Y is a frame in the source action, with source trim preserved.
    from .keys import Point

    mult = source.stretch / 100
    fps = rate(scene)
    if row.remap:
        curves = animation.channels(row)["M"].fcurves()
        if curves and curves[0].keyframe_points:
            return [(pt.co.x, source.origin + pt.co.y * fps * mult, Point.read(0, pt))
                    for pt in curves[0].keyframe_points], fps * mult
        return [(row.first, source.origin + row.obj["bae_seconds"] * fps * mult, None)], 1
    span = Span.read(row)
    return [(t, source.origin + span.source(t)*mult, None) for t in (row.first, row.end)], 1


def sync_action(obj, original, points, value_scale, first, end):
    ad = original.animation_data
    tracks = obj.animation_data_create().nla_tracks
    if not ad or not ad.action or not ad.action_slot:
        if tracks:
            tracks.remove(tracks[0])
        return
    if not tracks:
        strip = tracks.new().strips.new("BAE", 0, ad.action)
        strip.use_animated_time = True
    else:
        strip = tracks[0].strips[0]
        if strip.action != ad.action:
            strip.action = ad.action
    strip.action_slot = ad.action_slot
    # Cover the whole exposure, including holds outside the action's key range.
    strip.frame_end = max(strip.frame_end, end + 1)
    strip.frame_start = first - 1
    strip.frame_end = end + 1
    curve = strip.fcurves.find("strip_time")
    keys = curve.keyframe_points
    keys.clear()
    keys.add(len(points))
    for key, (x, y, pt) in zip(keys, points):
        if pt:
            pt.write(key, x, 1, value_scale, pt)
            dy = y - key.co.y
            key.co.y = y
            key.handle_left.y += dy
            key.handle_right.y += dy
        else:
            key.co = (x, y)
            key.interpolation = "LINEAR"
    curve.update()
    obj.update_tag()


def sync(scene, row):
    p = scene.bae
    source = p.layers.get(row.get("source_group", ""))
    if not source or not row.instance_group:
        return
    points, scale = timing(scene, row, source)
    signature = repr((points, scale, row.first, row.end))
    changed = row.get("strip_clock") != signature
    for obj in row.instance_group.objects:
        item = p.layers.get(obj.get("bae_link", ""))
        if not item or not item.obj:
            continue
        ad = item.obj.animation_data
        action = ad.action if ad else None
        tracks = obj.animation_data.nla_tracks if obj.animation_data else ()
        strip = tracks[0].strips[0] if tracks and tracks[0].strips else None
        if (changed or (strip.action if strip else None) != action
                or (strip and ad and strip.action_slot != ad.action_slot)):
            sync_action(obj, item.obj, points, scale, row.first, row.end)
        start, end, enabled = item.first, item.end, item.enabled
        for parent in sequences.ancestors(p, item):
            if parent == source:
                break
            start, end = max(start, parent.first), min(end, parent.end)
            enabled &= parent.enabled
        for prop in ("hide_render", "hide_viewport"):
            fc = engine.driver_for(obj, prop) or obj.driver_add(prop)
            d = fc.driver
            # The controller already inherits the enclosing shot's exposure and solos.
            if row.remap:
                clock = f"({source.origin}+seconds*{rate(scene)*source.stretch/100})"
            else:
                clock = f"({source.origin}+(frame-({row.origin}))*{source.stretch/row.stretch})"
            expr = f"hidden or not ({start} <= {clock} < {end})" if enabled else "True"
            if d.expression != expr or not d.variables:
                engine.bind(d, row.obj, prop, "hidden")
                if row.remap:
                    var = d.variables.new()
                    var.name = "seconds"
                    var.type = "SINGLE_PROP"
                    var.targets[0].id = row.obj
                    var.targets[0].data_path = '["bae_seconds"]'
                d.expression = expr
                obj.update_tag()
    if changed:
        row["strip_clock"] = signature


def remove(row):
    group = row.instance_group
    if not group:
        return
    row.instance_group = None
    for obj in list(group.objects):
        if obj.get("bae_link") and len(obj.users_collection) == 1:
            bpy.data.objects.remove(obj, do_unlink=True)
    if not group.objects and not group.children:
        bpy.data.collections.remove(group)
