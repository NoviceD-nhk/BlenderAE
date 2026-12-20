# SPDX-License-Identifier: GPL-3.0-or-later
"""Native light options shared by New Layer and Layer Settings."""

from math import pi, radians

from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty

TYPES = {"POINT": "点光", "SUN": "日光", "SPOT": "聚光", "AREA": "面光"}
SHAPES = {"SQUARE": "正方形", "RECTANGLE": "矩形", "DISK": "圆盘", "ELLIPSE": "椭圆"}
SUN = 3.0
POWER = 700.0
SIZE = 5.0


def rename(settings, ctx):
    if getattr(settings, "form", "") == "LIGHT" and settings.title in TYPES.values():
        settings.title = TYPES[settings.light_type]


class LightFields:
    light_type: EnumProperty(
        name="灯光类型",
        items=[(k, label, "", "LIGHT_" + k, i) for i, (k, label) in enumerate(TYPES.items())],
        default="AREA",
        options={"SKIP_SAVE"},
        update=rename,
    )
    light_color: FloatVectorProperty(
        name="灯光颜色",
        subtype="COLOR",
        size=3,
        default=(1, 1, 1),
        min=0,
        soft_max=1,
        options={"SKIP_SAVE"},
    )
    light_power: FloatProperty(
        name="功率 (W)", default=POWER, soft_min=0, soft_max=4000, options={"SKIP_SAVE"}
    )
    sun_power: FloatProperty(
        name="强度 (W/m²)", default=SUN, soft_min=0, soft_max=20, options={"SKIP_SAVE"}
    )
    shadows: BoolProperty(name="投射阴影", default=True, options={"SKIP_SAVE"})
    radius: FloatProperty(name="半径", default=0.25, min=0, unit="LENGTH", options={"SKIP_SAVE"})
    sun_angle: FloatProperty(
        name="角度", default=radians(0.526), min=0, max=pi, subtype="ANGLE", options={"SKIP_SAVE"}
    )
    spot_angle: FloatProperty(
        name="光束角度", default=radians(45), min=radians(1), max=pi, subtype="ANGLE", options={"SKIP_SAVE"}
    )
    spot_blend: FloatProperty(
        name="边缘柔和度", default=0.15, min=0, max=1, subtype="FACTOR", options={"SKIP_SAVE"}
    )
    area_shape: EnumProperty(
        name="形状", items=[(k, v, "") for k, v in SHAPES.items()], default="SQUARE", options={"SKIP_SAVE"}
    )
    area_x: FloatProperty(name="尺寸", default=SIZE, unit="LENGTH", min=0, options={"SKIP_SAVE"})
    area_y: FloatProperty(name="高度", default=SIZE, unit="LENGTH", min=0, options={"SKIP_SAVE"})


def fields(typ):
    yield "light_color", "color"
    yield ("sun_power" if typ == "SUN" else "light_power"), "energy"
    if typ == "SUN":
        yield "sun_angle", "angle"
    elif typ == "AREA":
        yield "area_shape", "shape"
        yield "area_x", "size"
        yield "area_y", "size_y"
    else:
        yield "radius", "shadow_soft_size"
        if typ == "SPOT":
            yield "spot_angle", "spot_size"
            yield "spot_blend", "spot_blend"
    yield "shadows", "use_shadow"


def load(op, data):
    op.light_type = data.type
    for prop, key in fields(data.type):
        setattr(op, prop, getattr(data, key))


def apply(op, data, *, creating=False):
    # Editing name / timing alone should never change existing animation
    # or swap the underlying Blender data block.
    if not creating and not op.properties.is_property_set("light_type"):
        return
    if op.light_type != data.type:
        raise ValueError("灯光类型已改变，请重新打开图层设置")
    for prop, key in fields(data.type):
        if prop == "area_y" and op.area_shape not in {"RECTANGLE", "ELLIPSE"}:
            continue
        value = getattr(op, prop)
        current = getattr(data, key)
        if tuple(current) != tuple(value) if key == "color" else current != value:
            setattr(data, key, value)


def draw(op, layout, *, creating=False):
    if creating:
        choices = layout.row(align=True)
        choices.use_property_split = False
        choices.prop(op, "light_type", expand=True)
        layout.separator()
    else:
        layout.label(text=TYPES[op.light_type], icon="LIGHT_" + op.light_type)
    for prop, _ in fields(op.light_type):
        if prop in {"area_x", "area_y"}:
            pair = op.area_shape in {"RECTANGLE", "ELLIPSE"}
            if prop == "area_y" and not pair:
                continue
            layout.prop(op, prop, text=("宽度" if prop == "area_x" else "高度") if pair else "尺寸")
        else:
            layout.prop(op, prop)
