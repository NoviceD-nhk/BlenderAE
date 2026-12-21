# SPDX-License-Identifier: GPL-3.0-or-later
"""Number and text overlays expressed entirely as native geometry nodes."""

import math
import os

import bpy

from . import animation, catalog, layerfx, materials
from .deform import new_socket
from .timing import nearest, rate
from .vector_art import Art

INK = "bae_glyph_colour"
ALPHA = "bae_glyph_alpha"
CLOCK = "文字图层时间"
TYPES = catalog.LETTER_FX
PRESETS = catalog.LETTER_PRESETS


def populate(t):
    code = t.get("bae_lettering")
    n = t.nodes.get("BA.Words")
    if not n:
        return
    words = t["bae_dictionary"].split("、")
    if code == "P20.02":
        selected = set(words)
        words = [int(word in selected) for word in t.nodes["BA.文字"].string.split()] or [0]
    while len(n.index_switch_items) < len(words):
        n.index_switch_items.new()
    while len(n.index_switch_items) > len(words):
        n.index_switch_items.remove(n.index_switch_items[-1])
    for i, w in enumerate(words, 1):
        n.inputs[i].default_value = w
    if t.nodes.get("BA.WordCount"):
        t.nodes["BA.WordCount"].integer = len(words)


def sync_text(obj):
    if obj.type != "FONT":
        return
    for m in obj.modifiers:
        if m.type == "NODES" and m.node_group:
            t = m.node_group
            if t.get("bae_lettering") in {"P20.02", "P20.07"} and t.nodes.get("BA.文字"):
                t.nodes["BA.文字"].string = obj.data.body
                t.nodes["BA.Letters"].inputs["Font"].default_value = obj.data.font
                populate(t)


def ink_material():
    old = next((m for m in bpy.data.materials if m.get("bae_letter_ink")), None)
    if old:
        return old
    m = bpy.data.materials.new("文字 · 填充与描边")
    m["bae_letter_ink"] = True
    if not m.node_tree:
        m.use_nodes = True
    m.surface_render_method = "DITHERED"
    t = m.node_tree
    t.nodes.clear()
    ink = materials.node(t, "ShaderNodeAttribute", -560, 200)
    alpha = materials.node(t, "ShaderNodeAttribute", -560, -30)
    ink.attribute_name = INK
    alpha.attribute_name = ALPHA
    obj = materials.node(t, "ShaderNodeObjectInfo", -560, -300)
    emission = materials.node(t, "ShaderNodeEmission", -280, 200)
    multiply = materials.node(t, "ShaderNodeMath", -270, -130)
    multiply.operation = "MULTIPLY"
    trans = materials.node(t, "ShaderNodeBsdfTransparent", -260, -350)
    mix = materials.node(t, "ShaderNodeMixShader", 0, 0)
    out = materials.node(t, "ShaderNodeOutputMaterial", 270, 0)
    for source, dest in (
        (ink.outputs["Color"], emission.inputs[0]),
        (alpha.outputs["Fac"], multiply.inputs[0]),
        (obj.outputs["Alpha"], multiply.inputs[1]),
        (multiply.outputs[0], mix.inputs[0]),
        (trans.outputs[0], mix.inputs[1]),
        (emission.outputs[0], mix.inputs[2]),
        (mix.outputs[0], out.inputs[0]),
    ):
        t.links.new(source, dest)
    return m


def font(obj):
    if obj.type == "FONT" and obj.data.font and obj.data.font.filepath != "<builtin>":
        return obj.data.font
    for path in (
        os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts/msyh.ttc"),
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ):
        if os.path.isfile(path):
            try:
                return bpy.data.fonts.load(path, check_existing=True)
            except RuntimeError:
                pass
    return bpy.data.fonts.get("Bfont")


