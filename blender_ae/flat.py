# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile supported artwork precomps into a real-time material, evaluated by EEVEE.

For parallel unlit cards the camera projection is an inverse mapping of texture
coordinates. This gives a single deformable surface without rendering an image
sequence or installing a frame handler. Unsupported geometry stays fully 3D.
"""

import bpy

from . import animation, deform, materials, mixmath
from .deform import Graph, new_socket


def eligible(rows):
    rows = list(rows)
    ids = {r.name for r in rows}
    if not any(r.kind != "SOUND" for r in rows):
        return False
    for r in rows:
        if r.kind == "SOUND":
            continue
        o = r.obj
        if (
            not o
            or r.is_2d
            or r.kind not in {"PSD", "IMAGE", "SOLID", "SHAPE", "MOVIE"}
            or o.type != "MESH"
            or len(o.data.vertices) != 4
            or o.parent
            or o.constraints
            or not materials.tree_for(o)
            or any(
                not m.type == "NODES"
                or not m.node_group
                or not (m.node_group.get("bae_anchor") or m.node_group.get("bae_padding"))
                for m in o.modifiers
            )
            or abs(o.rotation_euler.x) + abs(o.rotation_euler.y) + abs(o.location.z) > 0.00001
        ):
            return False
        for f in animation.curves(o):
            if (
                (f.data_path == "rotation_euler" and f.array_index < 2)
                or (f.data_path == "location" and f.array_index == 2)
            ) and any(abs(k.co.y) > 0.00001 for k in f.keyframe_points):
                return False
        if (
            (r.matte_id and r.matte_id not in ids)
            or not r.managed
            or any(
                materials.edited(n) or n.node_tree.get("bae_curves") and animation.bag(n.node_tree)
                for n in materials.effects(o)
            )
        ):
            return False
    return True


def copy_curve(src, dst, idx=None):
    """Copy a source curve onto a shader socket, keeping its handles and interpolation."""
    owner = dst.id_data
    path = dst.path_from_id("default_value")
    if not src.keyframe_points:
        return
    owner.keyframe_insert(
        data_path=path, frame=src.keyframe_points[0].co.x, index=-1 if idx is None else idx
    )
    fc = animation.bag(owner).fcurves.find(path, index=0 if idx is None else idx)
    fc.extrapolation = src.extrapolation
    pts = fc.keyframe_points
    pts.clear()
    pts.add(len(src.keyframe_points))
    for a, b in zip(src.keyframe_points, pts):
        b.co = a.co
        b.interpolation = a.interpolation
        b.handle_left_type = a.handle_left_type
        b.handle_right_type = a.handle_right_type
        b.handle_left = a.handle_left
        b.handle_right = a.handle_right
    fc.update()


def transfer(channel, sock, vector=True):
    for fc in channel.fcurves():
        copy_curve(fc, sock, fc.array_index if vector else None)


def movie_frames(t, tex, row, effect=None, moment=None):
    """Drive image_user as an ordinary socket animation in *source* time.

    With a cycle of one Blender wraps every scene frame back to frame zero
    before applying frame_offset. Offsets then index the full movie directly.
    The enclosing NLA strip supplies independent time, stretch and remapping.
    """
    import math

    from . import temporal
    from .timing import nearest, rate

    scene = row.id_data
    fps = rate(scene)
    source_fps = row.media_fps
    length = max(1, nearest(row.media_length * source_fps / fps))
    user = tex.image_user
    user.driver_remove("frame_offset")
    user.use_auto_refresh = True
    user.use_cyclic = True
    user.frame_start = 0
    user.frame_duration = 1
    user.frame_offset = 0
    user.keyframe_insert("frame_offset", frame=0)
    fc = animation.bag(t).fcurves.find(user.path_from_id("frame_offset"))
    fc.keyframe_points.clear()
    source = animation.channels(row).get("M") if row.remap else None
    remap = source.fcurves() if source else []
    scheduled = {}
    if effect and moment is not None:
        mat = row.obj.active_material
        for _, name, prop in temporal.tasks(effect):
            curves = animation.Channel(mat, prop, prop, custom=True).fcurves()
            scheduled[name] = curves[0].evaluate if curves else lambda f, x=mat[prop]: x

    def index(frame):
        val = (frame - row.origin) * source_fps * 100 / (fps * row.stretch)
        if row.remap:
            val = (remap[0].evaluate(frame) if remap else row.obj.get("bae_seconds", 0)) * source_fps
        if effect and moment is not None:
            params = {name: fn(frame) for name, fn in scheduled.items()}
            val = temporal.evaluate(effect["kind"], moment, val, source_fps, params)
        return max(0, min(length - 1, math.floor(val + 0.00001)))

    times = []
    previous = None
    for frame in range(row.first, row.end + 1):
        position = index(frame)
        if position != previous or frame == row.end:
            times.extend((frame, position))
        previous = position
    if not times:
        times = [0, 0]
    fc.keyframe_points.add(len(times) // 2)
    fc.keyframe_points.foreach_set("co", times)
    for pt in fc.keyframe_points:
        pt.interpolation = "CONSTANT"
    fc.update()


def fork_movies(tree, row, effect, cache):
    """Localise just the nested samplers that contain this occurrence's clip."""
    if tree in cache:
        return cache[tree]
    if tree.get("bae_external"):
        return tree
    if tree.get("bae_frame_mix"):
        from . import frame_mix

        cache[tree] = frame_mix.copy(tree, internal=True)
        return cache[tree]
    cache[tree] = tree
    children = {}
    for n in tree.nodes:
        group = getattr(n, "node_tree", None)
        if not group:
            continue
        fork = fork_movies(group, row, effect, cache)
        if group != fork:
            children[n.name] = fork
    tex = tree.nodes.get("BA.Image")
    movie = tex and tex.image and tex.image.source in {"MOVIE", "SEQUENCE"}
    if not children and not movie:
        return tree
    local = tree.copy()
    cache[tree] = local
    local["bae_internal"] = True
    for name, group in children.items():
        local.nodes[name].node_tree = group
    if movie:
        local.animation_data_clear()
        movie_frames(local, local.nodes[tex.name], row, effect, local.get("bae_moment"))
    return local


