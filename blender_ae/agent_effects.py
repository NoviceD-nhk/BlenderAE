# SPDX-License-Identifier: GPL-3.0-or-later
"""Build native, named effect groups off the layer, then attach a validated graph once."""

import re

import bpy

from . import adjustment, materials, model, nodes

# Intersect with Blender's add menu. No scripts, files, arbitrary groups or scene lookups.
SAFE = {
    "ShaderNode" + name
    for name in (
        "BrightContrast Gamma HueSaturation Invert RGBToBW CombineColor SeparateColor Blackbody "
        "TexCoord Mapping TexBrick TexChecker TexGabor TexGradient TexMagic TexNoise TexVoronoi "
        "TexWave TexWhiteNoise CombineXYZ SeparateXYZ Math VectorMath VectorRotate Mix Clamp "
        "MapRange RadialTiling LayerWeight Fresnel NewGeometry Wireframe ValToRGB"
    ).split()
} | {
    "CompositorNode" + name
    for name in (
        "ImageCoordinates CombineColor SeparateColor Invert RGBToBW BrightContrast Exposure HueSat "
        "AlphaOver SetAlpha Filter Blur Glare DilateErode Translate Transform Rotate Scale Flip "
        "Lensdist Pixelate Posterize Normalize AntiAliasing"
    ).split()
}
SETTINGS = (
    "data_type",
    "operation",
    "mode",
    "blend_type",
    "use_clamp",
    "clamp_factor",
    "clamp_result",
    "noise_dimensions",
    "voronoi_dimensions",
    "feature",
    "distance",
    "gradient_type",
    "wave_type",
    "bands_direction",
    "rings_direction",
    "wave_profile",
    "vector_type",
    "rotation_type",
    "interpolation_type",
    "clamp",
    "normalize",
    "noise_type",
    "invert",
    "factor_mode",
)


def title(value, chinese=True):
    if value.strip() != value or not value or len(value.encode()) > 60 or not value.isprintable():
        raise ValueError("名称应简短清楚，不含首尾空格或换行，最多 60 个 UTF-8 字节")
    if chinese and not re.search(r"[\u3400-\u9fff]", value):
        raise ValueError(f"请给「{value}」使用说明用途的中文名")
    if re.fullmatch(
        r"(图层|效果|自制效果|控件|参数|节点|layer|effect|node|test)[ ._\-\d]*", value, re.IGNORECASE
    ):
        raise ValueError(f"请把「{value}」改成说明用途的名称")
    return value


def library(row):
    tree = materials.tree_for(row.obj)
    if not tree or row.kind in {"COMP", "FLAT"} or row.native_parts:
        raise ValueError("请选择带 Blender AE 材质的画面图层或调整图层")
    if tree.bl_idname == "ShaderNodeTree":
        if not tree.nodes.get("BA.Surface") or not (tree.nodes.get("BA.Image") or tree.nodes.get("BA.Info")):
            raise ValueError("该层材质主链已改变，请保留手工接线")
    elif not tree.nodes.get("BA.Input") or not tree.nodes.get("BA.Result"):
        raise ValueError("调整图层主链已改变")
    lib = nodes.catalog(tree.bl_idname, "zh_HANS", bpy.context.scene.render.engine)
    return tree, {k: lib[k][1] for k in lib if k in SAFE}


def setting_options(n):
    result = {}
    for key in SETTINGS:
        prop = n.bl_rna.properties.get(key)
        if prop and not prop.is_readonly and prop.type in {"BOOLEAN", "ENUM"}:
            result[key] = [e.identifier for e in prop.enum_items] if prop.type == "ENUM" else [False, True]
    return result


def make_node(tree, spec, lib):
    kind = spec["type"]
    if kind not in lib:
        raise ValueError(f"不支持 {kind}，请用 bae_nodes 查询本层可用节点")
    n = tree.nodes.new(kind)
    settings = spec.get("settings", {})
    options = setting_options(n)
    for key, value in settings.items():
        if value not in options.get(key, ()):
            raise ValueError(f"{kind} 的 {key} 不支持该设置，可用值 {options.get(key, [])}")
    for key in SETTINGS:
        if key in settings:
            setattr(n, key, settings[key])
    return n


