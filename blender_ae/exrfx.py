# SPDX-License-Identifier: GPL-3.0-or-later
"""Auxiliary render passes on an EXR footage layer, never the whole scene."""

import numpy as np

from . import exr, paintdata, references
from .photofx import point, to_uv
from .projector import describe

EXTRACT = "EXR_PASS"
CHANNEL = "EXR_CHANNEL"
CRYPTO = "EXR_CRYPTO"
IDMATTE = "EXR_ID"
IDS = {IDMATTE, "EXR_IDENTIFIER"}
SLOTS = ("红色通道", "绿色通道", "蓝色通道", "Alpha 通道")
PROBE = "拾取位置"


def dtype_keys(kind):
    if kind == EXTRACT:
        return ["3D 通道"]
    if kind == CHANNEL:
        return list(SLOTS)
    if kind == CRYPTO:
        return ["遮罩通道", "选取", "添加到选取", "从选取减去", PROBE]
    if kind in IDS:
        return ["辅助通道"]
    return ["深度通道"]


def selected(index, items):
    items = list(items)
    if not items:
        raise ValueError("EXR 文件没有所需通道")
    return items[min(len(items), max(1, round(index))) - 1]


def matte(book, values, extent):
    layer = selected(values["遮罩通道"], book.crypto)
    layers = sorted(book.crypto[layer])
    manifest = book.ids.get(layer, {})
    picks = [round(values[key]) for key in ("选取", "添加到选取", "从选取减去")]
    labels = [None, *book.labels]
    obj, extra, exclude = [manifest.get(selected(v, labels)) for v in picks]
    h, w = book.shape
    if picks[0] == 1:
        u, v = values[PROBE][:2]
        x, y = int((u / extent[0] + 0.5) * w), int((v / extent[1] + 0.5) * h)
        if 0 <= x < w and 0 <= y < h:
            label = book.groups[layers[0]]["R"]
            obj = int(book.read(label).view(np.uint32)[y, x])
    targets = {obj, extra} - {0, None, exclude}
    result = np.zeros((h, w, 4), np.float32)
    # At a partially covered pixel different IDs share coverage. Keep all
    # rank pairs, including those beyond the frontmost RG sample.
    for i, group in enumerate(layers):
        for label, amount in (("R", "G"), ("B", "A")):
            ids = book.read(book.groups[group][label]).view(np.uint32)
            coverage = book.read(book.groups[group][amount])
            for target in targets:
                result[..., 0] += np.where(ids == target, coverage, 0)
            if not i and label == "R":
                result[..., 1] = (ids & 65535).astype(np.float32) / 65535.0
                result[..., 2] = coverage
        book.cache.clear()
    result[..., 0] = result[..., 0].clip(0, 1)
    result[..., 3] = 1
    picked = next((s for s, ident in manifest.items() if ident == obj), None)
    return result, (picked or (f"0x{obj:08x}" if obj else "未选中"))


def data(book, kind, values, extent):
    if kind == CRYPTO:
        return matte(book, values, extent)
    if kind == EXTRACT:
        name = selected(values["3D 通道"], book.passes)
        return book.pack(exr.rgba(book.groups[name])), name
    if kind == CHANNEL:
        result = np.empty((*book.shape, 4), np.float32)
        for i, key in enumerate(SLOTS):
            index = round(values[key])
            if index <= 3:
                result[..., i] = float(index == 3)
            else:
                result[..., i] = book.read(selected(index - 3, book.channels))
        return result, ""
    is_id = kind in IDS
    name = selected(values["辅助通道" if is_id else "深度通道"], book.mattes if is_id else book.z)
    entry = exr.rgba(book.groups[name])[0]
    result = book.pack((entry, book.coverage, None, None))
    if not book.coverage:
        result[..., 1] = 1
    return result, name


def update(scene, row, fx):
    tree = fx.node_tree
    bank = paintdata.bank(tree)
    controls = paintdata.channels(fx)
    kind = fx["kind"]
    names = dtype_keys(kind)
    if not bank or any(k not in controls for k in names):
        return
    vals = {}
    for name in names:
        raw = paintdata.values(controls[name], scene.frame_current_final)
        vals[name] = raw if name == PROBE else raw[0]
    path = exr.path_of(row.obj)
    token = repr((path, vals))
    if tree.get("bae_data_key") == token and bank.has_data:
        return
    with exr.Book(path) as book:
        encoded, selection = data(book, kind, vals, row.obj["bae_size"])
    np.nan_to_num(encoded, copy=False, posinf=1.0e10, neginf=-1.0e10)
    paintdata.store(bank, encoded, pack=not row.obj.get(exr.SEQUENCE))
    tree["bae_data_key"] = token
    tree["bae_selected"] = selection