def owned(t):
    seen = set()

    def visit(tree):
        if tree in seen:
            return
        seen.add(tree)
        yield tree
        for n in tree.nodes:
            group = getattr(n, "node_tree", None)
            if group and group.get("bae_internal"):
                yield from visit(group)

    return visit(t)


def copy_clock(t):
    cache = {}

    def branch(tree):
        if tree in cache:
            return cache[tree]
        if tree.get("bae_frame_mix"):
            from . import frame_mix

            local = frame_mix.copy(tree, internal=True)
        else:
            local = tree.copy()
        cache[tree] = local
        for n in local.nodes:
            child = getattr(n, "node_tree", None)
            if child and child.get("bae_internal"):
                n.node_tree = branch(child)
        return local

    return branch(t)


def release(tree):
    if tree.users:
        return
    pending = set(owned(tree))
    while pending:
        free = {item for item in pending if not item.users}
        if not free:
            break
        pending -= free
        for item in free:
            if item.get("bae_frame_mix"):
                from . import frame_mix

                frame_mix.release(item)
            else:
                bpy.data.node_groups.remove(item)


def map_group(t, source, uv, color, x, y, alpha=None, *, linked=None, row=None):
    """Adapt a layer-local preset to the UVs of this card."""
    n = materials.node(t, "ShaderNodeGroup", x, y)
    nt = source.node_tree
    if row and row.kind == "MOVIE" and source.get("bae_fx"):
        nt = fork_movies(nt, row, source, {})
    coord_nodes = [k for k in nt.nodes if k.bl_idname == "ShaderNodeTexCoord" and k.outputs["UV"].is_linked]
    if coord_nodes:
        nt = nt.copy()
        nt["bae_internal"] = True
        new_socket(nt, "原始坐标", "NodeSocketVector")
        inp = next(n for n in nt.nodes if n.bl_idname == "NodeGroupInput")
        for coord in list(nt.nodes):
            if coord.bl_idname != "ShaderNodeTexCoord":
                continue
            for link in list(coord.outputs["UV"].links):
                nt.links.new(inp.outputs["原始坐标"], link.to_socket)
    n.node_tree = nt
    if linked is not None:
        linked[source] = n
    for i, s in enumerate(source.inputs):
        if s.is_linked and linked is not None:
            remote = s.links[0].from_socket
            upstream = linked.get(remote.node)
            if upstream:
                t.links.new(upstream.outputs[remote.name], n.inputs[i])
        if source.node_tree.get("bae_schedule_" + s.name):
            from . import temporal

            mat = row.obj.active_material
            prop = temporal.key(source, source.node_tree["bae_schedule_" + s.name])
            n.inputs[i].default_value = mat[prop]
            transfer(animation.Channel(mat, prop, prop, custom=True), n.inputs[i], False)
            continue
        if hasattr(s, "default_value") and not s.is_linked:
            n.inputs[i].default_value = s.default_value
            if s.type in {"VALUE", "VECTOR", "RGBA", "BOOLEAN", "INT"}:
                transfer(
                    animation.Channel(
                        s,
                        "default_value",
                        "",
                        indices=tuple(range(len(s.default_value)))
                        if s.type in {"VECTOR", "RGBA"}
                        else (0,),
                    ),
                    n.inputs[i],
                    s.type in {"VECTOR", "RGBA"},
                )
    if coord_nodes:
        t.links.new(uv, n.inputs["原始坐标"])
    if nt.get("bae_signal") and nt.nodes.get("BA.SampleFrame"):
        # Carry the analysis clock along the same time map as the card.
        if nt == source.node_tree:
            nt = nt.copy()
            nt["bae_internal"] = True
            n.node_tree = nt
        new_socket(nt, "音频位置")
        entry = next(k for k in nt.nodes if k.bl_idname == "NodeGroupInput")
        for ln in list(nt.nodes["BA.SampleFrame"].outputs[0].links):
            nt.links.new(entry.outputs["音频位置"], ln.to_socket)
        src = source.node_tree.nodes["BA.SampleFrame"].outputs[0]
        transfer(animation.Channel(src, "default_value", ""), n.inputs["音频位置"], False)
    if nt.get("bae_uv") and n.inputs.get("效果坐标"):
        t.links.new(uv, n.inputs["效果坐标"])
    if color is not None:
        t.links.new(color, n.inputs[0])
    if alpha is not None:
        if source.node_tree.get("bae_alpha"):
            t.links.new(alpha, n.inputs[1])
            alpha = n.outputs[1]
        return n.outputs[0], alpha
    return n.outputs[0]


