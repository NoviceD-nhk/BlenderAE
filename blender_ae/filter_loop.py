# SPDX-License-Identifier: GPL-3.0-or-later
"""One native shader evaluation of an upstream graph per loop iteration.

Sharing a node group alone does not do this. EEVEE inlines *each* use of the
group, including all its nested taps, before compiling the material.
"""

from . import materials
from .deform import Graph
from .shaderfx import Shader
from .kernel import Kernel

KERNEL = "BA.FilterKernel"


def kernel(tree):
    """The public effect tree owns a private, independently editable shader."""
    n = tree.nodes.get(KERNEL)
    if n and getattr(n, "node_tree", None) and n.node_tree.get("bae_iteration"):
        return n


def organize(fx, inner=None):
    """Expose the image, editable settings and result, not every multiply."""
    tree = fx.node_tree
    if (
        not tree.get("bae_uv") or not tree.is_editable or tree.animation_data
        or tree.get("bae_compose") or tree.get("bae_inputs") or tree.get("bae_temporal")
        or tree.nodes.get(KERNEL) or not tree.get("bae_original")
    ):
        return
    count = max((n.get("bae_samples", 0) for n in (inner or tree).nodes), default=0)
    if not count or materials.edited(fx):
        return
    # Keep the enclosing ID, its interface identifiers, and every animation
    # path on the layer. Its kernel follows normal effect copy/release rules.
    inner = inner or tree.copy()
    inner.use_fake_user = False
    inner["bae_iteration"] = True
    inner.name = fx.label + " · 采样与合成"
    tree.nodes.clear()
    left = materials.node(tree, "NodeGroupInput", -440, 140)
    core = materials.node(tree, "ShaderNodeGroup", -100, 140, "FilterKernel")
    right = materials.node(tree, "NodeGroupOutput", 280, 140)
    core.node_tree = inner
    left.label, core.label, right.label = "输入与参数", f"{fx.label} · {count} 点采样", "效果输出"
    left.width, core.width, right.width = 195, 220, 165
    core.show_options = False
    for n in (left, core, right):
        n.select = False
    for inp in core.inputs:
        tree.links.new(left.outputs[inp.name], inp)
    for dest, src in zip(right.inputs, core.outputs):
        tree.links.new(src, dest)
    materials.seal(tree)
    return core


def upgrade(obj):
    """Move untouched pre-loop filters to the same kernels as new layers.

    Preserve original pixel grids, user edits and mixed reference graphs.
    Unrecognised layouts still qualify for the wiring-only pass below.
    """
    from . import distortions, filters, layerfx, sampling

    if not obj.is_editable or not obj.active_material or not obj.active_material.is_editable:
        return
    stack = materials.effects(obj)
    if len(stack) < 2 or not any(n.node_tree.get("bae_filter") and not kernel(n.node_tree) for n in stack):
        return
    # (nodes, samplers) in the pre-loop factory graphs, before any user edits.
    factory = {"BLUR": (256, 16), "GLOW": (182, 16), "VR_BLUR": (542, 12), "SHADOW": (131, 25)}
    old = []
    for fx in stack:
        kind, t = fx.get("kind"), fx.node_tree
        if (
            kind not in factory or not t.is_editable or t.animation_data or not t.get("bae_uv")
            or t.get("bae_compose") or t.get("bae_inputs") or not t.get("bae_original")
            or t.use_fake_user or "bae_size" not in obj or kernel(t)
        ):
            continue
        taps = list(sampling.samplers(t))
        if (
            (len(t.nodes), len(taps)) != factory[kind] or len(set(taps)) != 1
            or materials.edited(fx) or any(n.label or n.mute for n in t.nodes)
            or any(n.node_tree.get("bae_fractal") for n in stack)
        ):
            continue
        # Older presets embedded the texel size at creation time. A changed
        # composition or replaced image must not silently resize that kernel.
        pixel = layerfx.pixel_size(obj)
        scale = 0.5 if kind == "VR_BLUR" else 1.0
        dx, dy = (scale / max(1, round(v / pixel)) for v in obj["bae_size"][:2])
        op = "MULTIPLY" if kind == "VR_BLUR" else "MULTIPLY_ADD"
        if not any(
            n.bl_idname == "ShaderNodeVectorMath" and n.operation == op
            and not n.inputs[1].is_linked
            and abs(n.inputs[1].default_value[0] - dx) <= 1e-7 * dx
            and abs(n.inputs[1].default_value[1] - dy) <= 1e-7 * dy
            for n in t.nodes
        ):
            continue
        inner = filters.build(obj, kind)
        if any(
            s.item_type == "SOCKET" and s.in_out == "INPUT" and not fx.inputs.get(s.name)
            for s in inner.interface.items_tree
        ):
            materials.release_graph(inner)
            continue
        core = organize(fx, inner)
        if not core:
            materials.release_graph(inner)
            continue
        uv = distortions.expose(core)
        entry = next(n for n in t.nodes if n.bl_idname == "NodeGroupInput")
        t.links.new(entry.outputs["效果坐标"], uv)
        for s in list(t.interface.items_tree):
            if s.item_type == "SOCKET" and s.in_out == "OUTPUT" and s.name.startswith(sampling.PASS):
                t.interface.remove(s)
        materials.seal(t)
        old.extend(taps)
    if old:
        sampling.route(materials.tree_for(obj), stack)
        sampling.cleanup(old)
    else:
        compact(stack)