class Lettering(Art):
    def __init__(self, scene, row, code):
        kind = TYPES.get(code, "COUNTER")
        layerfx.LayerGraph.__init__(self, catalog.RECORDS[code].label, kind)
        self.code = code
        self.t["bae_lettering"] = code
        self.fps = rate(scene)
        self.obj = row.obj
        self.extent = self.obj.get("bae_size", (6, 3))
        self.mat = ink_material()
        self.frame = self.geo("InputSceneTime").outputs["Frame"]
        self.position = self.geo("InputPosition").outputs[0]
        self.index = self.geo("InputIndex").outputs[0]
        self.axis = None
        self.scale_unit = layerfx.pixel_size(row.obj)

    def function(self, kind, *args):
        node = materials.node(self.t, "FunctionNode" + kind, 0)
        for socket, value in zip(node.inputs, args):
            self.wire(value, socket)
        return node.outputs[0]

    def format(self, template, **items):
        node = materials.node(self.t, "FunctionNodeFormatString", 0)
        node.inputs[0].default_value = template
        for name, item in items.items():
            kind, value = item if isinstance(item, tuple) else ("INT", item)
            node.format_items.new(kind, name)
            self.wire(value, node.inputs[name])
        return node.outputs[0]

    def text(self, identifier, value):
        node = materials.node(self.t, "FunctionNodeInputString", 0)
        node.name = "BA." + identifier
        node.label = identifier
        node.string = value
        return node.outputs[0]

    def integer(self, name, default, lo, hi):
        p = new_socket(self.t, name, "NodeSocketInt")
        p.min_value = lo
        p.max_value = hi
        p.default_value = default
        return self.start.outputs[name]

    def option_string(self, selection, values):
        out = values[0]
        for i, st in enumerate(values[1:], 2):
            out = self.switch("STRING", self.test(selection, i), out, st)
        return out

    def floor(self, value):
        return self.op("FLOOR", value)

    def whole(self, v, d):
        return self.floor(self.div(v, d))

    def mod(self, v, d):
        return self.op("FLOORED_MODULO", v, d)

    def layer_seconds(self):
        if not self.start.outputs.get(CLOCK):
            new_socket(self.t, CLOCK)
        return self.start.outputs[CLOCK]

    def smpte(self, frames, fps, drop=0, show_frames=True):
        # Drop two frame numbers each minute except every tenth at 29.97,
        # or four at 59.94. The physical frames remain continuous.
        n = self.floor(self.add(frames, 0.0001))
        nominal = self.maximum(1, self.op("ROUND", fps))
        step = self.add(self.mul(self.test(nominal, 30), 2), self.mul(self.test(nominal, 60), 4))
        skip = self.mul(drop, step)
        ten = self.minus(self.mul(nominal, 600), self.mul(skip, 9))
        minute = self.minus(self.mul(nominal, 60), skip)
        m = self.mod(n, ten)
        blocks = self.mul(9, self.whole(n, ten))
        mins = self.maximum(0, self.whole(self.minus(m, skip), minute))
        t = self.add(n, self.mul(skip, self.add(blocks, mins)))
        sec = self.whole(t, nominal)
        args = dict(
            h=self.mod(self.whole(sec, 3600), 24), m=self.mod(self.whole(sec, 60), 60), s=self.mod(sec, 60)
        )
        if not show_frames:
            return self.format("{h:02d}:{m:02d}:{s:02d}", **args)
        args["f"] = self.mod(t, nominal)
        normal = self.format("{h:02d}:{m:02d}:{s:02d}:{f:02d}", **args)
        if isinstance(drop, int) and not drop:
            return normal
        return self.switch(
            "STRING",
            self.op("GREATER_THAN", skip, 0),
            normal,
            self.format("{h:02d}:{m:02d}:{s:02d};{f:02d}", **args),
        )

    def timecode(self):
        mode = self.option(
            "显示格式", 1, ("SMPTE 时码", "帧编号", "英尺 + 帧（35 毫米）", "英尺 + 帧（16 毫米）")
        )
        source = self.option("时间源", 1, ("图层源", "合成", "自定义"))
        fps = self.parameter("时间单位", self.fps, 1, 240)
        start = self.integer("开始帧", 0, -1000000, 1000000)
        drop = self.boolean("丢帧")
        local = self.mul(self.layer_seconds(), self.fps)
        value = self.choose(self.test(source, 2), local, self.frame)
        value = self.choose(
            self.test(source, 3), value, self.add(start, self.mul(self.layer_seconds(), fps))
        )
        value = self.floor(self.add(value, 0.0001))
        rate = self.choose(self.test(source, 3), self.fps, fps)

        def feet(step):
            return self.format(
                "{feet:d}+{frames:02d}", feet=self.whole(value, step), frames=self.mod(value, step)
            )

        return self.option_string(
            mode, (self.smpte(value, rate, drop), self.format("{n:d}", n=value), feet(16), feet(40))
        )

    def calendar(self, days):
        # Civil date from day offset, 1995-01-01 = 0, using March-based years.
        z = self.add(self.floor(days), 728599)
        era = self.whole(z, 146097)
        doy = self.minus(z, self.mul(era, 146097))
        yr = self.whole(
            self.minus(
                self.add(self.minus(doy, self.whole(doy, 1460)), self.whole(doy, 36524)),
                self.whole(doy, 146096),
            ),
            365,
        )
        d = self.minus(doy, self.minus(self.add(self.mul(yr, 365), self.whole(yr, 4)), self.whole(yr, 100)))
        mp = self.whole(self.add(self.mul(d, 5), 2), 153)
        day = self.add(self.minus(d, self.whole(self.add(self.mul(mp, 153), 2), 5)), 1)
        jan = self.op("GREATER_THAN", mp, 9)
        month = self.add(mp, self.choose(jan, 3, -9))
        year = self.add(self.add(yr, self.mul(era, 400)), jan)
        return year, month, day

    def numbers(self):
        mode = self.option(
            "类型",
            1,
            (
                "数目",
                "数目（不足补零）",
                "时间码 30",
                "时间码 25",
                "时间码 24",
                "时间",
                "数字日期",
                "短日期",
                "长日期",
                "十六进制",
            ),
        )
        random = self.boolean("随机值")
        value = self.parameter("数值 / 位移 / 随机最大", 0, -1e6, 1e6)
        digits = self.integer("小数位数", 0, 0, 8)
        width = self.integer("位数", 4, 1, 16)
        seed = self.integer("随机种子", 0, 0, 999999)
        rng = self.frac(
            self.mul(2179.41, self.sine(self.add(self.mul(self.frame, 12.975), self.mul(seed, 85.057))))
        )
        value = self.choose(random, value, self.mul(rng, self.choose(self.test(value, 0), value, 30000)))
        decimal = self.function("ValueToString", value, digits)
        absolute = self.function("ValueToString", self.abs(value), digits)
        sign = self.switch("STRING", self.op("LESS_THAN", value, 0), "", "-")
        need = self.maximum(0, self.minus(width, self.function("StringLength", decimal)))
        zeros = self.function("SliceString", "0000000000000000", 0, need)
        padded = self.format(
            "{sign}{zeros}{amount}",
            sign=("STRING", sign),
            zeros=("STRING", zeros),
            amount=("STRING", absolute),
        )
        fps = self.choose(self.test(mode, 4), self.choose(self.test(mode, 5), 30, 24), 25)
        frames = self.add(self.mul(self.layer_seconds(), fps), value)
        tc = self.smpte(frames, fps)
        clock = self.format("{h:02d}:{m:02d}", h=self.mod(self.whole(value, 60), 24), m=self.mod(value, 60))
        y, m, d = self.calendar(value)
        short = self.format("{m:02d}/{d:02d}/{y:02d}", m=m, d=d, y=self.mod(y, 100))
        date = self.format("{y:04d}-{m:02d}-{d:02d}", y=y, m=m, d=d)
        full = self.format("{y:d}年{m:d}月{d:d}日", y=y, m=m, d=d)
        hx = self.format("{value:08X}", value=self.mul(65536, value))
        return self.option_string(mode, (decimal, padded, tc, tc, tc, clock, date, short, full, hx))

    def string_value(self):
        code = self.code
        if code == "E18.01":
            value = self.timecode()
        elif code == "E18.00":
            value = self.numbers()
        elif code == "P20.00":
            self.t["bae_dictionary"] = "一、二、三、四、五、六、七、八、九、十"
            n = self.geo("IndexSwitch", data_type="STRING")
            n.name = "BA.Words"
            size = materials.node(self.t, "FunctionNodeInputInt", 0)
            size.name = "BA.WordCount"
            populate(self.t)
            speed = self.parameter("每秒词数", 5, 0, 100)
            self.wire(
                self.mod(self.floor(self.mul(self.layer_seconds(), speed)), size.outputs[0]), n.inputs[0]
            )
            return n.outputs[0]
        elif code in {"E14.01", "E14.06", "P20.02", "P20.07"}:
            return self.text("文字", self.obj.data.body if self.obj.type == "FONT" else "输入文字")
        elif code in {"P20.01", "P20.03"}:
            value = self.smpte(self.frame, self.fps)
        elif code == "P20.04":
            value = self.format("{n:d}", n=self.floor(self.frame))
        else:
            current = self.parameter("数值", 0, -1e7, 1e7)
            if code == "P32.03":
                value = self.smpte(self.mul(current, self.fps), self.fps, show_frames=False)
            else:
                decimals = self.integer("小数位数", 2 if code == "P32.01" else 0, 0, 8)
                value = self.function("ValueToString", current, decimals)
        prefix = self.text("前缀", "$" if code == "P32.01" else "")
        suffix = self.text("后缀", "%" if code == "P32.02" else "")
        return self.format(
            "{head}{text}{tail}", head=("STRING", prefix), text=("STRING", value), tail=("STRING", suffix)
        )

    def bend(self, instances):
        shape = self.option("路径形状", 1, ("贝塞尔曲线", "直线", "圆形"))
        a = self.point("顶点 1", -2.2, -0.45)
        b = self.point("切点 1", -1.3, 1.3)
        c = self.point("切点 2", 1.3, 1.3)
        d = self.point("顶点 2", 2.2, -0.45)
        curve = self.op2(
            "CurvePrimitiveBezierSegment",
            {"Resolution": 96, "Start": a, "Start Handle": b, "End Handle": c, "End": d},
        )
        line = self.op2("CurvePrimitiveLine", {"Start": a, "End": d})
        circle = self.circle(self.parameter("半径", 1.3, 0.01, 100))
        path = self.switch("GEOMETRY", self.test(shape, 2), curve, line)
        path = self.switch("GEOMETRY", self.test(shape, 3), path, circle)
        margin = self.mul(self.parameter("起始边距", 0, -10000, 10000), 0.01)
        reverse = self.boolean("反转路径")
        follow = self.boolean("垂直于路径", True)
        length = self.op2("CurveLength", {"Curve": path})
        x, y, z = self.parts(self.position)
        t = self.add(self.add(0.5, self.div(x, self.maximum(length, 1e-5))), margin)
        t = self.choose(reverse, t, self.inv(t))
        t = self.choose(self.test(shape, 3), self.clip(t), self.frac(t))
        sampler = self.geo("SampleCurve")
        self.wire(path, sampler.inputs["Curves"])
        self.wire(t, sampler.inputs["Factor"])
        angle = self.op(
            "ARCTAN2", self.parts(sampler.outputs["Tangent"])[1], self.parts(sampler.outputs["Tangent"])[0]
        )
        angle = self.mul(follow, self.add(angle, self.mul(math.pi, reverse)))
        # Rotate around each letter's midpoint before moving it along the path.
        rotated = self.op2(
            "RotateInstances",
            {
                "Instances": instances,
                "Rotation": self.rot(angle),
                "Pivot Point": self.position,
                "Local Space": False,
            },
        )
        delta = self.vec("SUBTRACT", sampler.outputs["Position"], self.position)
        return self.op2(
            "TranslateInstances", {"Instances": rotated, "Translation": delta, "Local Space": False}
        )

    def paint(self, geo, color, alpha=1, z=0):
        geo = layerfx.write_attribute(self, geo, INK, color, "FLOAT_COLOR")
        geo = layerfx.write_attribute(self, geo, ALPHA, alpha)
        geo = self.op2("SetMaterial", {"Geometry": geo, "Material": self.mat})
        return self.move(geo, z=z)

    def draw(self):
        text = self.string_value()
        n = self.geo("StringToCurves")
        n.name = "BA.Letters"
        chosen = font(self.obj)
        if chosen:
            n.inputs["Font"].default_value = chosen
        n.inputs["Align X"].default_value = "Center"
        n.inputs["Align Y"].default_value = "Middle"
        n.inputs["Pivot Point"].default_value = "Midpoint"
        w, h = self.extent
        initial = min(h * 0.23, w / 9) if self.code == "E18.01" else min(h * 0.5, w / 5, 1.0)
        size = self.parameter("文字大小", initial, 0.001, 1000)
        location = self.point("文本位置", 0, -0.35 * h if self.code == "E18.01" else 0)
        tracking = self.parameter("字符间距", 1, 0.01, 10)
        self.wire(text, n.inputs["String"])
        self.wire(size, n.inputs["Size"])
        self.wire(tracking, n.inputs["Character Spacing"])
        instances = n.outputs["Curve Instances"]
        if self.code == "P20.02":
            self.t["bae_dictionary"] = "and、for、to、from、of"
            words = self.geo("IndexSwitch", data_type="FLOAT")
            words.name = "BA.Words"
            populate(self.t)
            self.wire(n.outputs["Word"], words.inputs[0])
            instances = self.op2(
                "StoreNamedAttribute",
                {"Geometry": instances, "Name": "bae_match", "Value": words.outputs[0]},
                data_type="FLOAT",
                domain="INSTANCE",
            )
        if self.code == "E14.06":
            instances = self.bend(instances)
        if self.code == "E18.00" or self.code.startswith("P32."):
            proportional = self.boolean("比例间距")
            count = self.geo("AttributeDomainSize", component="INSTANCES")
            self.wire(instances, count.inputs["Geometry"])
            length = count.outputs["Instance Count"]
            index = self.minus(self.index, self.mul(self.minus(length, 1), 0.5))
            dest = self.combine(self.mul(index, self.mul(self.mul(size, tracking), 0.52)), 0, 0)
            shift = self.vec("SUBTRACT", dest, self.position)
            moved = self.op2(
                "TranslateInstances", {"Instances": instances, "Translation": shift, "Local Space": False}
            )
            instances = self.switch("GEOMETRY", proportional, moved, instances)
        fill = self.op2("RealizeInstances", {"Geometry": self.fill(instances)})
        opacity = self.mul(self.parameter("不透明度", 100, 0, 100), 0.01)
        ink = self.parameter("填充颜色", tuple(self.obj.color[:3]) if self.code in PRESETS else (1, 1, 1))
        if self.code == "P20.02":
            found = self.op2("InputNamedAttribute", {"Name": "bae_match"}, data_type="FLOAT")
            highlight = self.parameter("选中词颜色", (1.0, 0.32, 0.04))
            ink = self.vec("ADD", ink, self.scale(self.vec("SUBTRACT", highlight, ink), found))
        if self.code in {"E18.01", "P20.07"}:
            box = self.boolean("显示方框", True)
            backdrop = self.parameter("方框颜色", (0.015, 0.015, 0.015))
            bbox = self.geo("BoundBox")
            self.wire(fill, bbox.inputs[0])
            x, y, z = self.parts(self.vec("SUBTRACT", bbox.outputs["Max"], bbox.outputs["Min"]))
            hx = self.parameter("水平边距", 0.2, 0, 10)
            hy = self.parameter("垂直边距", 0.12, 0, 10)
            panel = self.box(
                self.add(x, self.mul(size, self.mul(2, hx))), self.add(y, self.mul(size, self.mul(2, hy)))
            )
            bg = self.paint(panel, backdrop, opacity)
            combined = self.union(
                self.switch("GEOMETRY", box, None, bg), self.paint(fill, ink, opacity, 0.0003)
            )
        else:
            style = self.option("显示选项", 1, ("仅填充", "仅描边", "在描边上填充", "在填充上描边"))
            line = self.parameter("描边颜色", (0.02, 0.02, 0.02))
            self.axis = self.parameter("描边宽度", 0.021, 0.0001, 10)
            path = self.op2("RealizeInstances", {"Geometry": instances})
            stroke = self.stroke(path)
            depth = self.choose(self.test(style, 4), -0.0003, 0.0003)
            combined = self.union(
                self.switch("GEOMETRY", self.test(style, 2), self.paint(fill, ink, opacity), None),
                self.switch(
                    "GEOMETRY", self.test(style, 1), self.paint(stroke, line, opacity, depth), None
                ),
            )
        composite = self.boolean("在原始图像上合成", self.code == "E18.01")
        shift = self.vec("ADD", location, (0, 0, 0.001))
        label = self.op2("Transform", {"Geometry": combined, "Translation": shift})
        base = self.switch("GEOMETRY", composite, None, self.geometry)
        return self.union(base, label)


