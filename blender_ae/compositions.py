# SPDX-License-Identifier: GPL-3.0-or-later
"""Nested, collapsed 3D layers. No frame renders, editor frame changes or baked geometry.

A source is an editable scene. A parent occurrence owns native evaluated objects,
using a separate NLA strip time F-curve per action. Geometry is shared unless it
needs animated data, a per-occurrence material or a movie offset.
"""

import math

import bpy

from . import animation, canvas, engine, layer_space, model, workspace
from .timing import Span, frame_epsilon, nearest, rate, snap_frame

TAG = "bae_proxy"


def sample(scene, row, t):
    """Parent frame -> local source frame, without prematurely rounding time."""
    seconds = Span.read(row).source(t) / rate(scene)
    if row.remap:
        fc = animation.channels(row)["M"].fcurves()
        seconds = fc[0].evaluate(t) if fc else row.obj.get("bae_seconds", 0.0)
    t = row.source.frame_start + seconds * rate(row.source)
    return snap_frame(t) if row.remap else t


def local_time(path, t):
    for parent, row in path:
        t = sample(parent, row, t)
    return t


def native_time_curve(owner, path):
    data = owner.animation_data
    if not data or not data.action or not data.action_slot:
        return
    act, slot = data.action, data.action_slot
    data.action = None
    data.use_nla = True
    track = data.nla_tracks.new()
    track.name = "合成时间"
    strip = track.strips.new("源动画", 0, act)
    strip.action_slot = slot
    strip.frame_start = -1000000
    strip.frame_end = 1000000
    strip.use_animated_time = True
    write_time(strip, path)


def write_time(strip, path):
    root_scene, root = path[0]
    fc = next((f for f in strip.fcurves if f.data_path == "strip_time"), None)
    if not fc:
        strip.strip_time = 0
        strip.keyframe_insert(data_path="strip_time", frame=0)
        fc = strip.fcurves.find("strip_time")
    if not fc:
        raise RuntimeError("无法建立合成时间曲线")
    # Linear stretch only requires two points. A remap is sampled in the small
    # visible interval, never as rendered frames or a geometry cache.
    if any(r.remap for _, r in path):
        a = max(root.first, root_scene.frame_start)
        b = min(root.end, root_scene.frame_end + 1)
        frames = range(a, max(a + 2, b + 1))
    else:
        frames = (root.first, root.end)
    points = fc.keyframe_points
    points.clear()
    points.add(len(frames))
    vals = []
    for frame in frames:
        vals.extend((frame, local_time(path, frame)))
    points.foreach_set("co", vals)
    for pt in points:
        pt.interpolation = "LINEAR"
    fc.extrapolation = "LINEAR"
    fc.update()


def clock_target(scene, path, index):
    """Find the remap property evaluated at this occurrence's local time.
    In a nested render the enclosing surface lives in the host scene.
    The source object alone would use the editor playhead for every copy.
    """
    if not index:
        return path[0][1].obj
    root = path[0][1].name
    route = "/".join(r.name for _, r in path[1 : index + 1])
    host = scene or path[0][0]
    while host:
        for obj in host.objects:
            if obj.get(TAG) == root and obj.get("bae_route") == route and not obj.get("bae_audio_only"):
                return obj
        host = host.get("bae_host_scene")
    return path[index][1].obj


def driver_clock(driver, path, scene=None):
    engine.clear_variables(driver)
    # Collapse consecutive linear maps. The last remap is already evaluated
    # in the accumulated time of all its parents by the proxy's NLA strip.
    symbol = "frame"
    scale, offset = 1.0, 0.0
    for i, (sc, r) in enumerate(path):
        if r.remap:
            engine.bind(driver, clock_target(scene, path, i), '["bae_seconds"]', "source_time")
            symbol = "source_time"
            scale, offset = rate(r.source), r.source.frame_start
        else:
            k = rate(r.source) / rate(sc) * 100 / r.stretch
            scale, offset = scale * k, (offset - r.origin) * k + r.source.frame_start
    if scale == 1 and offset == 0:
        return symbol
    return f"({symbol}*{scale:.12g}{offset:+.12g})"


def permitted(scene, row):
    return row.enabled and (row.solo or not any(r.solo and r.kind != "CAMERA" for r in scene.bae.layers))


