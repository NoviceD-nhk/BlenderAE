# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-glyph animation on one editable text layer, evaluated by Geometry Nodes."""

import math

import bpy

from . import layerfx, materials
from .layerfx import LayerGraph
from .text_recipes import TEXT_PRESETS
from .timing import nearest, rate

ALPHA = "bae_glyph_alpha"
WORD = "bae_glyph_word"
LINE = "bae_glyph_line"
LETTER = "bae_glyph_letter"
VISIBLE = "bae_glyph_visible"
ADVANCE = "bae_glyph_advance"
INDEX = "bae_glyph_index"
SOURCE = "bae_text_source"
FINISH = "bae_text_finish"
MOTION = "TEXT_MOTION"


def part(obj, key):
    return next(
        (m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get(key)), None
    )


def named(g, key):
    n = g.geo("InputNamedAttribute", data_type="FLOAT")
    n.inputs["Name"].default_value = key
    return n.outputs["Attribute"]


def write(g, geo, key, value):
    n = g.geo("StoreNamedAttribute", domain="INSTANCE", data_type="FLOAT")
    n.inputs["Name"].default_value = key
    g.wire(geo, n.inputs["Geometry"])
    g.wire(value, n.inputs["Value"])
    return n.outputs[0]


def build_source(obj):
    g = LayerGraph("BA · 文字排版", "")
    g.t[SOURCE] = True
    n = g.geo("StringToCurves")
    n.name = "BA.Text"
    n.inputs["Align X"].default_value = "Center"
    n.inputs["Align Y"].default_value = "Middle"
    n.inputs["Pivot Point"].default_value = "Midpoint"
    # Store fields before the next modifier. Spaces and newlines stay in
    # Blender's own typesetter rather than becoming extra timeline layers.
    data = write(g, n.outputs["Curve Instances"], WORD, n.outputs["Word"])
    data = write(g, data, INDEX, g.geo("InputIndex").outputs[0])
    data = write(g, data, LINE, n.outputs["Line"])
    bounds = g.geo("InputInstanceBounds")
    extent = g.vec("DISTANCE", *bounds.outputs[:2])
    visible = g.op("GREATER_THAN", extent, 1e-7)
    data = write(g, data, VISIBLE, visible)
    # String to Curves keeps the newline as an empty instance on the
    # preceding line. Interior spaces consume tracking, a line break does not.
    lookahead = g.geo("FieldAtIndex", domain="INSTANCE", data_type="FLOAT")
    g.wire(g.add(g.geo("InputIndex").outputs[0], 1), lookahead.inputs["Index"])
    g.wire(named(g, LINE), lookahead.inputs["Value"])
    same = g.op("COMPARE", named(g, LINE), lookahead.outputs["Value"], 0.1)
    data = write(g, data, ADVANCE, g.maximum(named(g, VISIBLE), same))
    count = g.geo("AccumulateField", domain="INSTANCE")
    g.wire(named(g, VISIBLE), count.inputs["Value"])
    data = write(g, data, LETTER, g.maximum(0, g.minus(count.outputs["Leading"], 1)))
    data = write(g, data, ALPHA, 1)
    m = g.put(obj, data)
    obj.modifiers.move(obj.modifiers.find(m.name), 0)
    return m


def build_finish(obj, stroke=False):
    g = LayerGraph("BA · 文字填充", "")
    g.t[FINISH] = True
    fill = g.geo("FillCurve")
    real = g.geo("RealizeInstances")
    mat = g.geo("SetMaterial")
    mat.name = "BA.TextMaterial"
    # Each letter has its own plane. Filling after realizing would flatten the
    # geometry of 3D-rotated letters and bridge neighbouring contours.
    g.wire(g.geometry, fill.inputs[0])
    g.wire(fill.outputs[0], real.inputs[0])
    if stroke:
        from . import text_art

        g.t["bae_outlines"] = True
        out = text_art.draw_edges(g, real.outputs[0])
    else:
        out = real.outputs[0]
    g.wire(out, mat.inputs[0])
    m = g.put(obj, mat.outputs[0])
    obj.modifiers.move(obj.modifiers.find(m.name), 1)
    return m