def options(g, book):
    def menu(label, items, default=1, require=""):
        if not items:
            raise ValueError(f"该 EXR 没有{require or label}，请在渲染时勾选相应通道")
        return g.option(label, default, tuple(exr.display(x) for x in items))

    if g.kind == EXTRACT:
        menu("3D 通道", book.passes, 1 + book.passes.index(book.z[0]) if book.z else 1)
    elif g.kind == CHANNEL:
        names = list(book.channels)
        labels = ("原始", "零", "一", *(k.replace("|", "｜") for k in names))
        for label, key in zip(SLOTS, book.beauty):
            g.option(label, 4 + names.index(key) if key else 1, labels)
    elif g.kind in IDS:
        default = next(
            (i + 1 for i, k in enumerate(book.mattes) if exr.NAMES.get(exr.suffix(k)) == "物体 ID"), 1
        )
        menu("辅助通道", book.mattes, default, "物体或材质 ID")
    elif g.kind == CRYPTO:
        menu("遮罩通道", book.crypto, require="Cryptomatte")
        items = [k.replace("|", "｜") for k in book.labels]
        g.option("选取", 1, ("从画面拾取", *items))
        point(g, PROBE)
        if items:
            g.option("添加到选取", 1, ("无", *items))
            g.option("从选取减去", 1, ("无", *items))
        else:
            g.option("添加到选取", 1, ("无",))
            g.option("从选取减去", 1, ("无",))
    else:
        menu("深度通道", book.z)


def extract(g, bank, rgba):
    rgb, alpha = rgba
    black = g.parameter("黑点", 0, -1e8, 1e8)
    white = g.parameter("白点", 1, -1e8, 1e8)
    if g.kind == EXTRACT:
        anti = g.checkbox("抗锯齿")
        around = paintdata.read(g, bank, g.uv)
        rgb = g.mix(anti, rgb, around)
    rgb = g.scale(g.vec("SUBTRACT", rgb, g.combine(black, black, black)), g.div(1, g.minus(white, black)))
    if g.kind == CHANNEL:
        source = (*g.parts(g.color), g.opacity)
        dest = (*g.parts(rgb), alpha)
        r, gc, b, a = [
            g.choose(g.test(g.start.outputs[key], 1), target, origin)
            for origin, target, key in zip(source, dest, SLOTS)
        ]
        rgb = g.combine(r, gc, b)
        g.opacity = g.clip(a)
        unmult = g.checkbox("消除预乘")
        return g.scale(rgb, g.choose(unmult, 1, g.div(1, g.maximum(0.00001, a))))
    invert = g.checkbox("反转深度图")
    clamp = g.checkbox("限制输出", True)
    g.opacity = 1.0
    value = g.mix(invert, rgb, g.vec("SUBTRACT", (1.0, 1.0, 1.0), rgb))
    return g.mix(clamp, value, g.vec("MINIMUM", (1, 1, 1), g.vec("MAXIMUM", (0, 0, 0), value)))