def hidden_at(driver, segments, scene=None):
    """Return a visibility expression in the occurrence's parent clock."""
    # Flatten affine time maps so deep nesting keeps a small expression.
    checks = []
    symbol = "frame"
    a, b = 1.0, 0.0
    low, high = -1e12, 1e12
    lower_open = upper_closed = False
    for i, (parent, row) in enumerate(segments):
        if (
            i > 0
            and segments[i - 1][1].obj.get("bae_cine")
            and row.name in segments[i - 1][1].obj.get("bae_cine_hidden", "").split("|")
        ):
            checks = ["True"]
            break
        if not row.stage and not row.is_matte and not permitted(parent, row):
            checks = ["True"]
            break
        # Compare integer cuts with the same tolerance as sample(). This
        # prevents 1.33333325 s * 30 from leaking frame 40 into [20,40).
        first = row.first - (frame_epsilon(row.first) if symbol != "frame" else 0)
        end = row.end - (frame_epsilon(row.end) if symbol != "frame" else 0)
        # Solving first <= a*t+b < end with negative a swaps both the
        # endpoints and their inclusion. Preserve exact cuts at subframes.
        left, right = (first - b) / a, (end - b) / a
        if a < 0:
            left, right = right, left
        if left > low or (left == low and a < 0):
            low, lower_open = left, a < 0
        if right < high or (right == high and a > 0):
            high, upper_closed = right, a < 0
        if i == len(segments) - 1 or row.remap:
            lop, hip = ("<=" if lower_open else "<"), (">" if upper_closed else ">=")
            checks.append(f"({symbol}{lop}{low:.12g} or {symbol}{hip}{high:.12g})")
            if i == len(segments) - 1:
                break
            v = driver.variables.new()
            v.name = f"src{i}"
            v.type = "SINGLE_PROP"
            v.targets[0].id = clock_target(scene, segments, i)
            v.targets[0].data_path = '["bae_seconds"]'
            symbol = v.name
            a, b = rate(row.source), row.source.frame_start
            low, high = -1e12, 1e12
            lower_open = upper_closed = False
        else:
            scale = rate(row.source) / rate(parent) * 100 / row.stretch
            a, b = a * scale, (b - row.origin) * scale + row.source.frame_start
    return " or ".join(checks)


def visible_driver(obj, path, sc, child):
    segments = path + [(sc, child)]
    scene = next(iter(layer_space.users(obj)), path[0][0])
    hide_surface = child.kind == "COMP" and not child.stage and obj.type == "MESH"
    if child.kind == "ADJUST":
        from . import adjustment

        t = adjustment.tree(obj)
        socket = t.nodes["BA.Result"].inputs[0]
        driver = socket.driver_add("default_value").driver
        engine.bind(driver, obj, "color[3]", "amount")
        driver.expression = f"0 if ({hidden_at(driver, segments, scene)}) else amount"
        hide_surface = not obj.get("bae_mask_pass")
    for attr in ("hide_render", "hide_viewport"):
        d = engine.driver_for(obj, attr) or obj.driver_add(attr)
        driver = d.driver
        engine.clear_variables(driver)
        driver.expression = "True" if hide_surface else hidden_at(driver, segments, scene)
    obj.update_tag()


def copy_materials(src, obj, path):
    seen = set()
    for slot in obj.material_slots:
        mat = slot.material
        if not mat or mat in seen:
            continue
        seen.add(mat)
        if not (
            mat.animation_data
            or (mat.node_tree and mat.node_tree.animation_data)
            or any(n.node_tree.animation_data for n in materials_effects(mat))
            or src.kind in {"MOVIE", "FLAT"}
            or src.stage
        ):
            continue
        m = mat.copy()
        m["bae_instance"] = True
        slot.link = "OBJECT"
        slot.material = m
        native_time_curve(m, path)
        if m.node_tree:
            native_time_curve(m.node_tree, path)
            if src.kind == "FLAT" and not src.stage:
                from . import flat

                n = m.node_tree.nodes.get("BA.Flat")
                if n and n.node_tree:
                    n.node_tree = flat.copy_clock(n.node_tree)
                    n.node_tree["bae_instance"] = True
                    flat.write_clock(n.node_tree, path + [(src.id_data, src)])
            if mix := m.node_tree.nodes.get("BA.FrameMix"):
                from . import frame_mix

                mix.node_tree = frame_mix.copy(mix.node_tree)
                mix.node_tree["bae_instance"] = True
            sampled = any(n.node_tree.get("bae_filter") for n in materials_effects(m))
            for n in materials_effects(m):
                if n.node_tree.animation_data or sampled:
                    n.node_tree = n.node_tree.copy()
                    n.node_tree["bae_instance"] = True
                    native_time_curve(n.node_tree, path)
            if sampled:
                from . import materials

                mask = m.node_tree.nodes.get("BA.Mask")
                if mask:
                    mask.node_tree = mask.node_tree.copy()
                    mask.node_tree["bae_instance"] = True
                materials.rewire(obj, materials.effects(obj))