def card(t, g, r, canvas, i):
    obj = r.obj
    ch = animation.channels(r)
    y = -i * 420
    link = t.links.new
    m = materials.node(t, "ShaderNodeMapping", -660, y)
    m.vector_type = "TEXTURE"
    link(canvas, m.inputs[0])
    for key, value, sock in [("P", obj.location, 1), ("R", obj.rotation_euler, 2), ("S", obj.scale, 3)]:
        m.inputs[sock].default_value = value
        if key in ch:
            transfer(ch[key], m.inputs[sock])
    pos = m.outputs[0]
    if "A" in ch:
        pos = g.vec("ADD", pos, tuple(ch["A"].values()))
        transfer(ch["A"], pos.node.inputs[1])
    w, h = deform.bounds(obj)
    uv = g.vec("MULTIPLY_ADD", pos, (1 / w, 1 / h, 0.0), (0.5, 0.5, 0.0))
    original = materials.tree_for(obj)
    stack = materials.effects(obj)
    coords = {}
    source_uv = uv
    from . import fx_mix

    linked = {}
    mask = deform.mask_node(obj)
    alternate = original.nodes.get(fx_mix.LAYER_MASK)
    if mask and alternate:
        map_group(t, mask, uv, None, -790, y - 210, linked=linked, row=r)
    for j, n in enumerate(reversed(stack)):
        if n.mute:
            continue
        if n.node_tree.get("bae_mapping"):
            source_uv = map_group(t, n, source_uv, source_uv, -560 + j * 220, y + 220, linked=linked)
        else:
            coords[n["bae_fx"]] = source_uv
    image = original.nodes.get("BA.Image")
    scalar = materials.node(t, "ShaderNodeValue", -130, y - 270)
    amount = scalar.outputs[0]
    amount.default_value = obj.color[3]
    transfer(ch["T"], amount, False)
    if mix := original.nodes.get("BA.FrameMix"):
        from . import frame_mix

        t["bae_has_mix"] = True
        texture = materials.node(t, "ShaderNodeGroup", -80, y)
        texture.node_tree = frame_mix.copy(mix.node_tree, internal=True)
        link(source_uv, texture.inputs["Vector"])
        color = texture.outputs["Color"]
        alpha = texture.outputs["Alpha"]
    elif image:
        texture = materials.node(t, "ShaderNodeTexImage", -80, y)
        texture.image = image.image
        texture.extension = "CLIP"
        texture.interpolation = image.interpolation
        link(source_uv, texture.inputs["Vector"])
        if r.kind == "MOVIE":
            movie_frames(t, texture, r)
        color = texture.outputs["Color"]
        alpha = texture.outputs["Alpha"]
    else:
        solid = materials.node(t, "ShaderNodeRGB", -120, y)
        solid.outputs[0].default_value = (*obj.color[:3], 1)
        color = solid.outputs[0]
        for fc in animation.Channel(obj, "color", "", (0, 1, 2)).fcurves():
            copy_curve(fc, color, fc.array_index)
        alpha = 1
    from . import bounds

    # Source bounds and masks precede the effect stack. Opacity and time
    # visibility belong after it, including for alpha-generating effects.
    alpha = g.op("MULTIPLY", alpha, bounds.clipping(t, uv))
    if mask:
        coverage = map_group(t, mask, source_uv, None, 210, y - 210, linked=linked, row=r)
        if alternate:
            linked[alternate] = linked[mask]
        alpha = g.op("MULTIPLY", alpha, coverage)
    for j, n in enumerate(stack):
        if not n.mute and not n.node_tree.get("bae_mapping"):
            color, alpha = map_group(
                t, n, coords[n["bae_fx"]], color, 420 + j * 230, y, alpha, linked=linked, row=r
            )
    # Match the finite extent of the mesh, including animated effect padding.
    padding = 0
    for prop, factor, *toggle in bounds.requirements(obj, stack):
        if prop.node not in linked:
            continue

        def animated(sock):
            node = materials.node(t, "ShaderNodeValue", 410, y - 480)
            value = node.outputs[0]
            value.default_value = sock.default_value
            transfer(animation.Channel(sock, "default_value", ""), value, False)
            return value

        if prop.node.get("kind") in {"UPSCALE", "MARK_SCALE"}:
            scale = g.op("MAXIMUM", 1, g.op("MULTIPLY", animated(prop), 0.01))
            padding = g.op("SUBTRACT", g.op("MULTIPLY", g.op("ADD", padding, factor), scale), factor)
            continue
        radius = g.op("MULTIPLY", g.op("ABSOLUTE", animated(prop)), factor)
        if toggle:
            radius = g.op("MULTIPLY", radius, animated(toggle[0]))
        padding = g.op("ADD", padding, radius)
    if isinstance(padding, int):
        alpha = g.op("MULTIPLY", alpha, bounds.clipping(t, uv))
    else:
        xy = materials.node(t, "ShaderNodeSeparateXYZ", 520, y - 600)
        link(pos, xy.inputs[0])
        for axis, size in zip(xy.outputs, (w, h)):
            cover = g.op("LESS_THAN", g.op("ABSOLUTE", axis), g.op("ADD", size * 0.5, padding))
            alpha = g.op("MULTIPLY", alpha, cover)
    v = None
    if r.first > r.id_data.frame_start or r.end < r.id_data.frame_end + 1:
        v = materials.node(t, "ShaderNodeValue", -100, y - 365).outputs[0]
        for frame, value in [(r.first - 1, 0), (r.first, 1), (r.end - 1, 1), (r.end, 0)]:
            v.default_value = value
            v.keyframe_insert("default_value", frame=frame)
        for k in animation.bag(t).fcurves.find(v.path_from_id("default_value")).keyframe_points:
            k.interpolation = "CONSTANT"
        amount = g.op("MULTIPLY", amount, v)
    return color, g.op("MULTIPLY", alpha, amount), v