def sync(obj, *, drivers=False):
    start = part(obj, SOURCE)
    end = part(obj, FINISH)
    if not start or not end:
        return
    node = start.node_group.nodes.get("BA.Text")
    mat = end.node_group.nodes.get("BA.TextMaterial")
    if not node or not mat:
        return
    data = obj.data
    for label, setting in (
        ("Align X", data.align_x.title()),
        ("Align Y", "Middle" if data.align_y == "CENTER" else data.align_y.replace("_", " ").title()),
    ):
        if node.inputs[label].default_value != setting:
            node.inputs[label].default_value = setting
    if node.inputs["String"].default_value != data.body:
        node.inputs["String"].default_value = data.body
    if node.inputs["Font"].default_value != data.font:
        node.inputs["Font"].default_value = data.font
    if mat.inputs["Material"].default_value != obj.active_material:
        mat.inputs["Material"].default_value = obj.active_material
    for m in obj.modifiers:
        if layerfx.kind_of(m) == MOTION:
            alphabet = m.node_group.nodes.get("BA.Alphabet")
            if alphabet and alphabet.inputs["Font"].default_value != data.font:
                alphabet.inputs["Font"].default_value = data.font
            if alphabet and drivers:
                drive(alphabet.inputs["Size"], data, "size")
            size_value = m.node_group.nodes.get("BA.TrackingSize")
            if drivers and size_value:
                drive(size_value.outputs[0], data, "size")
            spacing = m.node_group.nodes.get("BA.Leading")
            if drivers and spacing:
                port = spacing.outputs[0]
                drive(port, data, "space_line")
                d = port.driver_add("default_value").driver
                size = d.variables.new()
                size.name = "size"
                size.type = "SINGLE_PROP"
                size.targets[0].id_type = "CURVE"
                size.targets[0].id = data
                size.targets[0].data_path = "size"
                d.expression = "size*val"
    if drivers:
        if data.text_boxes:
            drive(node.inputs["Text Box Width"], data, "text_boxes[0].width")
        for label, path in (
            ("Size", "size"),
            ("Character Spacing", "space_character"),
            ("Word Spacing", "space_word"),
            ("Line Spacing", "space_line"),
        ):
            drive(node.inputs[label], data, path)


def drive(port, data, path):
    port.default_value = data.path_resolve(path)
    d = port.driver_add("default_value").driver
    for v in list(d.variables):
        d.variables.remove(v)
    v = d.variables.new()
    v.name = "val"
    v.type = "SINGLE_PROP"
    v.targets[0].id_type = "CURVE"
    v.targets[0].id = data
    v.targets[0].data_path = path
    d.expression = "val"


def opacity(obj, enable):
    from . import blending

    t = materials.tree_for(obj)
    mix = t.nodes.get("BA.Opacity") if t else None
    if not mix or not mix.inputs[0].links:
        return
    factor = t.nodes.get("BA.TextFade")
    if enable and not factor:
        attr = materials.node(t, "ShaderNodeAttribute", 0, -820, "TextAlpha")
        attr.attribute_name = ALPHA
        factor = materials.node(t, "ShaderNodeMath", 260, -650, "TextFade")
        factor.operation = "MULTIPLY"
        t.links.new(mix.inputs[0].links[0].from_socket, factor.inputs[0])
        t.links.new(attr.outputs["Fac"], factor.inputs[1])
        t.links.new(factor.outputs[0], mix.inputs[0])
    elif not enable and factor:
        if factor.inputs[0].links:
            for link in list(factor.outputs[0].links):
                t.links.new(factor.inputs[0].links[0].from_socket, link.to_socket)
        t.nodes.remove(factor)
        if t.nodes.get("BA.TextAlpha"):
            t.nodes.remove(t.nodes.get("BA.TextAlpha"))
    blending.sync_transparency(obj)