def materials_effects(mat):
    if mat.node_tree:
        yield from (n for n in mat.node_tree.nodes if n.get("bae_fx") and n.node_tree)


def proxy_objects(scene, uid):
    return [o for o in scene.objects if o.get(TAG) == uid]


def remove_proxies(scene, uid):
    from . import flat, projected

    mats = set()
    groups = set()
    for obj in proxy_objects(scene, uid):
        if len(layer_space.users(obj)) != 1:
            continue
        if obj.get(layer_space.CONTROL):
            layer_space.release_transform(obj)
        if obj.get(projected.LINK):
            projected.dispose(scene, obj, obj[projected.LINK])
        if obj.get("bae_adjust_tree"):
            from . import adjustment

            t = adjustment.tree(obj)
            if t and t.get("bae_instance"):
                adjustment.detach(scene, t)
                adjustment.dispose(t)
        for slot in obj.material_slots:
            if slot.material and slot.material.get("bae_instance"):
                mats.add(slot.material)
        strip = scene.sequence_editor and scene.sequence_editor.strips.get(obj.get("bae_strip", ""))
        if strip:
            from . import audiofx

            sound = strip.sound
            strip.driver_remove("volume")
            scene.sequence_editor.strips.remove(strip)
            audiofx.drop(sound)
        groups.update(
            m.node_group
            for m in obj.modifiers
            if m.type == "NODES" and m.node_group and m.node_group.get("bae_instance")
        )
        data = obj.data if obj.data and obj.data.get("bae_instance") else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if data and data.users == 0:
            bpy.data.batch_remove(ids=(data,))
    for m in mats:
        if m.users == 0:
            groups.update(n.node_tree for n in materials_effects(m) if n.node_tree.get("bae_instance"))
            pic = m.node_tree.nodes.get("BA.Flat") if m.node_tree else None
            image_group = pic.node_tree if pic else None
            if m.node_tree and (mix := m.node_tree.nodes.get("BA.FrameMix")):
                groups.add(mix.node_tree)
            mask = m.node_tree.nodes.get("BA.Mask") if m.node_tree else None
            if mask and mask.node_tree.get("bae_instance"):
                groups.add(mask.node_tree)
            bpy.data.materials.remove(m)
            if image_group and not image_group.users:
                flat.release(image_group)
    for tree in sorted(groups, key=lambda t: bool(t.get("bae_frame_mix"))):
        if tree.users == 0 and tree.get("bae_frame_mix"):
            from . import frame_mix

            frame_mix.release(tree)
        elif tree.users == 0:
            bpy.data.node_groups.remove(tree)