def apply(scene, row, code):
    if not row or not row.obj or row.locked or row.obj.type not in {"MESH", "CURVE", "FONT"}:
        raise ValueError("请选择未锁定的画面图层")
    if code in PRESETS and row.obj.type != "FONT":
        raise ValueError("请选择文字图层")
    obj = row.obj
    g = Lettering(scene, row, code)
    try:
        geo = g.draw()
        m = g.put(obj, geo)
        pivot, _ = animation.anchor_info(obj)
        if pivot:
            obj.modifiers.move(obj.modifiers.find(m.name), obj.modifiers.find(pivot.name))
        for s in g.t.interface.items_tree:
            if s.item_type != "SOCKET" or s.name != CLOCK:
                continue
            ch = animation.Channel(getattr(m.properties.inputs, s.identifier), "value", CLOCK)
            ch.set(0, 0)
            ch.insert(row.origin)
            ch.set(0, 1)
            ch.insert(row.origin + rate(scene) * row.stretch / 100)
            ch.fcurves()[0].extrapolation = "LINEAR"
        if code.startswith("P32."):
            value = next(ch for tag, ch in materials.mod_controls(m) if ch.label == "数值")
            frame = max(row.first, min(row.end - 2, scene.frame_current))
            a, b, duration = {
                "P32.00": (10, 0, 10),
                "P32.01": (0, 1000, 2),
                "P32.02": (0, 100, 2),
                "P32.03": (10, 0, 10),
            }[code]
            last = min(row.end - 1, frame + max(1, nearest(duration * rate(scene))))
            for f, y in ((frame, a), (last, b)):
                value.set(0, y)
                value.insert(f)
            row.expanded = "U"
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        return m
    except Exception:
        if not g.t.users:
            bpy.data.node_groups.remove(g.t)
        raise