def ports(sockets):
    result = []
    for index, socket in enumerate(sockets):
        if not socket.enabled or socket.type == "CUSTOM":
            continue
        item = {"index": index, "name": socket.name, "type": socket.type, "identifier": socket.identifier}
        if not socket.is_output and not socket.is_linked and hasattr(socket, "default_value"):
            value = socket.default_value
            if socket.type in {"VALUE", "INT", "BOOLEAN", "MENU", "STRING"}:
                item["default"] = value
            elif socket.type in {"RGBA", "VECTOR"}:
                item["default"] = list(value)
        result.append(item)
    return result


def describe(row, data):
    owner, lib = library(row)
    if "type" not in data:
        return {"tree": owner.bl_idname, "nodes": lib, "builtins": builtins_for(row)}
    tree = bpy.data.node_groups.new("检查节点插口", owner.bl_idname)
    try:
        n = make_node(tree, data, lib)
        return {
            "type": n.bl_idname,
            "settings": setting_options(n),
            "inputs": ports(n.inputs),
            "outputs": ports(n.outputs),
        }
    finally:
        bpy.data.node_groups.remove(tree)


def builtins_for(row):
    if row.kind == "ADJUST":
        table = {**adjustment.LEGACY, **adjustment.PRESETS}
        kinds = ("BRIGHT", "HUE", "MONO", "INVERT", "BLUR", "GLOW", "BLOOM", "EXPOSURE")
    else:
        table = materials.LIBRARY
        kinds = ("BRIGHT", "HUE", "MONO", "INVERT", "GAMMA", "NOISE", "CLOUD", "FINE", "CHECK")
    return {k: table[k][1] for k in kinds}


def check_chain(row):
    """Do not let automatic stack wiring overwrite a hand-wired material."""
    tree, _ = library(row)
    comp = row.kind == "ADJUST"
    source = (
        tree.nodes.get("BA.Input")
        if comp
        else next(
            (
                tree.nodes[key]
                for key in ("BA.ArtSource", "BA.Edges", "BA.FrameMix", "BA.Image", "BA.Info")
                if key in tree.nodes
            ),
            None,
        )
    )
    targets = [n for n in materials.effects(row.obj) if not n.node_tree.get("bae_mapping")]
    if comp:
        end = tree.nodes["BA.Result"].inputs[7]
    elif "BA.ShadowTint" in tree.nodes:
        end = tree.nodes["BA.ShadowTint"].inputs[1]
    else:
        end = tree.nodes["BA.Surface"].inputs[0]
    output = source.outputs[0] if comp or source.name == "BA.ArtSource" else source.outputs.get("Color")
    for index, port in enumerate([n.inputs[0] for n in targets] + [end]):
        if not port.links or port.links[0].from_socket != output:
            raise ValueError("此图层的主接线已改变，自动添加效果可能覆盖原接线，请在节点编辑器中检查")
        if index < len(targets):
            output = targets[index].outputs[0]


def graph(tree):
    return {
        "nodes": [
            {
                "id": n.name,
                "label": n.label,
                "type": n.bl_idname,
                "settings": {key: getattr(n, key) for key in setting_options(n)},
                "inputs": ports(n.inputs),
                "outputs": ports(n.outputs),
            }
            for n in tree.nodes
        ],
        "links": [
            [link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier]
            for link in tree.links
        ],
    }


def socket(sockets, key, label):
    items = [s for i, s in enumerate(sockets) if s.enabled and (str(i) == key or s.name == key)]
    if len(items) != 1 or items[0].type in {"CUSTOM", "SHADER"}:
        raise ValueError(f"「{label}」插口 {key} 不可用或重名，请按 bae_nodes 给出的序号连接")
    return items[0]


def add_control(tree, spec):
    name = title(spec["name"])
    if name in {"画面", "颜色", "效果不透明度", "效果蒙版"}:
        raise ValueError(f"「{name}」是保留名称，请改用更具体的名称")
    default = spec["default"]
    if isinstance(default, list):
        if len(default) not in {3, 4} or "min" in spec or "max" in spec:
            raise ValueError(f"「{name}」向量用三个数，颜色用四个数，无需 min/max")
        kind = "Color" if len(default) == 4 else "Vector"
        if kind == "Color" and not all(0 <= v <= 1 for v in default):
            raise ValueError("颜色范围为 0 到 1")
    else:
        kind = "Float"
        lo, hi = spec.get("min"), spec.get("max")
        if lo is None or hi is None or not lo <= default <= hi or lo >= hi:
            raise ValueError(f"「{name}」请提供有效的最小值、默认值和最大值")
    port = tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + kind)
    if kind == "Float":
        port.min_value, port.max_value = lo, hi
    port.default_value = default
    if spec.get("description"):
        port.description = spec["description"]


