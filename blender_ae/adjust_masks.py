# SPDX-License-Identifier: GPL-3.0-or-later
"""Transfer local pen paths to effects on a transformed adjustment layer.

The layer already renders an isolated coverage pass. Its alpha gates the
adjustment, leaving RGB available for distances to individual paths or baked effect coverage.
When many different paths are involved, pass UVs instead and evaluate the
referenced sockets in the compositor with the same graph as a precomp.
"""

from . import deform, fx_mix, materials, paths

PORT = "图层蒙版数据"
TAG = "bae_adjust_paths"
SCALE = 16.0


def relink(t, obj):
    """A copied or retimed mask must follow this instance's own material."""
    if not t.get(TAG) or not t.animation_data:
        return
    for fc in t.animation_data.drivers:
        for var in fc.driver.variables:
            for target in var.targets:
                if target.id_type == "MATERIAL" and target.data_path.startswith(
                    'node_tree.nodes["BA.Mask"]'
                ):
                    target.id = obj.active_material


def clean(t):
    if not t or not t.get(TAG):
        return
    for n in list(t.nodes):
        if n.get(TAG):
            t.nodes.remove(n)
    del t[TAG]


def measure(g, socket, width):
    distance = g.vec("DOT_PRODUCT", socket, (1, 0, 0))
    return g.op("DIVIDE", distance, width)


def encode(obj, mask, targets, width):
    t = materials.surface_tree(obj)
    before = set(t.nodes)
    g = deform.Graph(t)
    if len(targets) > 3:
        src = materials.node(t, "ShaderNodeTexCoord", -660, -110).outputs["UV"]
    else:
        packed = materials.node(t, "ShaderNodeCombineXYZ", -250, -720)
        for socket, key in zip(packed.inputs, targets):
            if key.startswith(fx_mix.PREFIX):
                t.links.new(mask.outputs[key], socket)
                continue
            value = measure(g, mask.outputs[key], width)
            # Keep emission positive. Use the most precision around zero,
            # where a subpixel change should affect the matte.
            x = g.op("MAXIMUM", -14, g.op("MINIMUM", 14, g.op("MULTIPLY", SCALE, value)))
            t.links.new(g.op("POWER", 2, x), socket)
        src = packed.outputs[0]
    t.links.new(src, t.nodes["BA.Surface"].inputs[0])
    for node in set(t.nodes) - before:
        node[TAG] = True
        node.hide = True
    t[TAG] = True


def decode(obj, t, mask, targets, width):
    from . import uv_shader

    if not t.nodes["BA.Input"].outputs.get(PORT):
        slot = deform.new_socket(t, PORT, "NodeSocketColor")
        slot.hide_value = True
        slot.default_value = (0, 0, 0, 0)
    source = t.nodes["BA.Input"].outputs[PORT]
    g = deform.Graph(t)
    color = materials.node(t, "CompositorNodeSeparateColor", -520, -300)
    t.links.new(source, color.inputs[0])
    decoded = [g.op("DIVIDE", v, color.outputs[3]) for v in color.outputs[:3]]
    if len(targets) > 3:
        from types import SimpleNamespace

        coords = materials.node(t, "ShaderNodeCombineXYZ", -350, -490)
        for inp, v in zip(coords.inputs, decoded[:2]):
            t.links.new(v, inp)
        view = uv_shader.Surface(t, g, SimpleNamespace(objects=[obj]), coords.outputs[0], None)
        scope = uv_shader.Scope(view.root)
    for index, (key, ports) in enumerate(targets.items()):
        raw = view.output(scope, mask.outputs[key]) if len(targets) > 3 else decoded[index]
        if key.startswith(fx_mix.PREFIX):
            for dst in ports:
                t.links.new(g.op("MINIMUM", 1, g.op("MAXIMUM", 0, raw)), dst)
            continue
        if len(targets) > 3:
            distance = measure(g, raw, width)
        else:
            positive = g.op("MAXIMUM", 2**-14, raw)
            distance = g.op("DIVIDE", g.op("LOGARITHM", positive, 2), SCALE)
        signal = materials.node(t, "ShaderNodeCombineXYZ", -150, -220 - index * 180)
        signal.label = key
        t.links.new(distance, signal.inputs[0])
        signal.inputs[2].default_value = 1
        for dst in ports:
            t.links.new(signal.outputs[0], dst)


def route(obj, t, stack):
    mask = deform.mask_node(obj)
    old = t.get(TAG)
    targets = {}
    ports = []
    aliases = {}
    for fx in stack:
        if fx_mix.active(fx):
            port = fx.inputs[fx_mix.COVERAGE]
            port.default_value = 1.0
            key = fx_mix.output(fx)
            if mask and mask.outputs.get(key):
                # Reuse a single channel for repeated references to identical masks.
                master = aliases.setdefault(fx_mix.refs(fx), key)
                targets.setdefault(master, []).append(port)
        for label in fx.node_tree.get("bae_paths", "").split("|"):
            if not label:
                continue
            field = "bae_target_" + label
            port = fx.inputs.get(paths.MEASURE + " · " + label)
            if not port:
                continue
            ports.append(port)
            key = fx.get(field, fx.node_tree.get(field, ""))
            if mask and key and mask.outputs.get(key):
                targets.setdefault(key, []).append(port)
    if not targets and not old:
        return
    mt = materials.surface_tree(obj)
    clean(t)
    clean(mt)
    for port in ports:
        port.default_value = (-10000, 0, 0)
    if not targets:
        if mt and (base := mt.nodes.get("BA.Info")) and (surface := mt.nodes.get("BA.Surface")):
            mt.links.new(base.outputs["Color"], surface.inputs[0])
        return
    before = set(t.nodes)
    width = deform.bounds(obj)[0]
    encode(obj, mask, targets, width)
    decode(obj, t, mask, targets, width)
    for node in set(t.nodes) - before:
        node[TAG] = True
        node.hide = True
    t[TAG] = True