class Loop:
    def __init__(self, g, count, label="逐点采样"):
        self.g = g
        self.count = count
        self.start = g.t.nodes.new("GeometryNodeRepeatInput")
        self.end = g.t.nodes.new("GeometryNodeRepeatOutput")
        self.start.pair_with_output(self.end)
        self.start.label = self.end.label = label
        self.start.inputs[0].default_value = count
        self.index = self.start.outputs[0]
        self.centers = {}
        # The compositor translates this back to individual lookups on a
        # single rendered input. It has no shader repeat zones.
        self.end["bae_samples"] = count

    def vector(self, points):
        n = self.g.t.nodes.new("GeometryNodeIndexSwitch")
        n.data_type = "VECTOR"
        n.label = "采样位置"
        while len(n.index_switch_items) < self.count:
            n.index_switch_items.new()
        self.g.wire(self.index, n.inputs[0])
        for source, socket in zip(points, n.inputs[1:]):
            self.g.wire(source, socket)
        return n.outputs[0]

    def at(self, index, value, other, kind):
        # The input pixel is not necessarily the same as a sample at zero
        # offset (e.g. repeated edge pixels and a transformed layer).
        n = self.g.t.nodes.new("GeometryNodeSwitch")
        n.input_type = kind
        n.label = "中心像素"
        n["bae_center"] = index
        if index not in self.centers:
            self.centers[index] = self.g.op("COMPARE", self.index, index, 0.1)
        self.g.wire(self.centers[index], n.inputs[0])
        self.g.wire(other, n.inputs[1])
        self.g.wire(value, n.inputs[2])
        return n.outputs[0]

    def total(self, value, name, initial=None):
        g = self.g
        i = len(self.end.repeat_items)
        vector = value.type == "VECTOR"
        self.end.repeat_items.new("VECTOR" if vector else "FLOAT", name)
        if initial is not None:
            g.wire(initial, self.start.inputs[i + 1])
        prev = self.start.outputs[i + 1]
        g.wire(g.vec("ADD", prev, value) if vector else g.add(prev, value), self.end.inputs[i])
        return self.end.outputs[i]

    def repeats(self, radius):
        """Only fetch identical neighbours once. Still add them in order."""
        g = self.g
        rest = self.count - 1
        axes = radius if isinstance(radius, tuple) else (radius,)
        k = Kernel(g, "半径检查", {f"半径 {i + 1}": axis for i, axis in enumerate(axes)})
        r = k.abs(k["半径 1"])
        if len(axes) == 2:
            r = k.add(r, k.abs(k["半径 2"]))
        extra = k.mul(rest, k.op("GREATER_THAN", r, 0))
        k.returns(采样次数=k.add(1, extra), 复用次数=k.minus(rest, extra))
        count, repeats = k.call("采样与复用次数")
        g.wire(count, self.start.inputs[0])
        return repeats

    def average(self, color, alpha, *, weight=None, first=None, center=None, radius=None):
        """Keep the same premultiplied reduction and insertion order as Filter.average."""
        g = self.g
        if center is not None:
            color = self.at(center, g.color, color, "RGBA")
            alpha = self.at(center, g.opacity, alpha, "FLOAT")
        initial = initial_alpha = initial_weight = None
        if first is not None:
            c, a, initial_weight = first
            if initial_weight is None:
                initial_weight = 1
            initial_alpha = g.mul(a, initial_weight)
            initial = g.scale(c, initial_alpha)
        if weight is not None:
            alpha = g.mul(alpha, weight)
            divisor = self.total(weight, "权重", initial_weight)
        else:
            divisor = self.count + (initial_weight or 0)
        accum = self.total(g.scale(color, alpha), "预乘颜色", initial)
        total = self.total(alpha, "透明度", initial_alpha)
        inputs = {"预乘颜色": accum, "透明度之和": total, "总权重": divisor}
        if radius is not None:
            inputs["复用次数"] = self.repeats(radius)
            if center is not None:
                inputs.update(原色=g.color, 原透明度=g.opacity)
        k = Kernel(g, "恢复直通颜色", inputs)
        accum, total = k["预乘颜色"], k["透明度之和"]
        if radius is not None:
            # Only used with equal weights and no initial sample.
            tail = Loop(k, 0, "复用同一采样")
            k.wire(k["复用次数"], tail.start.inputs[0])
            rgb, a = accum, total
            if center is not None:
                rgb = tail.at(center - 1, k.scale(k["原色"], k["原透明度"]), rgb, "VECTOR")
                a = tail.at(center - 1, k["原透明度"], a, "FLOAT")
            accum = tail.total(rgb, "预乘颜色", accum)
            total = tail.total(a, "透明度", total)
        k.returns(
            颜色=k.scale(accum, k.div(1, k.maximum(0.000001, total))),
            透明度=k.div(total, k["总权重"]),
        )
        return k.call("还原颜色与透明度")


