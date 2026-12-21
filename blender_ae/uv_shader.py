# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate a precomposition's material against its real camera render.

Blender cannot read another scene's current render in an image *shader*.
Follow the same surface and opacity links into the compositor, substituting
Map UV for texture reads and retaining every instance's parameter paths.
This also handles repeated, displaced reads from blur / shadow / glow nodes.
Only dependency paths from the two outputs are needed.
"""

from dataclasses import dataclass

import bpy

from . import animation, deform, layer_stack, materials, node_controls

NODES = {
    "ShaderNodeSeparateColor": "CompositorNodeSeparateColor",
    "ShaderNodeCombineColor": "CompositorNodeCombineColor",
    "ShaderNodeRGB": "CompositorNodeRGB",
    "ShaderNodeRGBToBW": "CompositorNodeRGBToBW",
    "ShaderNodeInvert": "CompositorNodeInvert",
    "ShaderNodeHueSaturation": "CompositorNodeHueSat",
    "ShaderNodeBrightContrast": "CompositorNodeBrightContrast",
}
ORDER = {"ShaderNodeInvert": (1, 0), "ShaderNodeHueSaturation": (1, 2, 3, 4, 0)}
SETTINGS = (
    "data_type",
    "mode",
    "operation",
    "blend_type",
    "use_clamp",
    "clamp_factor",
    "clamp_result",
    "factor_mode",
    "rotation_type",
    "invert",
    "interpolation_type",
    "clamp",
    "noise_dimensions",
    "noise_type",
    "normalize",
    "feature",
    "voronoi_dimensions",
    "distance",
    "wave_type",
    "bands_direction",
    "rings_direction",
    "wave_profile",
    "gradient_type",
    "gabor_type",
    "gabor_dimensions",
    "offset",
    "offset_frequency",
    "squash",
    "squash_frequency",
    "turbulence_depth",
    "clamp_type",
    "use_alpha",
    "use_min",
    "use_max",
    "use_clamp_result",
    "use_clamp_factor",
    "use_normalize",
)


def signature(part):
    if not part.stage:
        return None
    tree = materials.tree_for(part.objects[0])
    if not tree:
        return part.stage.session_uid
    # Driver values are live. Only changes of wiring or node configuration
    # require another traversal.
    children = tuple(
        (n.node_tree.session_uid, node_controls.fingerprint(n.node_tree))
        for n in tree.nodes
        if getattr(n, "node_tree", None)
    )
    return (part.stage.session_uid, node_controls.fingerprint(tree), children)


def settings(src, dst):
    for k in SETTINGS:
        if hasattr(src, k) and hasattr(dst, k) and not dst.is_property_readonly(k):
            setattr(dst, k, getattr(src, k))
    if hasattr(src, "color_ramp"):
        a, b = src.color_ramp, dst.color_ramp
        b.color_mode = a.color_mode
        b.interpolation = a.interpolation
        b.hue_interpolation = a.hue_interpolation
        # Initialise endpoints so the intermediate stops remain in order.
        b.elements[0].position = 0.0
        b.elements[-1].position = 1.0
        while len(b.elements) > 1:
            b.elements.remove(b.elements[-1])
        b.elements[0].position = a.elements[0].position
        b.elements[0].color = a.elements[0].color
        for e in a.elements[1:]:
            b.elements.new(e.position).color = e.color
    if src.bl_idname in {"ShaderNodeFloatCurve", "ShaderNodeRGBCurve", "ShaderNodeVectorCurve"}:
        a, b = src.mapping, dst.mapping
        b.initialize()
        b.use_clip = False
        b.extend = a.extend
        for c, d in zip(a.curves, b.curves):
            for j, p in enumerate(c.points):
                q = (
                    d.points[0]
                    if j == 0
                    else d.points[-1]
                    if j == len(c.points) - 1
                    else d.points.new(*p.location)
                )
                q.location = p.location
                q.handle_type = p.handle_type
        for k in (
            "clip_min_x",
            "clip_min_y",
            "clip_max_x",
            "clip_max_y",
            "use_clip",
            "black_level",
            "white_level",
        ):
            if hasattr(a, k):
                setattr(b, k, getattr(a, k))
        b.update()


def bind(socket, id_block, path, index=-1):
    d = socket.driver_add("default_value", index).driver
    var = d.variables.new()
    var.name = "param"
    var.type = "SINGLE_PROP"
    target = var.targets[0]
    target.id_type = id_block.id_type
    target.id = id_block
    target.data_path = path
    d.expression = "param"


@dataclass
class Scope:
    tree: object
    parent: object = None
    node: object = None
    iteration: int | None = None
    outer: object = None
    body: object = None

    def __post_init__(self):
        self.sockets = {}
        self.nodes = {}


class Surface:
    def __init__(self, t, g, part, uv, image):
        self.t = t
        self.g = g
        self.part = part
        self.obj = part.objects[0]
        self.material = self.obj.active_material
        self.root = self.material.node_tree
        self.uv = uv
        self.image = image
        self.links = {}
        self.samplers = {}
        self.passes = {}
        self.full = None
        self.controls = {}
        self.memo = {}
        self.index = 0

    def new(self, key):
        self.index += 1
        return materials.node(
            self.t, key, -1600 + (self.index // 10) * 200, -1700 - (self.index % 10) * 180
        )

    def wire(self, output, dst):
        self.t.links.new(output, dst)

    def parameter(self, key, owner, path):
        if (owner, path) in self.memo:
            return self.memo[owner, path]
        if key == "VECTOR":
            n = self.new("ShaderNodeCombineXYZ")
            for j in range(3):
                bind(n.inputs[j], owner, path + f"[{j}]")
        elif key == "RGBA":
            n = self.new("CompositorNodeRGB")
            for j in range(4):
                bind(n.outputs[0], owner, path + f"[{j}]", j)
        else:
            n = self.new("ShaderNodeValue")
            bind(n.outputs[0], owner, path)
        self.memo[owner, path] = n.outputs[0]
        return n.outputs[0]

    def literal(self, sock):
        tree = sock.id_data
        owner = tree
        path = sock.path_from_id("default_value")
        if tree == self.root:
            owner = self.material
            path = "node_tree." + path
        return self.parameter(sock.type, owner, path)

    def dynamic(self, sock):
        t = sock.id_data
        if t == self.root:
            return True
        if t not in self.controls:
            active = set()
            if t.get("bae_original"):
                active.update(ch.holder for _, ch in node_controls.extra(t, ""))
            if t.animation_data:
                paths = {fc.data_path for fc in t.animation_data.drivers}
                bag = animation.bag(t)
                if bag:
                    paths.update(fc.data_path for fc in bag.fcurves)
                for path in paths:
                    if path.endswith(".default_value"):
                        try:
                            active.add(t.path_resolve(path[:-14]))
                        except ValueError:
                            pass
            self.controls[t] = active
        return sock in self.controls[t]

    def input(self, scope, sock):
        if scope.tree not in self.links:
            self.links[scope.tree] = {
                link.to_socket: link.from_socket
                for link in scope.tree.links
                if link.is_valid and not link.is_muted
            }
        src = self.links[scope.tree].get(sock)
        if src:
            return self.output(scope, src)
        if self.dynamic(sock):
            return self.literal(sock)
        if sock not in self.memo:
            if sock.type == "VECTOR":
                n = self.new("ShaderNodeCombineXYZ")
                for dst, v in zip(n.inputs, sock.default_value):
                    dst.default_value = v
            else:
                n = self.new("CompositorNodeRGB" if sock.type == "RGBA" else "ShaderNodeValue")
                n.outputs[0].default_value = sock.default_value
            self.memo[sock] = n.outputs[0]
        return self.memo[sock]

    def output(self, scope, sock):
        if scope.outer and sock.node not in scope.body:
            return self.output(scope.outer, sock)
        if sock in scope.sockets:
            return scope.sockets[sock]
        val = self.read(scope, sock)
        scope.sockets[sock] = val
        return val

    def read(self, scope, sock):
        node = sock.node
        kind = node.bl_idname
        index = list(node.outputs).index(sock)
        if node.mute:
            link = next((l for l in node.internal_links if l.to_socket == sock), None)
            if link:
                return self.input(scope, link.from_socket)
        if kind == "NodeReroute":
            return self.input(scope, node.inputs[0])
        if kind == "NodeCombineBundle":
            return {s.name: self.input(scope, s) for s in node.inputs if s.is_linked}
        if kind == "NodeSeparateBundle":
            return self.input(scope, node.inputs[0])[sock.name]
        if kind == "GeometryNodeRepeatOutput" and "bae_samples" in node:
            if node not in scope.nodes:
                scope.nodes[node] = self.repeat(scope, node)
            return scope.nodes[node][index]
        if scope.iteration is not None:
            if kind == "GeometryNodeIndexSwitch":
                return self.input(scope, node.inputs[scope.iteration + 1])
            if kind == "GeometryNodeSwitch" and "bae_center" in node:
                return self.input(scope, node.inputs[2 if scope.iteration == node["bae_center"] else 1])
        if kind == "NodeGroupInput":
            if index == 0 and scope.tree.get("bae_sampler"):
                return self.domain()
            return self.input(scope.parent, scope.node.inputs[index])
        if kind == "ShaderNodeGroup" and node.node_tree.get("bae_sampler"):
            return self.sample(scope, node, index)
        if kind == "ShaderNodeGroup":
            if node not in scope.nodes:
                scope.nodes[node] = Scope(node.node_tree, scope, node)
            nested = scope.nodes[node]
            out = next(
                n for n in nested.tree.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output
            )
            return self.input(nested, out.inputs[index])
        if kind in {"ShaderNodeTexCoord", "ShaderNodeUVMap"} and sock.name in {"UV", "Generated"}:
            return self.uv
        if kind == "ShaderNodeObjectInfo" and sock.name in {"Alpha", "Color"}:
            return self.parameter(sock.type, self.obj, "color[3]" if sock.name == "Alpha" else "color")
        if kind == "ShaderNodeTexImage":
            return self.texture(scope, node, index)
        if kind == "ShaderNodeMapping":
            return self.mapping(scope, node)
        if kind in ("ShaderNodeValue", "ShaderNodeRGB") and self.dynamic(sock):
            return self.literal(sock)
        if node not in scope.nodes:
            try:
                clone = self.new(NODES.get(kind, kind))
            except RuntimeError as exc:
                raise ValueError("预合成图层暂不支持 " + (node.label or node.bl_label)) from exc
            settings(node, clone)
            scope.nodes[node] = clone
            slots = ORDER.get(kind, range(len(node.inputs)))
            if kind in ("ShaderNodeValue", "ShaderNodeRGB"):
                clone.outputs[0].default_value = sock.default_value
            for inp, j in zip(node.inputs, slots):
                if not inp.enabled:
                    continue
                dst = clone.inputs[j]
                if inp.is_linked or self.dynamic(inp):
                    self.wire(self.input(scope, inp), dst)
                elif hasattr(inp, "default_value"):
                    dst.default_value = inp.default_value
        return scope.nodes[node].outputs[index]

    def repeat(self, scope, end):
        """Expand a stock shader kernel over one shared precomp image.

        Always use the full sequence, including identical UVs. The zero-radius
        shader-only tail therefore has zero iterations here. Share everything
        outside the zone, in particular other kernels and their controls.
        """
        start = next(
            n for n in scope.tree.nodes
            if n.bl_idname == "GeometryNodeRepeatInput" and n.paired_output == end
        )
        size = len(end.repeat_items)
        state = [self.input(scope, s) for s in start.inputs[1 : size + 1]]
        forward = {}
        for link in scope.tree.links:
            if link.to_node != end:
                forward.setdefault(link.from_node, []).append(link.to_node)
        body = {start}
        pending = [start]
        while pending:
            for node in forward.get(pending.pop(), ()):
                if node not in body:
                    body.add(node)
                    pending.append(node)
        count = end["bae_samples"]
        if not count:
            return state
        centers = {n["bae_center"] for n in body if "bae_center" in n}
        if size <= 3 and end not in self.passes:
            self.passes[end] = SamplePass(self, scope, start, end, body)
        for i in range(count):
            if i not in centers and end in self.passes:
                state = self.passes[end].apply(scope, state, i)
            else:
                inner = Scope(scope.tree, scope.parent, scope.node, i, scope, body)
                inner.sockets.update(zip(start.outputs[1 : size + 1], state))
                state = [self.input(inner, s) for s in end.inputs[:size]]
        return state

    def mapping(self, scope, node):
        g = self.g
        v, location, rotation, scale = [self.input(scope, i) for i in node.inputs]
        mode = node.vector_type
        if mode == "TEXTURE":
            v = g.vec("SUBTRACT", v, location)
        else:
            v = g.vec("DIVIDE" if mode == "NORMAL" else "MULTIPLY", v, scale)
        n = self.new("ShaderNodeVectorRotate")
        n.rotation_type = "EULER_XYZ"
        n.invert = mode == "TEXTURE"
        self.wire(v, n.inputs["Vector"])
        self.wire(rotation, n.inputs["Rotation"])
        v = n.outputs[0]
        if mode == "POINT":
            v = g.vec("ADD", v, location)
        if mode == "TEXTURE":
            v = g.vec("DIVIDE", v, scale)
        if mode == "NORMAL":
            v = g.vec("NORMALIZE", v)
        return v

    def domain(self):
        if self.full is None:
            size = self.new("CompositorNodeImageCoordinates")
            self.wire(self.image, size.inputs[0])
            self.full = size.outputs["Normalized"]
        return self.full

    def source(self, scope, node):
        # Many taps may request different offsets into the *same* masked
        # image. Rasterise that dependency once at native resolution.
        key = node.node_tree
        if key not in self.samplers:
            nested = Scope(key, scope, node)
            out = next(n for n in key.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output)
            color = self.input(nested, out.inputs[0])
            alpha = self.input(nested, out.inputs[1])
            self.samplers[key] = self.pack(color, alpha)
        return self.samplers[key]

    def sample(self, scope, node, index):
        if node not in scope.nodes:
            src = self.source(scope, node)
            vector = self.input(scope, node.inputs[0])
            scope.nodes[node] = self.lookup(src, vector)
        return scope.nodes[node][index]

    def lookup(self, src, vector, extension="CLIP"):
        if vector == self.full:
            result = src
        else:
            coord = self.g.vec("MULTIPLY_ADD", vector, (1.0, 1.0, 0.0), (0.0, 0.0, 1.0))
            lookup = self.new("CompositorNodeMapUV")
            if extension != "CLIP":
                for name in ("Extension X", "Extension Y"):
                    lookup.inputs[name].default_value = extension.title()
            self.wire(src, lookup.inputs[0])
            self.wire(coord, lookup.inputs[1])
            result = lookup.outputs[0]
        alpha = layer_stack.rgba(self.t, result)[3]
        scale = self.g.op("DIVIDE", 1.0, self.g.op("MAXIMUM", alpha, 1.0e-7))
        return self.g.vec("SCALE", result, scale), alpha

    def texture(self, scope, node, index):
        if node not in scope.nodes:
            if not node.image or node.image.get("bae_shot"):
                src = self.image
            else:
                source = self.new("CompositorNodeImage")
                source.image = node.image
                from . import sampling

                sampling.update_movie(node, source)
                src = source.outputs[0]
            vector = self.input(scope, node.inputs[0]) if node.inputs[0].is_linked else self.uv
            scope.nodes[node] = self.lookup(src, vector, node.extension)
        return scope.nodes[node][index]

    def evaluate(self, coverage):
        scope = Scope(self.root)
        color = self.input(scope, self.root.nodes["BA.Surface"].inputs[0])
        opacity = self.input(scope, self.root.nodes["BA.Opacity"].inputs[0])
        amount = self.g.op("MULTIPLY", coverage, opacity, clamp=True)
        return self.pack(color, amount)

    def pack(self, color, amount):
        rgb = self.g.vec("SCALE", color, amount)
        sep = self.new("ShaderNodeSeparateXYZ")
        self.wire(rgb, sep.inputs[0])
        final = self.new("CompositorNodeCombineColor")
        for channel, dst in zip((*sep.outputs, amount), final.inputs):
            self.wire(channel, dst)
        return final.outputs[0]


def clear_passes(tree):
    """Release only the generated kernels when their owning graph is rebuilt."""
    groups = set()
    for node in list(tree.nodes):
        child = getattr(node, "node_tree", None)
        if child and child.get("bae_sample_pass"):
            groups.add(child)
            tree.nodes.remove(node)
    for group in groups:
        if not group.users:
            bpy.data.node_groups.remove(group)


class SamplePass(Surface):
    """Translate one iteration once, preserving the native Map UV lookup.

    Only the coordinate and running sums change between calls. The source
    image and controls enter through sockets so one group is sufficient for
    every use of the same kernel, even in later effect inputs.
    """

    def __init__(self, parent, scope, start, end, body):
        group = bpy.data.node_groups.new("采样 · " + scope.tree.name, "CompositorNodeTree")
        group["bae_sample_pass"] = True
        super().__init__(group, deform.Graph(group), parent.part, None, None)
        self.parent = parent
        self.entry = self.new("NodeGroupInput")
        self.ports = {}
        self.size = len(end.repeat_items)
        inner = Scope(scope.tree, scope.parent, scope.node, -1, scope, body)
        try:
            for i, s in enumerate(start.outputs[1 : self.size + 1]):
                inner.sockets[s] = self.port("sum", i, s.bl_idname, s.name)
            output = self.new("NodeGroupOutput")
            for s in end.inputs[: self.size]:
                deform.new_socket(group, s.name, s.bl_idname, True)
                self.wire(self.input(inner, s), output.inputs[s.name])
        except Exception:
            bpy.data.node_groups.remove(group)
            raise

    def port(self, kind, key, socket, label):
        if (kind, key) not in self.ports:
            self.ports[kind, key] = len(self.ports)
            deform.new_socket(self.t, label, socket)
        return self.entry.outputs[self.ports[kind, key]]

    def output(self, scope, sock):
        if scope.outer and sock.node not in scope.body:
            return self.port("input", sock, sock.bl_idname, sock.name)
        return super().output(scope, sock)

    def read(self, scope, sock):
        if scope.iteration is not None and sock.node.bl_idname == "GeometryNodeIndexSwitch":
            return self.port("coord", sock.node, sock.bl_idname, "采样位置")
        return super().read(scope, sock)

    def source(self, scope, node):
        return self.port("image", node, "NodeSocketColor", "采样画面")

    def apply(self, scope, state, index):
        g = self.parent
        n = g.new("CompositorNodeGroup")
        n.node_tree = self.t
        n.label = f"采样 {index + 1}"
        for (kind, key), i in self.ports.items():
            if kind == "sum":
                value = state[key]
            elif kind == "coord":
                value = g.input(scope, key.inputs[index + 1])
            elif kind == "image":
                value = g.source(scope, key)
            else:
                value = g.output(scope, key)
            g.wire(value, n.inputs[i])
        return n.outputs[: self.size]