def wire(tree, data, lib):
    src = next(n for n in tree.nodes if n.type == "GROUP_INPUT")
    out = next(n for n in tree.nodes if n.type == "GROUP_OUTPUT")
    src.label, out.label = "原始画面与控件", "效果输出"
    controls = set()
    for spec in data["controls"]:
        if spec["name"] in controls:
            raise ValueError("公开控件名称不能重复")
        add_control(tree, spec)
        controls.add(spec["name"])
    created = {}
    depths = {}
    heights = {}

    def output(ref):
        key, dot, index = ref.partition(".")
        if not dot or key not in created:
            raise ValueError(f"无法连接「{ref}」，请用 前序节点id.输出序号，不允许循环接线")
        return socket(created[key].outputs, index, key), depths[key]

    for spec in data["nodes"]:
        key = spec["id"]
        if key in created or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,35}", key):
            raise ValueError(f"节点标识无效或重复「{key}」")
        n = make_node(tree, spec, lib)
        n.name, n.label = key, title(spec["label"])
        n.width = 190
        used = set()
        depth = 1
        for port, value in spec.get("inputs", {}).items():
            target = socket(n.inputs, port, key)
            if target.identifier in used:
                raise ValueError(f"「{n.label}」的同一输入被指定多次")
            used.add(target.identifier)
            if target.type == "MENU":
                target.default_value = value
            elif isinstance(value, str):
                if value == "$source":
                    source = src.outputs[0]
                elif value.startswith("$") and value[1:] in controls:
                    source = src.outputs[value[1:]]
                else:
                    source, level = output(value)
                    depth = max(depth, level + 1)
                tree.links.new(source, target)
            elif target.type in {"VALUE", "INT", "BOOLEAN", "RGBA", "VECTOR"}:
                target.default_value = value
            else:
                raise ValueError(f"「{n.label}」输入 {port} 不支持该值")
        n.location = (depth * 295, heights.get(depth, 0))
        heights[depth] = n.location.y - 230 - 33 * sum(s.enabled for s in n.inputs)
        created[key], depths[key] = n, depth
    result, level = output(data["output"])
    tree.links.new(result, out.inputs[0])
    src.location, out.location = (0, 0), ((level + 1) * 295, 0)
    for n in tree.nodes:
        n.select = False
        if n not in (src, out) and not any(s.is_linked for s in n.outputs):
            raise ValueError(f"节点「{n.label}」未参与输出")
    for i, port in enumerate(src.outputs[: 1 + len(controls)]):
        if not port.is_linked:
            raise ValueError(f"请将「{port.name if i else '$source 原始画面'}」接入效果")
    if any(
        not link.is_valid or not link.from_socket.enabled or not link.to_socket.enabled for link in tree.links
    ):
        raise ValueError("存在无效接线，请核对插口类型和节点设置")
    materials.seal(tree)


def custom(row, data):
    owner, lib = library(row)
    label = title(data["name"])
    stack = materials.effects(row.obj)
    if any(n.label == label for n in stack):
        raise ValueError("同层已有同名效果，请检查并调整已有控件，或使用新的名称")
    comp = owner.bl_idname == "CompositorNodeTree"
    tree = adjustment.group("CUSTOM") if comp else materials.group("CUSTOM")
    node = None
    try:
        tree.name = label
        wire(tree, data, lib)
        if data.get("validate_only"):
            return {
                "valid": True,
                "name": label,
                "controls": data["controls"],
                "node_count": len(data["nodes"]),
            }
        node = materials.node(owner, "CompositorNodeGroup" if comp else "ShaderNodeGroup", -220)
        node.node_tree = tree
        node.label, node.width = label, 190
        node["bae_fx"], node["kind"] = model.unique(), "CUSTOM"
        materials.rewire(row.obj, stack + [node])
        return node
    except Exception as exc:
        if node is not None:
            owner.nodes.remove(node)
            materials.rewire(row.obj, stack)
        if isinstance(exc, (TypeError, RuntimeError)):
            message = f"节点或插口参数无效，请先通过 bae_nodes 核对类型和维度。{exc}"
            raise ValueError(message) from exc
        raise
    finally:
        if not tree.users:
            bpy.data.node_groups.remove(tree)
