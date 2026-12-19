# SPDX-License-Identifier: GPL-3.0-or-later
"""Use Blender's own 5.3 add-menu categories. Read literals, never execute menu source."""

import ast
import inspect
from functools import lru_cache

import bpy

from . import workspace
from .language import label

CATEGORIES = {
    "Input": "输入",
    "Output": "输出",
    "Texture": "纹理",
    "Vector": "矢量",
    "Color": "颜色",
    "Shader": "着色器",
    "Math": "数学",
    "Text": "文本",
    "Constant": "常量",
    "Displacement": "置换",
    "Layout": "布局",
    "Converter": "转换器",
    "Group": "组",
    "Geometry": "几何",
    "Attribute": "属性",
    "Instances": "实例",
    "Utilities": "实用工具",
    "Curve": "曲线",
    "Material": "材质",
    "Mesh": "网格",
    "Read": "读取",
    "Write": "写入",
    "Operations": "操作",
    "Primitives": "基本体",
    "Point": "点",
    "Volume": "体积",
}


@lru_cache(maxsize=8)
def catalog(tree_type, lang, engine):
    from bl_ui import node_add_menu_compositor as compositor
    from bl_ui import node_add_menu_geometry as geometry
    from bl_ui import node_add_menu_shader as shader

    m = {"GeometryNodeTree": geometry, "CompositorNodeTree": compositor}.get(tree_type, shader)
    result = {}

    def add(ident, group):
        t = getattr(bpy.types, ident, None)
        if not t or not issubclass(t, bpy.types.Node) or ident in result:
            return
        name = t.bl_rna.name
        result[ident] = (CATEGORIES.get(group, label(group)), label(name), "nodes")

    for cls in ast.parse(inspect.getsource(m)).body:
        if not isinstance(cls, ast.ClassDef):
            continue
        title = getattr(getattr(m, cls.name, None), "bl_label", "其他")
        for call in ast.walk(cls):
            if not isinstance(call, ast.Call):
                continue
            rule = next((getattr(k.value, "id", "") for k in call.keywords if k.arg == "poll"), "")
            if rule in {
                "line_style_shader_nodes_poll",
                "world_shader_nodes_poll",
                "object_light_shader_nodes_poll",
            }:
                continue
            if engine == "BLENDER_EEVEE" and rule in {
                "cycles_shader_nodes_poll",
                "object_not_eevee_shader_nodes_poll",
            }:
                continue
            if engine == "CYCLES" and rule in {"eevee_shader_nodes_poll", "object_eevee_shader_nodes_poll"}:
                continue
            for arg in call.args:
                if (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and arg.value.startswith(
                        (
                            "ShaderNode",
                            "CompositorNode",
                            "GeometryNode",
                            "FunctionNode",
                            "NodeGroup",
                            "NodeFrame",
                            "NodeReroute",
                        )
                    )
                ):
                    add(arg.value, title)
    for ident, cat in [
        ("ShaderNodeMix", "颜色"),
        ("ShaderNodeMath", "数学"),
        ("ShaderNodeVectorMath", "矢量"),
        ("NodeGroupInput", "组"),
        ("NodeGroupOutput", "组"),
        ("NodeReroute", "布局"),
        ("NodeFrame", "布局"),
    ]:
        add(ident, cat)
    return result


def library(space):
    return catalog(space.tree_type, bpy.context.preferences.view.language, bpy.context.scene.render.engine)


def add(ctx, key, mouse=None):
    area = workspace.node_area(ctx)
    if not area:
        raise ValueError("请先进入节点编辑器")
    sp = area.spaces.active
    tree = sp.edit_tree
    if not tree or key not in library(sp):
        raise ValueError("该节点不适用于当前编辑器")
    reg = workspace.region(area)
    x, y = (mouse[0] - reg.x, mouse[1] - reg.y) if mouse else (reg.width * 0.48, reg.height * 0.52)
    x, y = reg.view2d.region_to_view(x, y)
    with ctx.temp_override(area=area, region=reg):
        n = tree.nodes.new(key)
        for other in tree.nodes:
            other.select = other == n
        tree.nodes.active = n
        dpi = ctx.preferences.system.ui_scale
        n.location = (x / dpi - 55, y / dpi + 36)
        area.tag_redraw()
