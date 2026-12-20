# SPDX-License-Identifier: GPL-3.0-or-later
"""Local effect opacity and mask references for layer and adjustment effects."""

from . import animation, deform, materials

AMOUNT = "效果不透明度"
COVERAGE = "效果蒙版"
HEADING = "合成选项"
REFS = "bae_mask_refs"
PREFIX = "局部蒙版 · "
LAYER_MASK = "BA.MappedMask"


def output(fx):
    return PREFIX + fx["bae_fx"]


def refs(fx):
    return tuple(int(i) for i in fx.get(REFS, "").split(",") if i)


def supported(fx):
    return bool(fx and fx.node_tree and fx.node_tree.bl_idname in {"ShaderNodeTree", "CompositorNodeTree"})


def active(fx):
    return bool(
        supported(fx)
        and fx.node_tree.get("bae_compose")
        and fx.inputs.get(AMOUNT)
        and fx.inputs.get(COVERAGE)
    )


def channel(fx):
    if active(fx):
        return "fx:" + fx["bae_fx"] + ":weight", animation.Channel(
            fx.inputs[AMOUNT],
            "default_value",
            AMOUNT,
            step=0.5,
            unit="%",
            lower=0,
            upper=100,
            section=HEADING,
        )


def prepare(fx):
    """Add only on first use. Original sockets, animation and editable node
    locations are preserved. Mix straight colors with alpha-weighted factors."""
    from .shaderfx import Shader

    if active(fx):
        return
    if not supported(fx):
        raise ValueError("当前效果没有可单独合成的图像输出")
    if fx.inputs.get(AMOUNT) or fx.inputs.get(COVERAGE):
        raise ValueError("请先将自定义节点组里同名的效果不透明度或效果蒙版输入改名")
    t = fx.node_tree
    start = next((n for n in t.nodes if n.bl_idname == "NodeGroupInput"), None)
    end = next((n for n in t.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output), None)
    if not start or not end or not end.inputs[0].links:
        raise ValueError("请先连接效果的输入与输出")
    compositor = t.bl_idname == "CompositorNodeTree"
    alpha = not compositor and bool(t.get("bae_alpha"))
    if alpha and not end.inputs[1].links:
        raise ValueError("请先连接效果的透明度输出")
    edited = materials.edited(fx)
    for label, limit in ((AMOUNT, 100.0), (COVERAGE, 1.0)):
        port = deform.new_socket(t, label)
        port.min_value, port.max_value, port.default_value = 0.0, limit, limit
        port.hide_value = True
        fx.inputs[label].default_value = limit
    g = Shader.__new__(Shader)
    deform.Graph.__init__(g, t)
    old = set(t.nodes)
    source = start.outputs[0]
    result = end.inputs[0].links[0].from_socket
    amount = g.mul(g.mul(start.outputs[AMOUNT], 0.01), start.outputs[COVERAGE])
    if compositor:
        # The compositor receives premultiplied RGBA. Interpolate all four
        # channels, including the new alpha from a key or other matte effect.
        blend = materials.node(t, "ShaderNodeMix", 0)
        blend.data_type = "RGBA"
        for dst, value in ((0, amount), (6, source), (7, result)):
            g.wire(value, blend.inputs[dst])
        result = blend.outputs[2]
    elif t.get("bae_mapping"):
        result = g.vec("ADD", source, g.vec("SCALE", g.vec("SUBTRACT", result, source), amount))
    else:
        if alpha:
            a = start.outputs[1]
            b = end.inputs[1].links[0].from_socket
            weight = g.mul(amount, b)
            combined = g.add(g.mul(g.inv(amount), a), weight)
            g.wire(combined, end.inputs[1])
            amount = g.div(weight, combined)
        result = g.mix(amount, source, result)
    g.wire(result, end.inputs[0])
    # Keep the extra controls grouped on the output side of an edited graph.
    x, y = end.location[:]
    block = materials.node(t, "NodeFrame", x + 20, y)
    block.label = HEADING
    fresh = [n for n in t.nodes if n not in old and n != block]
    for i, n in enumerate(fresh):
        n.parent = block
        n.location = (170 * (i % 4), -100 * (i // 4))
        n.hide = True
    end.location.x = x + 170 * min(4, len(fresh)) + 90
    t["bae_compose"] = True
    if not edited:
        materials.seal(t)


def prune(obj, valid):
    """Keep the same IDs after a middle mask is deleted or more get added."""
    found = {}
    for fx in materials.effects(obj):
        old = refs(fx)
        keep = tuple(i for i in valid if i in old)
        if old != keep:
            fx[REFS] = ",".join(map(str, keep))
        if keep and active(fx):
            found[output(fx)] = keep
    return found


def set_masks(obj, fx, ids):
    from . import paths

    mask = deform.mask_node(obj)
    if not mask:
        raise ValueError("请先在当前图层上绘制闭合蒙版")
    valid = tuple(i for i in paths.indices(mask) if paths.is_closed(mask, i))
    if any(i not in valid for i in ids):
        raise ValueError("请选择当前图层上的闭合蒙版")
    paths.migrate(obj, mask, False)
    prepare(fx)
    fx[REFS] = ",".join(str(i) for i in valid if i in ids)
    paths.rebuild(obj, mask)


def connect(tree, node, mask, source=None):
    if not active(node):
        return
    socket = node.inputs.get(COVERAGE)
    if socket is None:
        return
    key = output(source if source is not None else node)
    if mask and mask.outputs.get(key):
        tree.links.new(mask.outputs[key], socket)
    else:
        for link in list(socket.links):
            tree.links.remove(link)
        socket.default_value = 1.0


def mapped(tree, mask, stack, coord, original):
    """Avoid a dependency cycle when a coordinate distortion has a mask.
    Evaluate the effect mask in output space, and read the general layer
    masks at the resulting warped UV, sharing every animated control."""
    from . import distortions, sampling

    old = tree.nodes.get(LAYER_MASK)
    separate = mask and any(refs(f) and f.node_tree.get("bae_mapping") for f in stack)
    if old and not separate:
        tree.nodes.remove(old)
        old = None
    if not mask:
        return None
    socket = distortions.expose(mask)
    if socket is not None:
        tree.links.new(original if separate else coord, socket)
    mixed = mask
    if separate:
        mixed = old or materials.node(tree, "ShaderNodeGroup", -50, -680, "MappedMask")
        mixed.node_tree = mask.node_tree
        for i, s in enumerate(mask.inputs):
            if s.name == "效果坐标":
                tree.links.new(coord, mixed.inputs[i])
            elif hasattr(s, "default_value"):
                param = sampling.connect_parameter(mask, s)
                if param:
                    tree.links.new(param, mixed.inputs[i])
    if prod := tree.nodes.get("BA.MaskBlend"):
        tree.links.new(mixed.outputs[0], prod.inputs[1])
    return mixed


def toggle(ctx, r, fx, index=None):
    from . import paths

    if r.locked:
        raise ValueError("请先解锁图层")
    mask = deform.mask_node(r.obj)
    ids = tuple(i for i in paths.indices(mask) if paths.is_closed(mask, i))
    active_ids = refs(fx)
    if index is None:
        if not ids:
            raise ValueError("请先用钢笔在当前图层绘制闭合蒙版")

        def draw(menu, context):
            for i in ids:
                btn = menu.layout.operator(
                    "bae.action",
                    text=paths.title(i),
                    icon="CHECKBOX_HLT" if i in active_ids else "CHECKBOX_DEHLT",
                )
                btn.action, btn.uid, btn.option = "mask_ref", fx["bae_fx"], str(i)

        ctx.window_manager.popup_menu(draw, title="选择蒙版引用")
        return False
    set_masks(r.obj, fx, set(active_ids) ^ {int(index)})
    return True


def panel(c, row, fx, y, w, folded):
    from . import canvas as ui
    from . import paths

    uid = fx["bae_fx"]
    key = "params:" + uid + ":" + HEADING
    if not active(fx):
        if c.top - 4 <= y <= c.bottom - 8:
            c.arrow(22, y + 10, False)
            c.label(34, y + 10, HEADING, ui.TEXT, 10, w - 44)
            c.hit(11, y, w - 21, 20, "compose", uid)
        return y + 20
    if key not in folded:
        return y
    if row.kind not in deform.SUPPORTED | {"ADJUST"}:
        return y
    if c.top - 4 <= y <= c.bottom - 8:
        c.label(29, y + 10, "蒙版引用", ui.DIM, 9.9, w - 60)
        c.iconbtn(w - 35, y, 20, 20, "ADD", "mask_ref", uid, col=ui.TEXT, size=13)
        c.hit(24, y, w - 66, 20, "mask_ref", uid)
    y += 20
    for i in refs(fx):
        if c.top - 4 <= y <= c.bottom - 8:
            c.label(47, y + 10, paths.title(i), ui.BLUE, 10, w - 90)
            c.hit(32, y, w - 73, 20, "mask_ref", uid)
            c.iconbtn(w - 35, y, 20, 20, "REMOVE", "mask_ref", uid, str(i), col=ui.DIM, size=13)
        y += 20
    return y