def finish_style(obj):
    from . import vector_art

    stroke = any(
        layerfx.kind_of(m) == MOTION and m.node_group.get("bae_glyph_stroke") for m in obj.modifiers
    )
    fin = part(obj, FINISH)
    if fin and bool(fin.node_group.get("bae_outlines")) != stroke:
        old = fin.node_group
        index = obj.modifiers.find(fin.name)
        obj.modifiers.remove(fin)
        if not old.users:
            bpy.data.node_groups.remove(old)
        fin = build_finish(obj, stroke)
        obj.modifiers.move(obj.modifiers.find(fin.name), index)
        sync(obj)
    t = materials.tree_for(obj)
    if t and (
        t.nodes.get("BA.ArtSource")
        or any(layerfx.kind_of(m) == MOTION and m.node_group.get("bae_glyph_ink") for m in obj.modifiers)
    ):
        vector_art.sync_material(obj)
    if t and t.nodes.get("BA.TextFade"):
        from . import blending

        blending.sync_transparency(obj)


def cleanup(obj):
    finish_style(obj)
    if any(layerfx.kind_of(m) == MOTION for m in obj.modifiers):
        return
    for key in (SOURCE, FINISH):
        mod = part(obj, key)
        if mod:
            tree = mod.node_group
            obj.modifiers.remove(mod)
            if not tree.users:
                bpy.data.node_groups.remove(tree)
    opacity(obj, False)


