# SPDX-License-Identifier: GPL-3.0-or-later
"""Water, terrain and caustic controls on ordinary layer effects."""

from . import channels, paintdata, photofx, references
from .projector import describe
from .timefx import integer


def wave_world(g):
    if not g.obj.get("bae_size"):
        raise ValueError("波形环境需要平面图层，请选择纯色、图片或视频")
    p = g.parameter
    view = g.option("视图", 1, ("高度图", "线框预览"))
    p("水平旋转", 20, -3600, 3600)
    p("垂直旋转", 55, 0, 90)
    p("垂直比例", 100, 1, 400)
    describe(g, ("水平旋转", "垂直旋转"), "°", "线框")
    describe(g, "垂直比例", "%", "线框")
    brightness = p("亮度", 0, -200, 200)
    contrast = p("对比度", 100, 0, 2000)
    gamma = p("伽马校正", 1, 0.05, 20)
    dry = g.option("干燥区域", 1, ("透明", "黑色", "白色", "地面"))
    clear = channels.opacity(g, "水体透明度", 0)
    describe(g, ("亮度", "对比度", "水体透明度"), "%", "高度图")
    describe(g, ("伽马校正", "干燥区域"), section="高度图")
    integer(g, "网格分辨率", 128, 24, 384)
    g.checkbox("随渲染分辨率降低网格", False)
    p("波速", 24, 0.01, 100)
    p("阻尼", 10, 0, 150)
    g.checkbox("反射边缘", True)
    p("预卷时间", 0, 0, 12)
    describe(g, ("网格分辨率", "随渲染分辨率降低网格", "阻尼", "反射边缘"), section="模拟")
    describe(g, "波速", "%/s", "模拟")
    describe(g, "预卷时间", "s", "模拟")
    # This source is read by the solver, not sampled from the active frame.
    g.t[references.SLOTS] = "地面图层"
    g.t["bae_optional_0"] = True
    g.t["bae_pixels_0"] = True
    p("陡峭度", 100, 0, 2000)
    p("地面高度", 50, 0, 100)
    p("波浪强度", 100, 0, 2000)
    describe(g, ("陡峭度", "地面高度", "波浪强度"), "%", "地面")
    w, h = g.extent
    for i in (1, 2):
        group = f"波源 {i}"
        g.option(f"类型 {i}", 2 if i == 1 else 1, ("无", "环形", "直线"))
        photofx.point(g, f"位置 {i}", 0.0 if i == 1 else -0.25 * w, 0.0)
        p(f"高度或长度 {i}", 0.07 * h if i == 1 else 0.5 * h, 0, 100)
        p(f"宽度 {i}", 0.07 * h, 0, 100)
        p(f"角度 {i}", 0, -36000, 36000)
        p(f"振幅 {i}", 80, -1000, 1000)
        p(f"频率 {i}", 2.75, 0, 120)
        p(f"相位 {i}", 0, -36000, 36000)
        describe(g, f"类型 {i}", section=group)
        describe(g, (f"位置 {i}", f"高度或长度 {i}", f"宽度 {i}"), "m", group)
        describe(g, (f"角度 {i}", f"相位 {i}"), "°", group)
        describe(g, f"振幅 {i}", "%", group)
        describe(g, f"频率 {i}", "Hz", group)
    g.t["bae_local_data"] = "WAVES"
    data = paintdata.texture("波形环境 · 波高", 8, 8)
    sample = paintdata.read(g, data, g.uv, "Cubic")
    level, depth, terrain = g.parts(sample)
    gray = g.clip(g.add(0.5, g.mul(0.01, g.add(brightness, g.mul(contrast, g.minus(level, 0.5))))))
    gray = g.pow(gray, g.div(1, gamma))
    wet = g.feather(depth, 0.025, 0.05)
    land = channels.pick(g, dry, (0.0, 0.0, 1.0, terrain))
    alpha = g.choose(wet, g.inv(g.test(dry, 1)), g.inv(g.mul(clear, g.inv(g.clip(depth)))))
    wire = g.test(view, 2)
    g.opacity = g.choose(wire, alpha, 1.0)
    return g.mix(wire, channels.rgb(g, g.choose(wet, land, gray)), sample)


def tile(g, uv, scale, mode):
    centered = g.vec("SUBTRACT", uv, (0.5, 0.5, 0))
    once = g.vec("ADD", (0.5, 0.5, 0), g.scale(centered, g.div(1, scale)))
    repeated = g.vec("FRACTION", once)
    mirror = g.vec("FRACTION", g.scale(once, 0.5))
    mirror = g.vec(
        "SUBTRACT", (1, 1, 0), g.vec("ABSOLUTE", g.vec("SUBTRACT", g.scale(mirror, 2), (1, 1, 0)))
    )
    from .projector import vector_mix

    return vector_mix(g, g.test(mode, 3), vector_mix(g, g.test(mode, 2), once, repeated), mirror)


