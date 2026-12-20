# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample the same source at multiple times without seeking the UI or rendering frames.

The material owns the time parameters. Referencing an input socket from a
driver inside its own shader introduces a cycle in Blender's dependency graph.
Drivers read simple material properties instead. A movie tap uses an ImageUser
offset, and a precomposition tap gets a separate NLA time curve.
"""

import math

import bpy

from . import animation, engine, materials, references, sampling
from .timing import rate


def mat_for(fx):
    return next((m for m in bpy.data.materials if m.node_tree == fx.id_data), None)


def key(fx, name):
    return "bae_time_" + fx["bae_fx"] + "_" + name


def bind_value(driver, mat, prop, name):
    var = driver.variables.new()
    var.name = name
    var.type = "SINGLE_PROP"
    var.targets[0].id_type = "MATERIAL"
    var.targets[0].id = mat
    var.targets[0].data_path = '["' + prop + '"]'


def mark(g, label, token):
    g.t["bae_schedule_" + label] = token
    g.t["bae_temporal"] = True
    return g.start.outputs[label]


def control(fx, ch):
    name = fx.node_tree.get("bae_schedule_" + ch.label)
    if name:
        mat = mat_for(fx)
        if mat and key(fx, name) in mat:
            ch.holder = mat
            ch.attr = key(fx, name)
            ch.custom = True


def shown(fx, label):
    if fx["kind"] == "ROLLING_REPAIR" and (mode := fx.inputs.get("方法")):
        if label == "详细分析":
            return mode.default_value == 1
        if label in {"像素运动细节", "其他平滑度"}:
            return mode.default_value == 2
    if fx["kind"] in {"PIXEL_MOTION", "TIMEWARP"}:
        if label in {"快门角度", "快门采样"} and (mode := fx.inputs.get("快门控制")):
            return mode.default_value == 1
    return True


def tasks(fx):
    for s in fx.inputs:
        tag = fx.node_tree.get("bae_schedule_" + s.name)
        if tag:
            yield s, tag, key(fx, tag)


def init(mat, fx):
    for socket, tag, name in tasks(fx):
        if name not in mat:
            mat[name] = socket.default_value
        drv = socket.driver_add("default_value").driver
        engine.clear_variables(drv)
        bind_value(drv, mat, name, "control")
        drv.expression = "control"


def clean(mat, fx):
    for _, _, name in tasks(fx):
        if name not in mat:
            continue
        ch = animation.Channel(mat, name, "", custom=True)
        ch.disable()
        for fc in ch.drivers():
            mat.animation_data.drivers.remove(fc)
        del mat[name]


def split(taps, tree):
    # Nodes at different UVs but at the same moment can share a single sampler.
    groups = {}
    for tap in taps:
        moment = tap.get("bae_moment")
        if moment not in groups:
            groups[moment] = tree.copy() if groups else tree
        tap.node_tree = groups[moment]
        if moment is not None:
            tap.node_tree["bae_moment"] = moment
        elif "bae_moment" in tap.node_tree:
            del tap.node_tree["bae_moment"]
    for moment, group in groups.items():
        if moment is None:
            continue
        group.name = "取样帧 · " + str(moment)
        for node in group.nodes:
            src = getattr(node, "node_tree", None)
            if src and src.get("bae_flat") and src.animation_data and src.animation_data.nla_tracks:
                from . import flat

                node.node_tree = flat.copy_clock(src)
                node.node_tree["bae_sample_clock"] = True


def warp_time(t, p):
    if p["method"] != 1:
        return p["source"]
    # Speed retimes frame centres. At 50% the two interior samples are
    # quarter and three-quarter frames. Whole Frames holds the prior image.
    offset = 0.5 if p.get("interpolation", 1) != 1 else 0
    return (t + offset) * p["speed"] * 0.01 - offset


def evaluate(kind, i, t, fps, p):
    if kind == "ECHO":
        return t + i * p["delay"] * fps
    if kind == "TIME_DIFF":
        return t + p["delay"] * fps
    if kind == "POSTERIZE_TIME":
        return math.floor(t * p["rate"] / fps + 1e-6) * fps / p["rate"]
    if kind == "TIMEWARP":
        target = warp_time(t, p)
        return math.floor(target + 1.0e-5) + i
    if kind == "DISPLACE_TIME":
        return t + i / 4 * p["length"] * fps
    if kind == "FORCE_BLUR":
        return t + (i / max(1, p["count"] - 1) - 0.5) * p["shutter"] / 360
    if kind == "STABILIZE_COLOR":
        return p["pivot"]
    if kind in {"DEBLUR_CAMERA", "REMOVE_WIRE"}:
        return t + i * p["distance"]
    if kind in {"AUTO_COLOR", "AUTO_CONTRAST", "AUTO_LEVELS"}:
        return t + i * p["smooth"] * fps
    return t + i


def formula(kind, i, f, center=False):
    if kind == "ECHO":
        return f"clock+{i}*delay*{f}"
    if kind == "TIME_DIFF":
        return f"clock+delay*{f}"
    if kind == "POSTERIZE_TIME":
        return f"floor(clock*rate/{f}+.000001)*{f}/rate"
    if kind == "TIMEWARP":
        speed = (
            "(clock+.5*(interpolation>1))*speed*.01-.5*(interpolation>1)" if center else "clock*speed*.01"
        )
        return f"floor(({speed} if method==1 else source)+.00001)+{i}"
    if kind == "DISPLACE_TIME":
        return f"clock+{i / 4:.3g}*length*{f}"
    if kind == "FORCE_BLUR":
        return f"clock+({i % 8}/max(1,count-1)-.5)*shutter/360+{i // 8}"
    if kind == "STABILIZE_COLOR":
        return "pivot"
    if kind in {"DEBLUR_CAMERA", "REMOVE_WIRE"}:
        return f"clock+({i})*distance"
    if kind in {"AUTO_COLOR", "AUTO_CONTRAST", "AUTO_LEVELS"}:
        return f"clock+({i})*smooth*{f}"
    return f"clock+({i})"


def bind_movie(mat, fx, tex, index):
    user = tex.image_user
    if not tex.image or tex.image.source not in {"MOVIE", "SEQUENCE"}:
        return
    owner = tex.id_data
    driver = user.driver_add("frame_offset").driver
    # sampling.update_movie has just copied the actual media driver's variables
    # and expression. The parent image node carries its continuous local time.
    clock = tex.get("bae_media_clock")
    fps = float(tex.get("bae_media_fps", fx.node_tree.get("bae_fps", 30)))
    if not clock:
        return
    source = fx["kind"]
    expression = formula(source, index, f"{fps:.9g}", bool(fx.node_tree.get("bae_schedule_方法"))).replace(
        "clock", "(" + clock + ")"
    )
    for _, tag, prop in tasks(fx):
        if tag in expression:
            bind_value(driver, mat, prop, tag)
    length = max(1, user.frame_duration)
    # Offset is applied after Blender has wrapped the scene frame.
    driver.expression = f"max(0,min({length - 1},floor({expression}+.00001)))-(floor(frame)%{length})"
    owner.update_tag()


def strip_curve(tree):
    ad = tree.animation_data if tree else None
    if ad and ad.nla_tracks:
        return ad.nla_tracks[0].strips[0].fcurves.find("strip_time")
    return None


def write_times(mat, fx, samplers, base, scene):
    # Only timings are copied, never a per-frame image cache or geometry bake.
    inputs = {}
    for _, name, prop in tasks(fx):
        ch = animation.Channel(mat, prop, prop, custom=True)
        curves = ch.fcurves()
        inputs[name] = curves[0].evaluate if curves else lambda f, x=mat[prop]: x
    start = scene.frame_start
    end = scene.frame_end + 1
    fps = fx.node_tree.get("bae_fps", rate(scene))
    frames = range(start, end + 1)
    values = [(base.evaluate(f), {k: v(f) for k, v in inputs.items()}) for f in frames]
    for i, fc in samplers:
        times = []
        for f, (t, p) in zip(frames, values):
            times.extend((f, evaluate(fx["kind"], i, t, fps, p)))
        points = fc.keyframe_points
        if len(points) != len(frames):
            points.clear()
            points.add(len(frames))
        points.foreach_set("co", times)
        for k in points:
            k.interpolation = "CONSTANT" if fx["kind"] in {"POSTERIZE_TIME", "TIMEWARP"} else "LINEAR"
        fc.update()
        fc.id_data.update_tag()


def sync_clock(obj, fx, scene):
    if "合成快门" in fx.inputs:
        scene = scene or references.scene_of(obj)
        if scene:
            for label, path in (
                ("合成快门", "render.motion_blur_shutter"),
                ("合成快门采样", "eevee.motion_blur_steps"),
            ):
                driver = fx.inputs[label].driver_add("default_value").driver
                engine.clear_variables(driver)
                var = driver.variables.new()
                var.type = "SINGLE_PROP"
                var.name = "shutter"
                var.targets[0].id_type = "SCENE"
                var.targets[0].id = scene
                var.targets[0].data_path = path
                driver.expression = "shutter"
    socket = fx.inputs.get("源时间（帧）")
    if not socket:
        return
    parent = fx.id_data.nodes.get("BA.Image")
    if parent and parent.get("bae_media_clock"):
        data = parent.id_data.animation_data
        fc = data.drivers.find(parent.image_user.path_from_id("frame_offset")) if data else None
        if fc:
            d = socket.driver_add("default_value").driver
            sampling.copy_driver(fc, d)
            d.expression = parent["bae_media_clock"]
            return
    scene = scene or references.scene_of(obj)
    row = scene.bae.layers.get(obj.get("bae_id", "")) if scene else None
    if row:
        from . import compositions

        d = socket.driver_add("default_value").driver
        if row.source:
            d.expression = compositions.driver_clock(d, [(scene, row)])
        else:
            engine.clear_variables(d)
            d.expression = f"(frame-({row.origin:.9g}))*{100 / row.stretch:.9g}"


def sync(obj, fx, scene=None, *, flat_only=False):
    mat = obj.active_material
    if not mat or not mat.node_tree:
        return
    flat = mat.node_tree.nodes.get("BA.Flat")
    if flat_only and not flat:
        return
    sync_clock(obj, fx, scene)
    if not flat_only:
        init(mat, fx)
    clocks = []
    for group in set(sampling.samplers(fx.node_tree)):
        i = group.get("bae_moment")
        if i is None and not (group.get("bae_external") and fx["kind"] == "TIME_DIFF"):
            continue
        if i is None:
            i = 1
        tex = group.nodes.get("BA.Image")
        if tex and not flat_only:
            if not group.get("bae_external"):
                parent = mat.node_tree.nodes.get("BA.Image")
                if parent:
                    sampling.update_movie(parent, tex)
            if group.get("bae_external"):
                d = (
                    tex.image_user.driver_add("frame_offset").driver
                    if tex.image and tex.image.source in {"MOVIE", "SEQUENCE"}
                    else None
                )
                if d:
                    for var in list(d.variables):
                        if var.name == "delay":
                            d.variables.remove(var)
            bind_movie(mat, fx, tex, i)
        if flat:
            for n in group.nodes:
                tree = getattr(n, "node_tree", None)
                if tree and tree.get("bae_sample_clock"):
                    from .flat import owned

                    for owner in owned(tree):
                        fc = strip_curve(owner)
                        if fc:
                            clocks.append((i, fc))
    if clocks and (base := strip_curve(flat.node_tree)):
        scene = scene or references.scene_of(obj)
        if scene:
            write_times(mat, fx, clocks, base, scene)


def refresh(obj, scene=None, *, flat_only=False):
    for n in materials.effects(obj):
        if n.node_tree.get("bae_temporal"):
            sync(obj, n, scene, flat_only=flat_only)