class Artwork:
    """Evaluate a stack as one material. All positions use the internal clock."""

    def __init__(self, t, g, scene, position, tex):
        self.t, self.g, self.scene = t, g, scene
        self.position, self.tex = position, tex
        self.rows = list(reversed(list(scene.bae.layers)))
        self.cache = {}
        self.coordinates = None
        self.clear = (
            materials.node(t, "ShaderNodeRGB", -1100, 400).outputs[0],
            materials.node(t, "ShaderNodeValue", -1100, 200).outputs[0],
        )
        self.clear[0].default_value = (0, 0, 0, 0)
        self.clear[1].default_value = 0.0

    def dissolve(self):
        if self.coordinates:
            return self.coordinates
        t = self.t
        r = self.scene.render
        pixels = self.g.vec("MULTIPLY", self.tex, (r.resolution_x, r.resolution_y, 0))
        split = materials.node(t, "ShaderNodeSeparateXYZ", -900, 700)
        t.links.new(pixels, split.inputs[0])
        clock = materials.node(t, "ShaderNodeValue", -910, 930).outputs[0]
        for time in (self.scene.frame_start, self.scene.frame_end):
            clock.default_value = time
            clock.keyframe_insert("default_value", frame=time)
        fc = animation.bag(t).fcurves.find(clock.path_from_id("default_value"))
        for key in fc.keyframe_points:
            key.interpolation = "LINEAR"
        self.coordinates = (*split.outputs[:2], clock)
        return self.coordinates

    def sample(self, row):
        if row.name in self.cache:
            return self.cache[row.name]
        t, g = self.t, self.g
        color, alpha, gate = card(t, g, row, self.position, self.rows.index(row))
        source = self.scene.bae.layers.get(row.matte_id)
        if source:
            tint, opacity, _ = self.sample(source)
            if row.matte_mode.startswith("LUMA"):
                level = materials.node(t, "ShaderNodeRGBToBW", tint.node.location.x + 230, 600)
                t.links.new(tint, level.inputs[0])
                opacity = g.op("MULTIPLY", opacity, level.outputs[0])
            if row.matte_mode.endswith("INV"):
                opacity = g.op("SUBTRACT", 1, opacity)
            alpha = g.op("MULTIPLY", alpha, opacity)
        self.cache[row.name] = color, alpha, gate
        return color, alpha, gate

    def rgba(self, color, alpha):
        premul = self.g.vec("SCALE", color, alpha)
        n = materials.node(
            self.t, "ShaderNodeSeparateXYZ", premul.node.location.x + 210, premul.node.location.y
        )
        self.t.links.new(premul, n.inputs[0])
        return (*n.outputs[:3], alpha)

    def over(self, back, front, mode, gate=None, atop=False):
        if not back:
            if not atop and mode not in mixmath.CUT | mixmath.DISSOLVE:
                return front
            back = self.clear
        base, alpha = back
        color, a = front
        t, g = self.t, self.g
        if mode in mixmath.CUT:
            if mode.endswith("LUMA"):
                luma = g.vec("DOT_PRODUCT", color, (0.30, 0.59, 0.11))
                a = g.op("MULTIPLY", a, luma, clamp=True)
            if mode.startswith("SILHOUETTE"):
                a = g.op("SUBTRACT", 1, a)
            if gate:
                a = g.op("SUBTRACT", 1, g.op("MULTIPLY", gate, g.op("SUBTRACT", 1, a)))
            return base, g.op("MULTIPLY", alpha, a)
        if mode == "NORMAL":
            if not atop:
                alpha = g.op("ADD", a, g.op("MULTIPLY", alpha, g.op("SUBTRACT", 1, a)))
                a = g.op("DIVIDE", a, g.op("MAXIMUM", alpha, 1.0e-7))
            n = materials.node(t, "ShaderNodeMixRGB", a.node.location.x + 215, a.node.location.y)
            t.links.new(a, n.inputs[0])
            t.links.new(base, n.inputs[1])
            t.links.new(color, n.inputs[2])
            return n.outputs[0], alpha
        kwargs = {"position": self.dissolve()} if mode in mixmath.DISSOLVE else {}
        *channels, alpha = mixmath.emit(mode, g, self.rgba(*back), self.rgba(*front), atop=atop, **kwargs)
        result = materials.node(
            t, "ShaderNodeCombineXYZ", max(v.node.location.x for v in channels) + 205, 200
        )
        for i, v in enumerate(channels):
            t.links.new(v, result.inputs[i])
        gain = g.op("DIVIDE", 1.0, g.op("MAXIMUM", alpha, 1.0e-7))
        return g.vec("SCALE", result.outputs[0], gain), alpha

    def compile(self):
        from . import compositions

        result = None
        for row, *clips in mixmath.clusters(self.rows):
            if not compositions.permitted(self.scene, row):
                continue
            color, alpha, gate = self.sample(row)
            group = color, alpha
            for child in clips:
                if compositions.permitted(self.scene, child):
                    rgb, a, enabled = self.sample(child)
                    group = self.over(group, (rgb, a), child.blend, enabled, True)
            result = self.over(result, group, row.blend, gate, row.preserve_alpha)
        return result or self.clear