def caustics(g):
    """Refract the bottom through a height field and focus incident light."""
    from . import perspective
    from .references import reference

    p = g.parameter

    def source(name):
        scale = g.mul(0.01, p(name + "缩放", 100, 1, 10000))
        mode = g.option(name + "重复模式", 3, ("一次", "平铺", "镜像"))
        fit = g.option(name + "大小不符时", 1, ("拉伸以适合", "居中"))
        describe(g, name + "缩放", "%", name)
        describe(g, (name + "重复模式", name + "大小不符时"), section=name)
        return scale, mode, g.test(fit, 1)

    bottom, b_mode, b_fit = source("底部")
    blur = p("底部模糊", 0, 0, 500)
    wave = p("波高", 14, -1000, 1000)
    smooth = p("平滑度", 1, 0, 500)
    depth = p("水深", 0.23 * g.size[1], 0, 5000)
    index = p("折射率", 1.2, 1, 10)
    surface = p("水面颜色", (0.09, 0.38, 0.54))
    opacity = channels.opacity(g, "水面不透明度", 12)
    power = g.mul(0.01, p("焦散强度", 80, 0, 2000))
    describe(g, "底部模糊", "px", "底部")
    describe(g, ("水深", "波高", "平滑度"), "px", "水面")
    describe(g, ("折射率", "水面颜色"), section="水面")
    describe(g, ("水面不透明度", "焦散强度"), "%", "水面")
    sky, s_mode, s_fit = source("天空")
    sky_level = channels.opacity(g, "天空强度", 50)
    convergence = g.mul(0.01, p("会聚", 25, -2000, 2000))
    describe(g, ("天空强度", "会聚"), "%", "天空")

    # A Sobel gradient and the three second derivatives use the same samples.
    # Smooth first, then differentiate, so flat regions stay flat at all depths.
    h = g.add(1.0, smooth)
    height = {}
    for x in (-1, 0, 1):
        for y in (-1, 0, 1):
            pos = g.offset(g.mul(h, x), g.mul(h, y))
            pos = g.vec("MINIMUM", g.vec("MAXIMUM", pos, (0, 0, 0)), (1, 1, 0))
            c, _ = reference(g, "水面", pos)
            height[x, y] = channels.gray(g, c)

    def strip(a, b, c):
        return g.mul(0.25, g.add(g.add(a, c), g.mul(2, b)))

    def derivative(a, b, c):
        slope = g.mul(g.div(g.minus(c, a), g.mul(2, h)), wave)
        curvature = g.mul(g.div(g.minus(g.add(a, c), g.mul(2, b)), g.mul(h, h)), wave)
        return slope, curvature

    x, xx = derivative(*(strip(height[i, -1], height[i, 0], height[i, 1]) for i in (-1, 0, 1)))
    y, yy = derivative(*(strip(height[-1, i], height[0, i], height[1, i]) for i in (-1, 0, 1)))
    cross = g.minus(g.add(height[1, 1], height[-1, -1]), g.add(height[-1, 1], height[1, -1]))
    xy = g.mul(g.div(cross, g.mul(4.0, g.mul(h, h))), wave)
    normal = g.vec("NORMALIZE", g.combine(g.mul(-1, x), g.mul(-1, y), 1))
    _, _, nz = g.parts(normal)
    # Snell's law for a downward incident ray. Index one gives the exact
    # unwarped bottom, even for a nonzero surface gradient.
    eta = g.div(1, index)
    ct = g.op("SQRT", g.maximum(0, g.inv(g.mul(g.mul(eta, eta), g.inv(g.mul(nz, nz))))))
    k = g.minus(ct, g.mul(eta, nz))
    distance = g.div(g.mul(depth, k), g.maximum(0.0001, g.add(eta, g.mul(k, nz))))
    lens = g.mul(distance, nz)
    shift = g.scale(g.combine(x, y), lens)
    uv = g.vec("ADD", g.uv, g.vec("MULTIPLY", shift, g.texel))
    # Local change of area approximates convergence of neighbouring rays.
    dx = g.add(1, g.mul(lens, xx))
    dy = g.add(1, g.mul(lens, yy))
    dxy = g.mul(lens, xy)
    jac = g.abs(g.minus(g.mul(dx, dy), g.mul(dxy, dxy)))
    focus = g.div(1, g.maximum(0.18, jac))
    energy = g.maximum(0, g.choose(power, 1, focus))
    softness = g.mul(blur, g.clip(g.mul(4 / g.size[1], depth)))
    color = (0, 0, 0)
    for i, j, w in ((0, 0, 0.4), (1, 0, 0.15), (-1, 0, 0.15), (0, 1, 0.15), (0, -1, 0.15)):
        delta = g.vec("MULTIPLY", g.scale((i, j, 0), softness), g.texel)
        q = tile(g, g.vec("ADD", uv, delta), bottom, b_mode)
        tone, _ = reference(g, "底部", q, b_fit)
        color = g.vec("ADD", color, g.scale(tone, w))
    color = g.scale(color, energy)
    # The local mask and alpha do not define the water surface.
    g.opacity = 1.0
    sky_uv = g.vec("ADD", g.uv, g.scale(normal, g.mul(g.mul(2.0, nz), convergence)))
    sky_uv = tile(g, sky_uv, sky, s_mode)
    above, exists = reference(g, "天空", sky_uv, s_fit, optional=True)
    lit = perspective.shade(g, surface, normal, True)
    coating = g.mix(g.mul(g.clip(exists), sky_level), lit, above)
    return g.mix(opacity, color, coating)


def build(g):
    if g.kind == "CAUSTICS":
        return caustics(g)
    return wave_world(g)