def update_media(scene, path, child, obj):
    if child.frame_mix or child.source and child.source.get("bae_frame_mix"):
        scene["bae_frame_mix"] = True
    if child.kind == "MOVIE" and not obj.get("bae_audio_only") and obj.active_material:
        t = obj.active_material.node_tree
        n = t.nodes.get("BA.Image") if t else None
        if n:
            u = n.image_user
            d = u.driver_add("frame_offset").driver
            value = driver_clock(d, path, scene)
            scale = child.media_fps / rate(path[-1][1].source) * 100 / child.stretch
            value = f"({value}-{child.origin:.9g})*{scale:.9g}"
            if child.remap:
                engine.bind(d, obj, '["bae_seconds"]', "seconds")
                value = f"seconds*{child.media_fps:.9g}"
            d.expression = f"max(0,min({u.frame_duration - 1},floor({value}+.00001)))-(floor(frame)%{u.frame_duration})"
            from . import sampling

            n["bae_media_clock"] = value
            n["bae_media_fps"] = child.media_fps
            sampling.refresh_image(n)
            from . import temporal

            temporal.refresh(obj, scene)
    if not child.sound:
        return
    strip = scene.sequence_editor and scene.sequence_editor.strips.get(obj.get("bae_strip", ""))
    if not strip:
        return
    from . import audio_time, levels

    levels.bind(strip, child, obj, path)
    strip.mute = any(not levels.audible(sc, r) for sc, r in path) or not levels.audible(
        child.id_data, child
    )
    if strip.mute:
        return
    if audio_time.sync(strip, path + [(child.id_data, child)]):
        return
    low, high = -1e8, 1e8
    scale, offset = 1, 0
    for sc, row in path:
        low, high = max(low, (row.first - offset) / scale), min(high, (row.end - offset) / scale)
        k = rate(row.source) / rate(sc) * 100 / row.stretch
        scale, offset = scale * k, (offset - row.origin) * k + row.source.frame_start
    low = max(low, (child.first - offset) / scale)
    high = min(high, (child.end - offset) / scale)
    strip.mute = high <= low
    if strip.mute:
        return
    origin = nearest((child.origin - offset) / scale)
    strip.retiming_keys.reset()
    strip.content_start = origin
    strip.left_handle = origin
    strip.right_handle = origin + strip.content_duration
    dur = nearest((child.media_length or strip.content_duration) * child.stretch / 100 / scale)
    if dur != strip.content_duration and dur > 1:
        strip.retiming_keys.add(timeline_frame=origin)
        if len(strip.retiming_keys) > 1:
            strip.retiming_keys[-1].timeline_frame = origin + dur
    strip.right_handle = nearest(high)
    strip.left_handle = nearest(low)


def spawn(scene, parent, path, collection):
    src = path[-1][1].source
    cine = path[-1][1].obj.get("bae_cine")
    mode = path[-1][1].obj.get("bae_cine_pass", 0)
    pairs = {}
    for child in src.bae.layers:
        if (
            not child.obj
            or child.kind == "CAMERA"
            and not (
                cine
                or scene.get("bae_shot")
                and path[-1][1].name == (scene.get("bae_branch") or scene["bae_shot"]).split("/")[-1]
            )
        ):
            continue
        obj = child.obj.copy()
        if obj.get(layer_space.CONTROL):
            layer_space.clone_transform(obj, path)
        obj.name = "· " + child.title
        collection.objects.link(obj)
        obj[TAG] = path[0][1].name
        obj["bae_route"] = "/".join([r.name for _, r in path[1:]] + [child.name])
        obj.hide_select = True
        if obj.data and obj.data.animation_data:
            obj.data = obj.data.copy()
            obj.data["bae_instance"] = True
            native_time_curve(obj.data, path)
        native_time_curve(obj, path)
        # Internal geometry-node controls live on the tree, while exposed
        # modifier sockets belong to the object. Give both the same clock.
        for m in obj.modifiers:
            if (
                m.type == "NODES"
                and m.node_group
                and m.node_group.animation_data
                and m.node_group.animation_data.action
            ):
                m.node_group = m.node_group.copy()
                m.node_group["bae_instance"] = True
                native_time_curve(m.node_group, path)
        if cine and mode and obj.active_material:
            from . import cineware

            cineware.pass_material(obj, mode)
        else:
            copy_materials(child, obj, path)
        if child.kind == "ADJUST":
            from . import adjustment

            adjustment.instance(child, obj, path)
        visible_driver(obj, path, src, child)
        if child.sound and not scene.get("bae_shot"):
            from . import audiofx

            source = engine.sound_strip(src, child)
            if source:
                strip = audiofx.attach(scene, obj, source.sound, 0)
                obj["bae_strip"] = strip.name
        update_media(scene, path, child, obj)
        pairs[child.obj] = obj
        if child.stage:
            from . import projected

            projected.instantiate(scene, obj, path + [(src, child)])
        elif child.source and child.kind == "COMP":
            spawn(scene, obj, path + [(src, child)], collection)
        if child.source and (child.kind == "FLAT" or child.stage) and not scene.get("bae_shot"):
            audio_layers(scene, path + [(src, child)])
    for orig, proxy in pairs.items():
        proxy.parent = pairs.get(orig.parent, parent)
        # Assigning a different parent ID resets Blender's inverse. Keep the
        # bind offset of every internal link, including animated camera rigs.
        if orig.parent in pairs:
            proxy.matrix_parent_inverse = orig.matrix_parent_inverse
        else:
            proxy.matrix_parent_inverse.identity()
        for m in proxy.modifiers:
            if m.type == "MIRROR" and m.mirror_object in pairs:
                m.mirror_object = pairs[m.mirror_object]
        for constraint in proxy.constraints:
            if getattr(constraint, "target", None) in pairs:
                constraint.target = pairs[constraint.target]


