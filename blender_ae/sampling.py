# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample the layer at another UV, preserving its active upstream effects.

A material cannot read the completed frame. This builds a small shared shader
group for each filter's input. Every tap sees the same source, mask, movie time,
and animated controls. Controls are passed via sockets rather than copied or
updated from a frame handler.
"""

import bpy

from . import materials
from .deform import Graph, new_socket
from .shaderfx import Shader

PASS = "参数输出 · "
INPUT = "图层参数 · "
SETTINGS = "效果参数"


def new_input():
    t = bpy.data.node_groups.new("图层输入", "ShaderNodeTree")
    t["bae_sampler"] = True
    new_socket(t, "采样坐标", "NodeSocketVector")
    new_socket(t, "颜色", "NodeSocketColor", True)
    new_socket(t, "透明度", output=True)
    return t


def update_movie(src, dst):
    if not src.image or src.image.source not in {"MOVIE", "SEQUENCE"}:
        return
    a, b = src.image_user, getattr(dst, "image_user", dst)
    for tag in ("bae_media_clock", "bae_media_fps"):
        if tag in src:
            dst[tag] = src[tag]
    for key in ("use_auto_refresh", "use_cyclic", "frame_start", "frame_duration", "frame_offset"):
        setattr(b, key, getattr(a, key))
    data = src.id_data.animation_data
    curve = data.drivers.find(a.path_from_id("frame_offset")) if data else None
    if not curve:
        return
    copy_driver(curve, b.driver_add("frame_offset").driver)


def copy_driver(curve, dest):
    for v in list(dest.variables):
        dest.variables.remove(v)
    for v in curve.driver.variables:
        var = dest.variables.new()
        var.name = v.name
        var.type = v.type
        for left, right in zip(var.targets, v.targets):
            left.id_type = right.id_type
            left.id = right.id
            left.data_path = right.data_path
    dest.expression = curve.driver.expression


def samplers(tree, *, nested=True):
    from .filter_loop import kernel

    if nested and (core := kernel(tree)):
        yield from samplers(core.node_tree)
    for n in tree.nodes:
        if (
            (n.get("bae_tap") or n.get("bae_remote") is not None)
            and n.node_tree
            and n.node_tree.get("bae_sampler")
        ):
            yield n.node_tree


def refresh_image(node):
    """Retime every texture tap when a clip is stretched or a PSD is reloaded."""
    for group in node.id_data.nodes:
        if not group.get("bae_fx") or not group.node_tree:
            continue
        for tree in set(samplers(group.node_tree)):
            if tree.get("bae_external"):
                continue
            dest = tree.nodes.get("BA.Image")
            if dest:
                dest.image = node.image
                update_movie(node, dest)


def cleanup(trees):
    for t in set(trees):
        if t and not t.users and t.get("bae_sampler"):
            if t.bl_idname == "CompositorNodeTree":
                from . import uv_shader

                uv_shader.clear_passes(t)
            extra = [
                n.node_tree
                for n in t.nodes
                if getattr(n, "node_tree", None)
                and (n.node_tree.get("bae_view_copy") or n.node_tree.get("bae_sample_clock"))
            ]
            bpy.data.node_groups.remove(t)
            for nt in set(extra):
                if not nt.users:
                    from . import flat

                    flat.release(nt)


def connect_parameter(node, sock):
    """Expose an existing control's value without moving its f-curves."""
    tree = node.node_tree
    name = PASS + sock.identifier
    existing = node.outputs.get(name)
    if not existing:
        was_edited = materials.edited(node)
        left = next((k for k in tree.nodes if k.bl_idname == "NodeGroupInput"), None)
        right = next(
            (k for k in tree.nodes if k.bl_idname == "NodeGroupOutput" and k.is_active_output), None
        )
        if not left or not right:
            return None
        new_socket(tree, name, sock.bl_idname, True).hide_value = True
        ref = next(k for k in left.outputs if k.identifier == sock.identifier)
        tree.links.new(ref, right.inputs[name])
        existing = node.outputs.get(name)
        if not was_edited:
            materials.seal(tree)
    return existing


def pack_settings(node, controls):
    """Carry the live settings of a kernel (including its previous bundle)
    on one link to the next filter. No drivers or copies of animated values.
    """
    tree = node.node_tree
    pack = tree.nodes.get("BA.Settings")
    items = [(s.name, s.type) for s in controls]
    if pack and [(s.name, s.type) for s in pack.inputs[:-1]] == items:
        return node.outputs.get(SETTINGS)
    if materials.edited(node):
        return None
    entry = next(n for n in tree.nodes if n.bl_idname == "NodeGroupInput")
    end = next(n for n in tree.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output)
    if not pack:
        pack = materials.node(tree, "NodeCombineBundle", -100, -215, "Settings")
        pack.label, pack.width, pack.hide = "传给后续效果", 210, True
        pack.select = False
        new_socket(tree, SETTINGS, "NodeSocketBundle", True)
        tree.links.new(pack.outputs[0], end.inputs[SETTINGS])
    else:
        pack.bundle_items.clear()
    for name, kind in items:
        pack.bundle_items.new("FLOAT" if kind == "VALUE" else kind, name)
    for s, dst in zip(controls, pack.inputs):
        tree.links.new(entry.outputs[s.name], dst)
    materials.seal(tree)
    return node.outputs[SETTINGS]