def identify(g, bank, src):
    number, coverage, weight = g.parts(src)
    if g.kind == CRYPTO:
        display = g.option("查看", 1, ("合成", "遮罩", "彩色预览"))
        keep = number
        identifier = coverage
    else:
        use_point = g.checkbox("从画面拾取")
        center = point(g, PROBE)
        wanted = g.parameter("选择 ID", 1, 0, 16777215)
        point_id = g.parts(paintdata.read(g, bank, to_uv(g, center), "Closest"))[0]
        rule = g.choose(use_point, g.op("ROUND", wanted), point_id)
        identifier = number
        keep = g.test(number, rule)
        if g.kind == IDMATTE:
            enabled = g.checkbox("使用覆盖率", True)
            radius = g.parameter("羽化", 0, 0, 500)
            fades = []
            for dx, dy in (
                (-1, 0),
                (1, 0),
                (0, -1),
                (0, 1),
                (-0.65, -0.65),
                (0.65, 0.65),
                (-0.65, 0.65),
                (0.65, -0.65),
            ):
                coord = g.offset(g.mul(dx, radius), g.mul(dy, radius))
                sample = g.parts(paintdata.read(g, bank, coord, "Closest"))[0]
                fades.append(g.test(sample, rule))
            smooth = keep
            for f in fades:
                smooth = g.add(smooth, f)
            keep = g.mul(g.mul(smooth, 1 / 9), g.choose(enabled, 1, coverage))
            display = 1
        else:
            display = g.option("查看", 3, ("Alpha 遮罩", "亮度遮罩", "颜色", "原始值"))
    invert = g.checkbox("反转")
    mask = g.choose(invert, keep, g.inv(keep))
    if g.kind == IDMATTE:
        g.opacity = g.mul(g.opacity, mask)
        return g.color
    selected = g.test(display, 1)
    ids = g.white(g.combine(identifier, 2, 3), 0, True)
    ids = g.mix(g.test(identifier, 0) if g.kind != CRYPTO else g.test(weight, 0), ids, (0, 0, 0))
    result = g.mix(g.test(display, 3), mask, ids)
    if g.kind != CRYPTO:
        result = g.mix(g.test(display, 4), result, g.div(number, 255))
    g.opacity = g.choose(selected, 1, g.mul(g.opacity, mask))
    return g.mix(selected, result, g.color)


def depth(g, z):
    if g.kind == "EXR_MATTE":
        plane = g.parameter("深度", 10, -1e8, 1e8)
        feather = g.parameter("羽化", 0, 0, 1e8)
        invert = g.checkbox("反转")
        mask = g.choose(
            g.op("GREATER_THAN", feather, 0),
            g.inv(g.op("LESS_THAN", z, plane)),
            g.feather(z, plane, feather),
        )
        g.opacity = g.mul(g.opacity, g.choose(invert, mask, g.inv(mask)))
        describe(g, ("深度", "羽化"), "m")
        return g.color
    if g.kind == "EXR_DOF":
        focus = g.parameter("焦平面", 10, -1e8, 1e8)
        maximum = g.parameter("最大半径", 8, 0, 500)
        bias = g.parameter("焦点偏差", 1, 0, 100)
        defocus = g.div(g.abs(g.minus(z, focus)), g.maximum(1, g.abs(focus)))
        radius = g.mul(maximum, g.clip(g.mul(defocus, bias)))
        describe(g, "焦平面", "m")
        describe(g, "最大半径", "px")
        color, g.opacity = g.gaussian(radius, radius, 1)
        return color
    a = g.parameter("雾起始深度", 0, -1e8, 1e8)
    b = g.parameter("雾结束深度", 20, -1e8, 1e8)
    fog = g.parameter("雾颜色", (0.7, 0.8, 0.93))
    amount = g.mul(g.parameter("散射密度", 100, 0, 1000), 0.01)
    back = g.checkbox("雾化背景", True)
    ref, alpha = references.reference(g, "渐变图层", optional=True)
    power = g.mul(g.parameter("图层影响", 100, 0, 100), 0.01)
    scale = g.choose(g.mul(alpha, power), 1, g.make("RGBToBW", ref).outputs[0])
    distance = g.clip(g.div(g.minus(z, a), g.minus(b, a)))
    mix = g.inv(g.pow(g.inv(distance), g.maximum(0.00001, g.mul(amount, scale))))
    mix = g.mul(mix, g.op("GREATER_THAN", g.mul(amount, scale), 0))
    describe(g, ("雾起始深度", "雾结束深度"), "m")
    describe(g, ("散射密度", "图层影响"), "%")
    mix = g.choose(g.opacity, back, mix)
    g.opacity = g.maximum(g.opacity, back)
    return g.mix(mix, g.color, fog)


def build(g):
    with exr.Book(exr.path_of(g.obj)) as book:
        options(g, book)
    g.t["bae_local_data"] = "EXR"
    bank = paintdata.texture("EXR · " + g.t.name, 1, 1)
    if hasattr(bank, "use_half_precision"):
        bank.use_half_precision = False
    rgba = paintdata.read(g, bank, g.uv, "Closest")
    if g.kind in {EXTRACT, CHANNEL}:
        return extract(g, bank, (rgba, rgba.node.outputs[1]))
    if g.kind in IDS or g.kind == CRYPTO:
        return identify(g, bank, rgba)
    return depth(g, g.parts(rgba)[0])