def rebuild(scene, row):
    from . import collapsed, native_groups, projected

    if row.native_parts:
        native_groups.update_source(row)
        return
    if row.source and row.source.get(native_groups.SOURCE):
        native_groups.populate(row.source)
    if collapsed.needs(row):
        projected.build(scene, row)
        return
    if row.kind == "COMP" and row.stage:
        projected.release(scene, row)
    if row.kind == "FLAT":
        from . import flat

        if row.stage or not flat.eligible(row.source.bae.layers):
            projected.build(scene, row)
        else:
            flat.rebuild(scene, row)
        return
    remove_proxies(scene, row.name)
    if row.source and row.obj:
        spawn(scene, row.obj, [(scene, row)], engine.container(scene))


def flat_audio(scene, row):
    """A collapsed picture still owns independently retimed sound strips."""
    remove_proxies(scene, row.name)
    audio_layers(scene, [(scene, row)])


def audio_layers(scene, path):
    from . import audiofx

    source = path[-1][1].source
    from . import levels

    for child in source.bae.layers:
        if not levels.present(child):
            continue
        # The outer mix needs one gain property per occurrence, evaluated
        # in that occurrence's clock, even when its picture is flattened.
        src = engine.sound_strip(source, child)
        obj = child.obj.copy()
        native_time_curve(obj, path)
        engine.container(scene).objects.link(obj)
        obj[TAG] = path[0][1].name
        obj["bae_route"] = "/".join([r.name for _, r in path[1:]] + [child.name])
        obj["bae_audio_only"] = True
        obj.hide_select = obj.hide_render = obj.hide_viewport = True
        levels.ensure(obj)
        if src:
            obj["bae_strip"] = audiofx.attach(scene, obj, src.sound, 0).name
            update_media(scene, path, child, obj)
        if child.source:
            audio_layers(scene, path + [(source, child)])


def owners(obj):
    yield obj
    if control := obj.get(layer_space.CONTROL):
        yield control
    if obj.get("bae_audio_only"):
        return
    if obj.get("bae_adjust_tree"):
        from . import adjustment

        yield from adjustment.owners(obj)
    if obj.data and obj.data.get("bae_instance"):
        yield obj.data
    for m in obj.modifiers:
        if m.type == "NODES" and m.node_group and m.node_group.get("bae_instance"):
            yield m.node_group
    for slot in obj.material_slots:
        m = slot.material
        if m and m.get("bae_instance"):
            yield m
            if m.node_tree:
                yield m.node_tree
                for n in materials_effects(m):
                    if n.node_tree.get("bae_instance"):
                        yield n.node_tree


def clock_proxy(obj, chain, src, child):
    for owner in owners(obj):
        ad = owner.animation_data
        track = ad.nla_tracks.get("合成时间") if ad else None
        if track and track.strips:
            write_time(track.strips[0], chain)
    if not child.source or obj.get("bae_audio_only"):
        return True
    from . import projected

    if obj.get(projected.LINK):
        return projected.update(obj[projected.LINK], *chain[0])
    if child.kind == "FLAT" and obj.active_material:
        from . import flat

        t = obj.active_material.node_tree.nodes.get("BA.Flat")
        if t:
            flat.write_clock(t.node_tree, chain + [(src, child)])
    return True