class Source(Shader):
    def __init__(self, tree, mat):
        Graph.__init__(self, tree)
        self.start = materials.node(tree, "NodeGroupInput", -1000)
        self.end = materials.node(tree, "NodeGroupOutput", 650)
        self.coord = self.start.outputs[0]
        self.mat = mat
        self.nodes = {}
        self.params = {}
        self.pending = []
        self.bundles = {}
        self.carried = {}

    def instance(self, node, uv):
        already = self.nodes.get(node)
        if already:
            return already
        local = self.make("Group")
        local.node_tree = node.node_tree
        self.nodes[node] = local
        if node.node_tree.get("bae_mapping"):
            self.wire(uv, local.inputs[0])
        elif node.node_tree.get("bae_uv") and local.inputs.get("效果坐标"):
            self.wire(uv, local.inputs["效果坐标"])
        controls = {}
        previous = []
        for i, sock in enumerate(node.inputs):
            if sock.name.startswith(INPUT):
                if sock.links:
                    self.pending.append((sock.links[0].from_socket, local.inputs[i]))
                    if sock.type == "BUNDLE":
                        previous.append(sock)
                continue
            if (
                sock.is_linked
                or not hasattr(sock, "default_value")
                or (
                    sock.hide_value
                    and sock.name
                    not in {
                        "图层时间（秒）",
                        "距标记（秒）",
                        "重叠进度",
                        "入点后时间",
                        "出点前时间",
                        "图层合成帧率",
                        "效果不透明度",
                        "源时间（帧）",
                        "合成快门",
                        "合成快门采样",
                    }
                )
            ):
                continue
            controls[i] = sock
        from .filter_loop import kernel

        if controls and kernel(node.node_tree):
            items = list(controls.values()) + previous
            out = pack_settings(node, items)
            if out:
                unpack = self.t.nodes.new("NodeSeparateBundle")
                unpack.label = node.label + " · 参数"
                for s in items:
                    unpack.bundle_items.new("FLOAT" if s.type == "VALUE" else s.type, s.name)
                self.bundles[out] = unpack.inputs[0]
                for i, s in controls.items():
                    self.wire(unpack.outputs[s.name], local.inputs[i])
                for s in previous:
                    self.carried[s.links[0].from_socket] = unpack.outputs[s.name]
                return local
        for i, sock in controls.items():
            out = connect_parameter(node, sock)
            if out:
                name = INPUT + str(len(self.params) + 1) + " · " + sock.type
                new_socket(self.t, name, sock.bl_idname).hide_value = True
                self.params[out] = self.start.outputs[name]
                self.wire(self.start.outputs[name], local.inputs[i])
            else:
                local.inputs[i].default_value = sock.default_value
        return local

    def base(self):
        return self.make("ObjectInfo").outputs["Color"]

    def build(self, prefix, *, mask_enabled=True, clip=False, mix_frames=True):
        prefix = [n for n in prefix if not n.mute]
        uv = self.coord
        from . import fx_mix

        # The raw layer reference has no mask and no preceding effects. Even
        # an unused instance of its own mask would lead Blender's dependency
        # graph back to the material via its input drivers.
        mask = self.mat.nodes.get("BA.Mask") if mask_enabled or prefix else None
        local_mask = None
        if mask and any(node.node_tree.get("bae_mapping") and fx_mix.refs(node) for node in prefix):
            local_mask = self.instance(mask, uv)
        coords = {}
        for node in reversed(prefix):
            if node.node_tree.get("bae_mapping"):
                mapped = self.instance(node, uv)
                fx_mix.connect(self.t, mapped, local_mask, node)
                uv = mapped.outputs[0]
            else:
                coords[node] = uv
        color, alpha = self.base(), 1.0
        art = self.mat.nodes.get("BA.ArtColor")
        if art:
            attr = self.make("Attribute")
            attr.attribute_name = art.attribute_name
            color = self.mix(attr.outputs["Alpha"], color, attr.outputs["Color"])
        pic = self.mat.nodes.get("BA.Image")
        flat = self.mat.nodes.get("BA.Flat")
        steady = uv
        if pic and (offset := self.mat.nodes.get("BA.ReverseOffset")):
            move = self.make("Attribute")
            move.attribute_name = offset.attribute_name
            uv = self.vec("ADD", uv, move.outputs["Vector"])
        if flat:
            src = self.instance(flat, uv)
            color = src.outputs[0]
            alpha = src.outputs[1]
        elif mix_frames and (mix := self.mat.nodes.get("BA.FrameMix")):
            tap = self.make("Group")
            tap.node_tree = mix.node_tree
            self.wire(uv, tap.inputs[0])
            color, alpha = tap.outputs["Color"], tap.outputs["Alpha"]
        elif pic:
            tex = self.make("TexImage", uv)
            tex.name = "BA.Image"
            tex.image = pic.image
            tex.extension = pic.extension
            tex.interpolation = pic.interpolation
            update_movie(pic, tex)
            color = tex.outputs["Color"]
            alpha = tex.outputs["Alpha"]
        if (
            mix_frames
            and (edge := self.mat.nodes.get("BA.Edges"))
            and not (getattr(self, "mode", 0) == 1 and edge.node_tree.get("bae_objective"))
        ):
            fill = self.make("Group")
            fill.node_tree = edge.node_tree
            self.wire(uv, fill.inputs["Vector"])
            self.wire(color, fill.inputs["Color"])
            self.wire(alpha, fill.inputs["Alpha"])
            color, alpha = fill.outputs["Color"], fill.outputs["Alpha"]
        uv = steady
        if clip or self.mat.nodes.get("BA.Bounds"):
            from . import bounds

            alpha = self.mul(alpha, bounds.clipping(self.t, self.coord))
        applied_mask = None
        if mask:
            if local_mask:
                applied_mask = self.make("Group")
                applied_mask.node_tree = mask.node_tree
                for a, b in zip(local_mask.inputs, applied_mask.inputs):
                    if b.name == "效果坐标":
                        self.wire(uv, b)
                    elif a.is_linked:
                        self.wire(a.links[0].from_socket, b)
                    elif hasattr(a, "default_value"):
                        b.default_value = a.default_value
            else:
                applied_mask = self.instance(mask, uv)
            if mask_enabled:
                alpha = self.mul(alpha, applied_mask.outputs[0])
        for node in prefix:
            if node.node_tree.get("bae_mapping"):
                continue
            local = self.instance(node, coords[node])
            fx_mix.connect(self.t, local, applied_mask, node)
            if node.node_tree.get("bae_paths"):
                from . import paths

                paths.bind(self.t, local, applied_mask, node)
            self.wire(color, local.inputs[0])
            color = local.outputs[0]
            if node.node_tree.get("bae_alpha"):
                self.wire(alpha, local.inputs[1])
                alpha = local.outputs[1]
        for out, dest in self.bundles.items():
            if out not in self.carried:
                name = INPUT + "上游 " + str(len(self.params) + 1)
                new_socket(self.t, name, "NodeSocketBundle").hide_value = True
                self.params[out] = self.start.outputs[name]
            self.pending.append((out, dest))
        for out, dest in self.pending:
            if value := self.carried.get(out) or self.params.get(out):
                self.wire(value, dest)
        self.wire(color, self.end.inputs[0])
        self.wire(alpha, self.end.inputs[1])
        self.align_nodes()