def compile_tree(scene, row):
    from . import compositions, engine

    source = row.source
    t = bpy.data.node_groups.new(source.name + " · 独立画面", "ShaderNodeTree")
    t["bae_flat"] = True
    new_socket(t, "颜色", "NodeSocketColor", True)
    new_socket(t, "透明度", output=True)
    g = Graph(t)
    tex = materials.node(t, "ShaderNodeTexCoord", -1210, 0)
    w = source.bae.width
    h = w * engine.aspect(source)
    pos = g.vec("MULTIPLY_ADD", tex.outputs["UV"], (w, h, 0.0), (-w / 2, -h / 2, 0.0))
    base, alpha = Artwork(t, g, source, pos, tex.outputs["UV"]).compile()
    output = materials.node(t, "NodeGroupOutput", max(base.node.location.x, alpha.node.location.x) + 245, 0)
    t.links.new(base, output.inputs[0])
    t.links.new(alpha, output.inputs[1])
    if t.get("bae_has_mix"):
        scene["bae_frame_mix"] = True
    for group in owned(t):
        compositions.native_time_curve(group, [(scene, row)])
    return t


def rebuild(scene, row):
    install(scene, row, compile_tree(scene, row))


def install(scene, row, source, *, proxy=None):
    from . import compositions

    obj = proxy or row.obj
    if row.source and (mask := row.source.get("bae_psd_group_mask")):
        from . import psd_layers

        psd_layers.use_mask(source, mask)
    old_tree = materials.tree_for(obj)
    if not old_tree or not row.source:
        raise ValueError("该预合成无法合成为独立画面")
    if not proxy:
        compositions.flat_audio(scene, row)
    n = old_tree.nodes.get("BA.Flat")
    if n:
        previous = n.node_tree
        n.node_tree = source
        materials.rewire(obj, materials.effects(obj))
        if previous:
            release(previous)
        return
    n = materials.node(old_tree, "ShaderNodeGroup", -690, 90, "Flat")
    n.node_tree = source
    n.label = "预合成画面"
    link = old_tree.links.new
    mult = materials.node(old_tree, "ShaderNodeMath", -440, -330, "Multiply")
    mult.operation = "MULTIPLY"
    link(n.outputs[1], mult.inputs[0])
    link(old_tree.nodes["BA.Info"].outputs["Alpha"], mult.inputs[1])
    mix = next(nn for nn in old_tree.nodes if nn.bl_idname == "ShaderNodeMixShader")
    link(mult.outputs[0], mix.inputs[0])
    old_tree["bae_alpha_chain"] = True
    materials.rewire(obj, materials.effects(obj))


def write_clock(tree, path):
    from . import compositions

    for owner in owned(tree):
        ad = owner.animation_data
        track = ad.nla_tracks.get("合成时间") if ad else None
        if track and track.strips:
            compositions.write_time(track.strips[0], path)


def retime(scene, row):
    tree = materials.tree_for(row.obj)
    n = tree.nodes.get("BA.Flat") if tree else None
    if not n:
        rebuild(scene, row)
        return
    write_clock(n.node_tree, [(scene, row)])
    from . import temporal

    temporal.refresh(row.obj, scene, flat_only=True)


def toggle(scene, row):
    from . import compositions, engine

    if not row.source or not row.obj:
        return
    if row.is_2d:
        raise ValueError("请先关闭 2D，再开启折叠变换")
    if row.stage:
        from . import projected

        projected.release(scene, row)
    if row.kind == "FLAT":
        row.kind = "COMP"
        row.expanded = ""
        compositions.rebuild(scene, row)
    else:
        if row.obj.type != "MESH":
            raise ValueError("该合成没有可用于独立画面的平面")
        compositions.remove_proxies(scene, row.name)
        row.kind = "FLAT"
        compositions.rebuild(scene, row)
    engine.refresh(scene)