class Glyph(LayerGraph):
    def random(self, index, seed, lo=0, hi=1):
        n = materials.node(self.t, "FunctionNodeRandomValue", 0)
        n.data_type = "FLOAT"
        for key, val in (("Min", lo), ("Max", hi), ("Seed", seed), ("ID", index)):
            self.wire(val, next(s for s in n.inputs if s.name == key and s.enabled))
        return next(o for o in n.outputs if o.enabled)

    def ordering(self, spec):
        # Reuse the typesetter's indices when a lower animator has generated
        # multiple samples or decorative copies of a single character.
        attr = self.geo("InputNamedAttribute", data_type="FLOAT")
        attr.inputs["Name"].default_value = INDEX
        idx = self.switch(
            "FLOAT", attr.outputs["Exists"], self.geo("InputIndex").outputs[0], attr.outputs["Attribute"]
        )
        unit = spec.get("unit")
        if unit:
            idx = named(self, WORD if unit == "word" else LINE)
        elif spec.get("letters"):
            idx = named(self, LETTER)
        stat = self.geo("AttributeStatistic", data_type="FLOAT", domain="INSTANCE")
        self.wire(self.geometry, stat.inputs["Geometry"])
        self.wire(idx, stat.inputs["Attribute"])
        count = stat.outputs["Range"]
        first = self.minus(idx, stat.outputs["Min"])
        rank = self.div(first, self.maximum(1, count))
        order = spec.get("order")
        if order == "random":
            rank = self.random(idx, 17)
        elif order == "back":
            rank = self.inv(rank)
        elif order in {"center", "edge"}:
            rank = self.abs(self.minus(self.mul(rank, 2), 1))
            if order == "edge":
                rank = self.inv(rank)
        return idx, rank, count

    def move(self, data, kind, sock, value):
        n = self.geo(kind)
        self.wire(data, n.inputs[0])
        self.wire(value, n.inputs[sock])
        n.inputs["Local Space"].default_value = kind != "TranslateInstances"
        return n.outputs[0]

    def decode(self, data, distance, amount, symbol=None, rect=None):
        # Use a short shared bank of replacement glyphs. Pick a reference at
        # each original pivot without reflowing the source string or losing
        # the per-letter timing attributes of an earlier animator.
        chars = symbol or "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if rect:
            # A dash or pipe has different metrics and baseline offsets in
            # each font. Keep graphic plates centred at the original pivot.
            plate = self.geo("CurvePrimitiveQuadrilateral", mode="RECTANGLE")
            plate.inputs["Width"].default_value, plate.inputs["Height"].default_value = rect
            alphabet = self.geo("GeometryToInstance")
            self.wire(plate.outputs[0], alphabet.inputs[0])
        else:
            alphabet = self.geo("StringToCurves")
            alphabet.name = "BA.Alphabet"
            alphabet.inputs["String"].default_value = chars
            alphabet.inputs["Pivot Point"].default_value = "Midpoint"
        size = self.geo("AttributeDomainSize", component="INSTANCES")
        self.wire(data, size.inputs["Geometry"])
        joined = self.geo("JoinGeometry")
        for source in (alphabet.outputs[0], data):
            self.wire(source, joined.inputs[0])
        bank = self.set_position(joined.outputs[0], self.combine(0, 0, 0))
        index = self.geo("InputIndex").outputs[0]
        offset = (
            distance
            if symbol
            else self.op("ROUND", self.mul(self.parameter("字符偏移", amount, 0, 500), distance))
        )
        other = self.op("MODULO", self.add(self.mul(index, 7), offset), len(chars))
        choose = self.mul(named(self, VISIBLE), self.op("GREATER_THAN", offset, 0))
        ref = self.switch("INT", choose, index, self.add(size.outputs["Instance Count"], other))
        # Capture on instances before converting them to points. In particular
        # a blank and the following character must keep different indices.
        data = write(self, data, "bae_glyph_pick", ref)
        points = self.geo("InstancesToPoints")
        self.wire(data, points.inputs[0])
        n = self.geo("InstanceOnPoints")
        self.wire(points.outputs[0], n.inputs["Points"])
        self.wire(bank, n.inputs["Instance"])
        n.inputs["Pick Instance"].default_value = True
        self.wire(named(self, "bae_glyph_pick"), n.inputs["Instance Index"])
        return n.outputs[0]

    def animate(self, spec):
        pattern = spec["pattern"]
        p = self.parameter
        progress = self.mul(0.01, p("进度", 0, 0, 100))
        idx, rank, count = self.ordering(spec)
        if pattern == "glyph_transform":
            from . import text_transform

            return text_transform.animate(self, self.geometry, spec, idx, rank, count, progress)
        if pattern == "light":
            from . import text_light

            return text_light.animate(self, self.geometry, spec, idx, rank, progress)
        if pattern == "track":
            from . import text_tracks

            return text_tracks.animate(self, self.geometry, spec, idx, rank, progress)
        if pattern == "dynamics":
            from . import text_dynamics

            return text_dynamics.animate(self, self.geometry, spec, idx, rank, count, progress)
        if pattern == "select":
            from . import text_choreo

            return text_choreo.text(self, self.geometry, spec["action"], idx, rank, count, progress)
        if pattern == "blur":
            from . import text_blur

            return text_blur.animate(self, self.geometry, spec, idx, rank, progress)
        if pattern == "graphic":
            from . import text_graphics

            return text_graphics.graphic(self, self.geometry, spec["graphic"], idx, rank, progress)
        out = pattern == "out" or pattern.endswith("_out")
        moving = pattern in {"wave", "pulse", "swing", "orbit", "hop", "jitter", "helix", "rotate"}
        if pattern == "type" or spec.get("sequence"):
            # The square selector moves one character, word or line at a time.
            edge = self.minus(self.mul(progress, self.add(1, count)), self.mul(count, rank))
            if pattern == "type":
                u = self.op("GREATER_THAN", edge, 0.5)
            else:
                smoothness = self.mul(0.01, p("平滑度", spec.get("smoothness", 100), 0, 100))
                u = self.clip(
                    self.add(0.5, self.div(self.minus(edge, 0.5), self.maximum(0.0001, smoothness)))
                )
        elif pattern == "style" and spec.get("style") != "carve":
            u = progress
        else:
            delay = p("错开", spec.get("delay", 0.38 if moving else 1.5), 0, 30)
            u = self.clip(self.minus(self.mul(progress, self.add(1, delay)), self.mul(delay, rank)))
        smooth = u if spec.get("sequence") else self.mul(self.mul(u, u), self.minus(3, self.mul(2, u)))
        distance = smooth if out else self.inv(smooth)
        alpha = 1 if moving or spec.get("opaque") else self.inv(distance)
        if "opacity" in spec:
            alpha = self.add(
                alpha, self.mul(distance, self.mul(0.01, p("不透明度", spec["opacity"], 0, 100)))
            )
        if moving:
            distance = smooth if pattern == "rotate" else self.sine(self.mul(math.pi, u))
        if pattern == "bounce":
            distance = self.mul(self.inv(u), self.op("COSINE", self.mul(u, math.tau * 1.7)))
            alpha = self.clip(self.mul(u, 5))
        values = {}
        for key, label in (
            ("x", "水平偏移"),
            ("y", "垂直偏移"),
            ("z", "纵深偏移"),
            ("rx", "X 旋转"),
            ("ry", "Y 旋转"),
            ("rz", "Z 旋转"),
        ):
            if key in spec:
                val = p(
                    label,
                    spec[key],
                    -36000 if key.startswith("r") else -500,
                    36000 if key.startswith("r") else 500,
                )
                values[key] = val
        frequency = (
            p("频率", spec.get("frequency", 1.0), 0.01, 100)
            if pattern
            in {
                "jitter",
                "helix",
                "wave",
                "pulse",
                "swing",
                "orbit",
                "hop",
                "flutter",
                "flutter_out",
                "spiral",
                "spiral_out",
                "zig",
            }
            else None
        )
        if frequency is not None:
            phase = self.mul(
                math.tau, self.add(self.mul(u, frequency), self.mul(rank, spec.get("coil", 0.22)))
            )
        if pattern in {"wave", "pulse", "swing"}:
            distance = self.mul(distance, self.sine(phase))
        elif pattern == "hop":
            distance = self.mul(distance, self.abs(self.sine(phase)))
        deltas = []
        angles = []
        for j, key in enumerate(("x", "y", "z", "rx", "ry", "rz")):
            val = 0
            if key in values:
                factor = distance
                if pattern.startswith("scatter"):
                    factor = self.mul(factor, self.random(idx, 41 + j, -1, 1))
                elif pattern in {"flutter", "flutter_out", "zig"} and key in {"ry", "rz", "y"}:
                    factor = self.mul(factor, self.op("COSINE", phase))
                elif pattern == "alternating" and key == "x":
                    factor = self.mul(factor, self.minus(1, self.mul(2, self.op("MODULO", idx, 2))))
                elif pattern == "step":
                    factor = self.div(self.op("ROUND", self.mul(factor, 6)), 6)
                elif pattern == "jitter":
                    seed = self.op("FLOOR", self.mul(u, frequency))
                    offset = self.add(j + 1, seed)
                    factor = self.mul(factor, self.random(idx, offset, -1, 1))
                val = self.mul(values[key], factor)
            if j < 3:
                deltas.append(val)
            else:
                angles.append(self.mul(val, math.pi / 180) if key in values else 0)
        if "radius" in spec:
            radius = p("半径", spec["radius"], 0, 500)
            if pattern == "arc":
                bend = self.mul(math.pi, u)
                deltas[1] = self.add(deltas[1], self.mul(radius, self.sine(bend)))
            else:
                radius = self.mul(radius, distance)
                deltas[0] = self.add(deltas[0], self.mul(radius, self.op("COSINE", phase)))
                j = 2 if pattern == "helix" else 1
                deltas[j] = self.add(deltas[j], self.mul(radius, self.sine(phase)))
        data = self.geometry
        if "decode" in spec:
            data = self.decode(data, distance, spec["decode"])
        if any(key in spec for key in ("scale", "sx", "sy")):
            scale = []
            uniform = p("缩放", 100 * spec["scale"], -10000, 10000) if "scale" in spec else None
            for key, label in (("sx", "水平缩放"), ("sy", "垂直缩放")):
                val = p(label, 100 * spec[key], -10000, 10000) if key in spec else uniform
                if val is not None:
                    delta = self.mul(val, 0.01)
                    if not moving:
                        delta = self.minus(delta, 1)
                    val = self.add(1, self.mul(distance, delta))
                else:
                    val = 1
                scale.append(val)
            data = self.move(data, "ScaleInstances", "Scale", self.combine(*scale, 1))
        if any(k in spec for k in ("rx", "ry", "rz")):
            rotation = materials.node(self.t, "FunctionNodeEulerToRotation", 0)
            self.wire(self.combine(*angles), rotation.inputs[0])
            data = self.move(data, "RotateInstances", "Rotation", rotation.outputs[0])
        if any(k in spec for k in ("x", "y", "z", "radius")):
            data = self.move(data, "TranslateInstances", "Translation", self.combine(*deltas))
        if not moving:
            data = write(self, data, ALPHA, self.mul(named(self, ALPHA), alpha))
        if "style" in spec:
            from . import text_art

            data = text_art.decorate(self, data, spec, idx, rank, u, progress)
        return data