def retime(scene, row, *, timing=True):
    if not row.source or not row.obj or row.native_parts:
        return
    from . import levels

    if levels.present(row):
        levels.ensure(row.obj)
    surface = row.kind == "FLAT" or row.stage
    if surface and timing:
        from . import flat, projected

        if row.stage:
            projected.retime(scene, row)
        else:
            flat.retime(scene, row)
    proxies = proxy_objects(scene, row.name)
    if not proxies:
        if surface:
            if row.source.sequence_editor and any(
                strip.type == "SOUND" for strip in row.source.sequence_editor.strips
            ):
                flat_audio(scene, row)
            return
        rebuild(scene, row)
        return
    for obj in proxies:
        path = [(scene, row)]
        src = row.source
        route = obj["bae_route"].split("/")
        for name in route[:-1]:
            source_row = src.bae.layers[name]
            path.append((src, source_row))
            src = source_row.source
        child = src.bae.layers.get(route[-1])
        if not child:
            rebuild(scene, row)
            return
        if timing and not clock_proxy(obj, path, src, child):
            rebuild(scene, row)
            return
        if not surface and not obj.get("bae_audio_only"):
            visible_driver(obj, path, src, child)
        update_media(scene, path, child, obj)


def default_camera(scene):
    """Neutral camera for a composition without a camera layer."""
    cam = next(
        (o for o in scene.objects if o.type == "CAMERA" and o.get("bae_helper") and not o.get(TAG)), None
    )
    return cam or new_default_camera(scene, "默认摄像机")


def new_default_camera(scene, name):
    data = bpy.data.cameras.new(name)
    data.sensor_fit = "HORIZONTAL"
    data.sensor_width = data.lens = 36.0
    data.display_size = 0.6
    cam = bpy.data.objects.new(name, data)
    cam.location.z = scene.bae.width
    cam["bae_helper"] = True
    cam.hide_select = True
    engine.container(scene).objects.link(cam)
    return cam


def nest(scene, title):
    selected = model.selection(scene)
    if not selected or any(not r.obj or r.locked for r in selected):
        raise ValueError("请先选择可编辑图层")
    objects = {r.obj for r in selected}
    from . import physics

    if any(physics.is_simulated(o) for o in objects):
        raise ValueError("请先把物理模拟转换为普通关键帧，再预合成")
    ids = {r.name for r in selected}
    if any(r.matte_id and ((r.name in ids) != (r.matte_id in ids)) for r in scene.bae.layers):
        raise ValueError("请把遮罩源和使用它的图层一起预合成")

    has_camera = any(r.kind == "CAMERA" for r in selected)
    if any(not r.managed or len(layer_space.users(r.obj)) > 1 for r in selected):
        raise ValueError("原生场景物体请先复制为独立图层，再预合成")
    if any(r.obj.parent and r.obj.parent not in objects for r in selected) or any(
        r.obj and r.obj not in objects and r.obj.parent in objects for r in scene.bae.layers
    ):
        raise ValueError("请把存在父子关系的图层一起预合成")
    for r in selected:
        if r.obj.animation_data and r.obj.animation_data.nla_tracks:
            raise ValueError("已有多轨动画的物体需要先整理为单个动作")
    rows = scene.bae.layers
    index = rows.find(selected[0].name)
    first, end = min(r.first for r in selected), max(r.end for r in selected)
    src = engine.new_scene(
        title,
        camera=False,
        width=scene.render.resolution_x,
        height=scene.render.resolution_y,
        fps=scene.render.fps,
        duration=max(2, end - first),
    )
    src.render.fps_base = scene.render.fps_base
    src.bae.width = scene.bae.width
    src.bae.is_source = True
    src.world = scene.world
    src.render.engine = scene.render.engine
    src.view_settings.view_transform = scene.view_settings.view_transform
    target = engine.container(src)
    src.camera = default_camera(src)
    if scene.camera in objects:
        scene.camera = next(
            (r.obj for r in scene.bae.layers if r.kind == "CAMERA" and r.obj not in objects and r.enabled),
            None,
        ) or default_camera(scene)
    ids = [r.name for r in selected]
    for uid in ids:
        original = rows[uid]
        if original.source:
            remove_proxies(scene, uid)
        inner = src.bae.layers.add()
        for key in original.bl_rna.properties.keys():
            if key not in {"rna_type", "native_parts"}:
                setattr(inner, key, getattr(original, key))
        inner.name = uid
        obj = inner.obj
        target.objects.link(obj)
        for c in list(obj.users_collection):
            if c != target and c in list(scene.collection.children) and c.get("bae_objects"):
                c.objects.unlink(obj)
        inner.selected = False
        if inner.kind == "ADJUST":
            from . import adjustment

            group = adjustment.tree(obj)
            adjustment.detach(scene, group)
            effect = src.compositor_effects.new(inner.title)
            effect.node_group = group
        if inner.sound:
            strip = engine.sound_strip(scene, original)
            if strip:
                from . import audiofx

                sound = strip.sound
                inner.sound = audiofx.attach(src, obj, sound, nearest(inner.origin - first)).name
                strip.driver_remove("volume")
                scene.sequence_editor.strips.remove(strip)
                audiofx.drop(sound)
            else:
                inner.sound = ""
        engine.change_span(src, inner, Span.read(inner).shift(-first))
        if not first:
            engine.update_media(src, inner)
        rows.remove(rows.find(uid))
    src.bae.layers[0].selected = True
    src.bae.focus = src.bae.layers[0].name
    engine.refresh(src)
    from . import flat

    use_plane = flat.eligible(src.bae.layers)
    kind = "FLAT" if use_plane or has_camera or any(r.is_2d for r in src.bae.layers) else "COMP"
    return place(scene, src, first, duration=end - first, index=index, kind=kind, title=title)