def compact(stack):
    """Upgrade old stacks and cover filters with non-additive kernels.

    Keep the original UV expressions, consumers, controls and sampler. Only
    coalesce independent reads from exactly the same input. In particular,
    never merge reads at different movie times or from reference layers.
    """
    filters = [n for n in stack if n.node_tree.get("bae_filter")]
    for fx in filters:
        tree = fx.node_tree
        if (
            tree.nodes.get(KERNEL) or not tree.is_editable or tree.animation_data or not tree.get("bae_original")
            or tree.get("bae_temporal") or tree.get("bae_inputs")
        ):
            continue
        if any("bae_samples" in n for n in tree.nodes):
            organize(fx)
            continue
        if len(filters) < 2:
            continue
        taps = [n for n in tree.nodes if n.get("bae_tap")]
        if len(taps) < 2 or materials.edited(fx):
            continue
        if any(n.bl_idname == "GeometryNodeRepeatOutput" for n in tree.nodes):
            continue
        fold(tree, taps)
        organize(fx)


def fold(tree, taps):
    first = taps[0]
    source = first.node_tree
    if not source or not source.get("bae_sampler") or source.get("bae_external"):
        return
    if any(n.mute or "bae_remote" in n or n.node_tree != source for n in taps):
        return
    inputs, outputs, parents = {}, {}, {}
    for link in tree.links:
        if not link.is_valid or link.is_muted:
            return
        inputs[link.to_socket] = link.from_socket
        outputs.setdefault(link.from_socket, []).append(link.to_socket)
        parents.setdefault(link.to_node, set()).add(link.from_node)
    params = [inputs.get(s) for s in first.inputs[1:]]
    if None in params or any([inputs.get(s) for s in n.inputs[1:]] != params for n in taps):
        return
    coords = [inputs.get(n.inputs[0]) for n in taps]
    if None in coords:
        return
    # An adaptive displacement can use a previous pixel to position a later
    # lookup. Folding it into the same zone would introduce a cycle.
    group = set(taps)
    pending = {s.node for s in coords}
    seen = set()
    while pending:
        n = pending.pop()
        if n in group:
            return
        seen.add(n)
        pending.update(parents.get(n, set()) - seen)
    ports = [i for i in (0, 1) if any(n.outputs[i] in outputs for n in taps)]
    if not ports:
        return
    g = Shader.__new__(Shader)
    Graph.__init__(g, tree)
    loop = Loop(g, len(taps))
    uv = loop.vector(coords)
    # A shift register restores all values at their original destinations.
    # This also preserves summation order and arbitrary per-tap operations.
    for i in range(len(taps)):
        for p in ports:
            name = ("颜色" if p == 0 else "透明度") + str(i + 1)
            loop.end.repeat_items.new("RGBA" if p == 0 else "FLOAT", name)
    g.wire(uv, first.inputs[0])
    for i, n in enumerate(taps):
        for j, p in enumerate(ports):
            pos = i * len(ports) + j
            value = first.outputs[p] if i == len(taps) - 1 else loop.start.outputs[pos + len(ports) + 1]
            g.wire(value, loop.end.inputs[pos])
            for socket in outputs.get(n.outputs[p], ()):
                g.wire(loop.end.outputs[pos], socket)
    for n in taps[1:]:
        tree.nodes.remove(n)
    g.align_nodes()
    materials.seal(tree)