def apply(scene, row, code):
    from .catalog import RECORDS

    if not row or not row.obj or row.obj.type != "FONT" or row.locked:
        raise ValueError("请先选择未锁定的文字图层")
    obj = row.obj
    if not materials.tree_for(obj):
        raise ValueError("此预设需要带图层材质的文字")
    frame = scene.frame_current
    if frame < row.first or frame >= min(scene.frame_end, row.end - 1):
        raise ValueError("请在图层的可见时段保留至少两帧")
    spec = TEXT_PRESETS[code].copy()
    spec["pixel"] = scene.bae.width / max(1, scene.render.resolution_x)
    if "px" in spec:
        x, y = spec["px"]
        factor = scene.bae.width / max(1, scene.render.resolution_x)
        if x:
            spec["x"] = x * factor
        if y:
            spec["y"] = -y * factor
    seconds = (
        1.8 if spec["pattern"] in {"jitter", "hop", "swing", "wave", "pulse", "orbit", "rotate"} else 1.2
    )
    if spec["pattern"] == "track":
        seconds = 3.6 if spec["track"] in {1, 3, 11, 13, 17, 21, 22, 25, 26, 27, 33, 34, 39} else 2.4
    seconds = spec.get("seconds", seconds)
    last = min(frame + max(1, nearest(seconds * rate(scene))), row.end - 1, scene.frame_end)
    motion = None
    g = Glyph(RECORDS[code].label, MOTION)
    try:
        g.t["bae_preset"] = code
        result = g.animate(spec)
        if not part(obj, SOURCE):
            build_source(obj)
            build_finish(obj, g.t.get("bae_glyph_stroke", False))
        opacity(obj, True)
        motion = g.put(obj, result)
        finish_style(obj)
        sync(obj, drivers=True)
        end = part(obj, FINISH)
        obj.modifiers.move(obj.modifiers.find(motion.name), obj.modifiers.find(end.name))
        progress = next(ch for _, ch in materials.mod_controls(motion) if ch.label == "进度")
        for t, value in ((frame, 0), (last, 100)):
            progress.set(0, value)
            progress.insert(t)
        row.expanded = "U"
        scene.frame_set(frame)
        return motion
    except Exception:
        if motion:
            obj.modifiers.remove(motion)
        if g.t and not g.t.users:
            bpy.data.node_groups.remove(g.t)
        cleanup(obj)
        raise