def place(scene, src, first, *, duration=None, index=0, kind="FLAT", title=None):
    """A fresh occurrence. Keep the source scene editable across compositions."""
    from . import materials, project

    if project.depends_on(src, scene):
        raise ValueError("合成不能嵌套自身或其上级合成")
    title = title or src.name
    length = (src.frame_end + 1 - src.frame_start) * rate(scene) / rate(src)
    if duration is None:
        duration = max(1, nearest(length))
    w = scene.bae.width * src.render.resolution_x / scene.render.resolution_x
    h = w * engine.aspect(src)

    obj = bpy.data.objects.new(title, engine.flat_mesh(title, w, h))
    materials.add_anchor(obj)
    materials.create(obj)
    obj["bae_size"] = (w, h)
    engine.container(scene).objects.link(obj)
    if kind == "FLAT":
        engine.align_plane(scene, obj, first=first)
    row = engine.add_row(
        scene,
        obj,
        kind,
        first=first,
        duration=duration,
        index=index,
    )
    row.source = src
    row.media_length = length
    try:
        if row.kind == "FLAT":
            rebuild(scene, row)
        engine.refresh(scene)
    except Exception:
        engine.delete(scene, row)
        raise
    return row


def enter(ctx, row):
    if not row.source:
        return
    s = ctx.scene
    source = row.source
    if row.native_parts:
        from . import native_groups

        native_groups.visibility(row, True)
        source.camera = s.camera
        native_groups.populate(source)
    local = s.frame_current_final if row.native_parts else sample(s, row, s.frame_current_final)
    source.bae.nav_parent = s.name
    source.bae.nav_time = s.frame_current
    source.bae.nav_layer = row.name
    canvas.key_selection.clear()
    ctx.window.scene = source
    t = max(source.frame_start, min(source.frame_end, local))
    source.frame_set(math.floor(t), subframe=t % 1)
    workspace.refresh_camera(ctx)


def back(ctx):
    src = ctx.scene
    p = src.bae
    parent = bpy.data.scenes.get(p.nav_parent)
    if not parent or not parent.bae.layers.get(p.nav_layer):
        parent = next((s for s in bpy.data.scenes if any(r.source == src for r in s.bae.layers)), None)
    if not parent:
        raise ValueError("当前预合成没有上级合成")
    update_parents(src)
    canvas.key_selection.clear()
    ctx.window.scene = parent
    parent.frame_set(p.nav_time)
    workspace.refresh_camera(ctx)


def update_parents(src):
    """Rebuild all uses once, from the inside out. A timeline can be opened
    directly via Project, skipping several steps of breadcrumb navigation."""
    from . import project

    changed = {src}
    visited = {src}

    def visit(parent):
        if parent in visited:
            return
        visited.add(parent)
        for row in parent.bae.layers:
            if row.source:
                visit(row.source)
        affected = False
        for row in parent.bae.layers:
            if not row.source or row.source not in changed:
                continue
            source = row.source
            row.media_length = (source.frame_end + 1 - source.frame_start) * rate(parent) / rate(source)
            rebuild(parent, row)
            affected = True
        if affected:
            engine.refresh(parent)
            changed.add(parent)

    for scene in list(project.scenes()):
        visit(scene)