def bind(mat, target, prefix):
    from .filter_loop import kernel

    outer = target.node_tree
    core = kernel(outer)
    tree = core.node_tree if core else outer
    taps = [n for n in tree.nodes if n.get("bae_tap")]
    if not taps:
        return
    old = list(samplers(tree))
    edited = materials.edited(target)
    src = Source(new_input(), mat)
    try:
        src.build(
            prefix,
            mask_enabled=target.get("kind") not in {"DISPLACE_TIME", "TIMEWARP"},
            mix_frames=not tree.get("bae_temporal"),
        )
        if tree.get("bae_wrap_uv") and (texture := src.t.nodes.get("BA.Image")):
            # A discontinuous longitude across a stereo seam otherwise selects
            # a mip level that includes pixels from both eyes.
            texture.interpolation = "Closest"
        start = next(n for n in tree.nodes if n.bl_idname == "NodeGroupInput")
        if tree.get("bae_temporal"):
            from . import temporal

            temporal.split(taps, src.t)
        else:
            for n in taps:
                # The first three socket identifiers are stable on every source.
                n.node_tree = src.t
        for out, param in src.params.items():
            name = param.name
            if not target.inputs.get(name):
                new_socket(outer, name, param.bl_idname).hide_value = True
            mat.links.new(out, target.inputs[name])
            if core:
                if not core.inputs.get(name):
                    new_socket(tree, name, param.bl_idname).hide_value = True
                entry = next(n for n in outer.nodes if n.bl_idname == "NodeGroupInput")
                outer.links.new(entry.outputs[name], core.inputs[name])
            for tap in taps:
                tree.links.new(start.outputs[name], tap.inputs[name])
        for nt in (tree, outer) if core else (tree,):
            for s in list(nt.interface.items_tree):
                if (
                    s.item_type == "SOCKET"
                    and s.in_out == "INPUT"
                    and s.name.startswith(INPUT)
                    and not src.start.outputs.get(s.name)
                ):
                    nt.interface.remove(s)
        if not edited:
            materials.seal(outer)
    except Exception:
        cleanup([src.t])
        raise
    cleanup(old)


def route(mat, stack):
    if not any(n.node_tree.get("bae_filter") for n in stack):
        return
    from . import filter_loop

    filter_loop.compact(stack)
    for i, n in enumerate(stack):
        if n.node_tree.get("bae_filter"):
            bind(mat, n, stack[:i])
