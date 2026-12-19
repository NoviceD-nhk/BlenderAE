# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-local weather fields. Coordinates and motion are in source pixels."""

from math import pi, tau

from . import channels, photofx
from .effect_time import seconds
from .kernel import Kernel
from .projector import centered, combine_over, describe, inside, vector_mix


def coverage(g, dist, radius, edge=1):
    # Thin drops should fade continuously as they get subpixel, even on a
    # downscaled composition, and disappear completely at size zero.
    return g.mul(g.clip(g.mul(radius, 2)), g.inv(g.feather(dist, radius, edge)))


def cell(g, xy, seed):
    """Nearest random point, stable ID and signed offset in a translating field."""
    v = g.make("TexVoronoi")
    v.voronoi_dimensions = "2D"
    v.feature = "F1"
    v.distance = "EUCLIDEAN"
    v.inputs["Scale"].default_value = 1.0
    v.inputs["Randomness"].default_value = 1.0
    v.inputs["Detail"].default_value = 0.0
    q = g.vec("ADD", xy, g.combine(g.mul(seed, 2.731), g.mul(seed, -4.923), 0))
    g.wire(q, v.inputs["Vector"])
    offset = g.vec("SUBTRACT", q, v.outputs["Position"])
    return offset, g.parts(v.outputs["Color"]), v.outputs["Distance"]


def fraction(g, label, value):
    x = channels.opacity(g, label, value)
    describe(g, label, "%")
    return x


def plane_kernel(parent, snow, inputs):
    g = Kernel(parent, "雪花景深" if snow else "雨滴景深", inputs)
    x, y, _ = g.parts(g["坐标"])
    h = g.size[1]
    depth, z, i = g["景深"], g["距离"], g["编号"]
    speed, speed_var, wind, wind_var = g["速度"], g["速度变化"], g["风力"], g["风力变化"]
    spread, now, seed, pitch = g["扩散"], g["时间"], g["种子"], g["间距"]
    radius, size_var = g["半径"], g["大小变化"]
    if snow:
        wobble, wobble_var, freq, freq_var = g["摆动"], g["幅度变化"], g["频率"], g["频率变化"]
        random_motion, flat = g["随机摆动"], g["扁平度"]
    else:
        style = g["外观"]
    zoom = g.div(1, g.add(1, g.mul(depth, g.mul(z, 1 / h))))
    vy = g.mul(speed, g.mul(zoom, g.add(1, g.mul(speed_var, g.sine(g.add(2, g.mul(i, 5.2)))))))
    drift = g.add(
        g.mul(wind, g.add(1, g.mul(wind_var, g.sine(g.mul(i, 3.8))))),
        g.mul(spread, g.op("COSINE", g.mul(i, 14.32))),
    )
    vx = g.mul(drift, zoom)
    xx = g.minus(x, g.mul(vx, now))
    yy = g.add(y, g.mul(vy, now))
    if snow:
        phase = g.add(
            g.mul(g.mul(freq, tau), g.mul(now, g.add(1, g.mul(freq_var, g.op("COSINE", g.mul(i, 4.4)))))),
            g.mul(i, 3.57),
        )
        # Translate the entire field before the nearest-seed lookup. This
        # avoids jumping particles whenever the playback direction changes.
        osc = g.sine(phase)
        noise = g.sine(g.add(g.mul(phase, 1.775), g.mul(yy, 3 / h)))
        oscillation = g.choose(random_motion, osc, g.add(g.mul(0.65, osc), g.mul(0.35, noise)))
        amount = g.mul(zoom, g.mul(wobble, g.add(1, g.mul(wobble_var, g.sine(g.mul(2, i))))))
        xx = g.minus(xx, g.mul(oscillation, amount))
        point = g.scale(g.combine(xx, yy, 0), g.div(1, pitch))
    else:
        # Express rain in a frame aligned with its velocity. The swept
        # segment at a 180 degree shutter is half a frame's displacement.
        velocity = g.radius(vx, vy)
        theta = g.op("ARCTAN2", vx, vy)
        sine, cosine = g.sine(theta), g.op("COSINE", theta)
        u = g.add(g.mul(xx, cosine), g.mul(yy, sine))
        v = g.minus(g.mul(yy, cosine), g.mul(xx, sine))
        trail = g.mul(velocity, 0.25 / g.fps)
        stretch = g.add(1.0, g.div(trail, g.maximum(g.mul(zoom, radius), 0.35)))
        spacing = g.op("SQRT", g.minimum(stretch, 64))
        point = g.scale(g.combine(g.mul(u, spacing), g.div(v, spacing), 0), g.div(1, pitch))
    delta, (a, b, c), _ = cell(g, point, g.add(g.mul(i, 21.19), seed))
    u, v, _ = g.parts(g.scale(delta, pitch))
    r = g.mul(g.mul(radius, zoom), g.add(1, g.mul(size_var, g.minus(g.mul(2.0, a), 1))))
    if snow:
        spin = g.add(g.mul(b, tau), g.mul(phase, g.add(0.3, c)))
        thin = g.maximum(0.065, g.choose(flat, 1, g.abs(g.op("COSINE", spin))))
        u = g.div(u, thin)
        d = g.radius(u, v)
        mask = coverage(g, d, r, g.maximum(0.9, g.mul(0.5, r)))
    else:
        u = g.div(u, spacing)
        v = g.mul(v, spacing)
        segment = g.maximum(0, g.minus(g.abs(v), trail))
        d = g.radius(u, segment)
        mask = coverage(g, d, r)
        refraction = g.add(0.38, g.mul(0.62, g.clip(g.div(d, g.maximum(0.02, r)))))
        mask = g.mul(mask, g.choose(g.test(style, 1), 1, refraction))
    n = g.combine(g.minus(g.mul(b, 2), 1), g.minus(g.mul(c, 2), 1), 0)
    g.returns(覆盖=mask, 法线=n, 亮度=g.add(0.76, g.mul(0.24, c)))
    return g


def weather(g):
    p = g.parameter
    snow = g.kind == "SNOWFALL"
    w, h = g.size
    now = seconds(g)
    density = p(
        "雪花数量" if snow else "雨滴数量", max(55, round(w * h / (1500 if snow else 350))), 0, 2000000
    )
    radius = g.mul(0.5, p("大小", 4 if snow else 1.8, 0, 1000))
    size_var = fraction(g, "大小变化", 67) if snow else 0.25
    depth = p("场景深度", h * 1.3, 0, 100000)
    speed = p("速度", h * (0.16 if snow else 1.06), -30000, 30000)
    speed_var = fraction(g, "速度变化", 30) if snow else 0.14
    wind = p("风力", 0, -30000, 30000)
    wind_var = fraction(g, "风力变化", 26)
    spread = p("扩散", 0.035 * h, 0, 10000)
    if snow:
        wobble = p("摆动幅度", h * 0.021, 0, 5000)
        wobble_var = fraction(g, "幅度变化", 60)
        freq = p("摆动频率", 0.7, 0, 500)
        freq_var = fraction(g, "频率变化", 50)
        random_motion = g.checkbox("随机摆动", True)
        flat = fraction(g, "扁平度", 58)
        describe(g, ("摆动幅度", "幅度变化", "摆动频率", "频率变化", "随机摆动", "扁平度"), section="摆动")
    tint = p("雪花颜色" if snow else "雨滴颜色", (1.0, 1.0, 1.0) if snow else (0.81, 0.9, 1.0))
    opacity = fraction(g, "不透明度", 85 if snow else 58)
    light = fraction(g, "影响", 18 if snow else 35)
    dx = p("扩展宽度", 40, 0, 5000)
    dy = p("扩展高度", 65, 0, 5000)
    blend = g.option("传递模式", 1, ("合成", "变亮"))
    original = g.checkbox("与原始图像合成", True)
    if not snow:
        style = g.option("外观", 1, ("折射", "柔和实心"))
    offset = photofx.point(g, "偏移")
    ground = fraction(g, "地面高度", 0)
    embed = fraction(g, "嵌入深度", 100)
    seed = p("随机种子", 3, 0, 65535)
    describe(g, ("大小", "场景深度", "扩展宽度", "扩展高度", "摆动幅度"), "px")
    describe(g, ("速度", "风力", "扩散"), "px/s")
    describe(g, ("影响", "扩展宽度", "扩展高度"), section="背景照明" if snow else "背景反射")
    describe(g, ("偏移", "地面高度", "嵌入深度", "随机种子", "外观"), section="其他选项")
    origin = g.vec("MULTIPLY", offset, (w / g.extent[0], h / g.extent[1], 0.0))
    coordinates = g.vec("SUBTRACT", centered(g), origin)
    planes = 6
    pitch = g.op("SQRT", g.div(planes * w * h, g.maximum(density, 1)))
    lit = g.mul(g.op("GREATER_THAN", density, 0), g.feather(g.xy[1], ground, 1 / h))
    alpha = 0.0
    normal = (0.0, 0.0, 0.0)
    inputs = dict(
        编号=0.0,
        距离=0.0,
        坐标=coordinates,
        时间=now,
        间距=pitch,
        半径=radius,
        大小变化=size_var,
        景深=depth,
        速度=speed,
        速度变化=speed_var,
        风力=wind,
        风力变化=wind_var,
        扩散=spread,
        种子=seed,
    )
    if snow:
        inputs.update(
            摆动=wobble,
            幅度变化=wobble_var,
            频率=freq,
            频率变化=freq_var,
            随机摆动=random_motion,
            扁平度=flat,
        )
    else:
        inputs["外观"] = style
    sheet = plane_kernel(g, snow, inputs)
    for i in range(planes):
        # Near and far sheets have different parallax, size and velocity.
        z = (planes - i - 0.5) / planes
        mask, n, bright = sheet.call(f"第 {planes - i} 层", 编号=i, 距离=z)
        behind = g.mul(g.op("LESS_THAN", embed, z), original)
        visible = g.inv(g.mul(behind, g.opacity))
        af = g.mul(g.mul(g.mul(mask, visible), opacity), bright)
        normal = vector_mix(g, mask, normal, n)
        alpha = g.add(alpha, g.mul(af, g.inv(alpha)))
    alpha = g.mul(alpha, lit)
    uv = g.vec("ADD", g.uv, g.vec("MULTIPLY", normal, g.combine(g.div(dx, w), g.div(dy, h), 0)))
    bg, _ = g.sample(uv, 1)
    ink = g.mix(light, tint, bg)
    ink = g.mix(g.mul(original, g.test(blend, 2)), ink, g.color, "LIGHTEN")
    color, g.opacity = combine_over(g, ink, alpha, g.color, g.mul(original, g.opacity))
    return color


def bubbles(g):
    p = g.parameter
    w, h = g.size
    count = p("气泡数量", max(32, round(w * h / 3500)), 0, 200000)
    speed = p("气泡速度", h * 0.13, -30000, 30000)
    wiggle = p("摆动幅度", h * 0.025, 0, 5000)
    freq = p("摆动频率", 0.57, 0, 500)
    radius = g.mul(0.5, p("气泡大小", max(12, h * 0.063), 0, 2000))
    mode = g.option("反射类型", 1, ("反向反射", "环境反射"))
    style = g.option("着色类型", 4, ("无", "变亮", "变暗", "向内淡化", "向外淡化"))
    composite = g.checkbox("与原始图像合成", False)
    seed = p("随机种子", 1, 0, 65535)
    describe(g, ("气泡大小", "摆动幅度"), "px")
    describe(g, "气泡速度", "px/s")
    now = seconds(g)
    pitch = g.op("SQRT", g.div(w * h * 4, g.maximum(1, count)))
    sheet = Kernel(
        g,
        "上升与摆动",
        dict(
            编号=0.0,
            坐标=centered(g),
            时间=now,
            间距=pitch,
            半径=radius,
            种子=seed,
            速度=speed,
            摆动=wiggle,
            频率=freq,
        ),
    )
    k = sheet
    i = k["编号"]
    t = k["时间"]
    x, y, _ = k.parts(k["坐标"])
    z = k.add(0.63, k.mul(0.18, i))
    y = k.minus(y, k.mul(k.mul(t, k["速度"]), z))
    phase = k.add(k.mul(i, 1.77), k.mul(t, k.mul(k["频率"], tau)))
    dx = k.mul(k["摆动"], k.sine(k.add(phase, k.mul(5 / h, y))))
    coord = k.scale(k.combine(k.minus(x, dx), y, 0), k.div(1, k["间距"]))
    delta, (a, _, _), dist = cell(k, coord, k.add(k["种子"], k.mul(i, 31.0)))
    r = k.mul(k.mul(z, k["半径"]), k.add(0.38, k.mul(a, 0.84)))
    mask = coverage(k, k.mul(dist, k["间距"]), r)
    v = k.scale(delta, k["间距"])
    normal = k.scale(v, k.div(1, k.maximum(0.0001, r)))
    sheet.returns(覆盖=mask, 半径=r, 法线=normal)
    alpha = 0
    n = (0.0, 0.0, 0.0)
    r = 1
    for j in range(4):
        shape, size, v = sheet.call(f"气泡 {j + 1}", 编号=j)
        alpha = g.add(alpha, g.mul(shape, g.inv(alpha)))
        n = vector_mix(g, shape, n, v)
        r = g.choose(shape, r, size)
    edge = g.clip(g.vec("LENGTH", n))
    offset = g.vec("MULTIPLY", g.scale(n, g.mul(r, -2.1)), g.texel)
    inverse = g.vec("ADD", g.uv, offset)
    world = g.vec("MULTIPLY_ADD", n, (0.48, 0.48, 0), (0.5, 0.5, 0))
    uv = vector_mix(g, g.test(mode, 2), inverse, world)
    color, a = g.sample(uv, 1)
    color = g.mix(g.mul(g.test(style, 2), edge), color, (1, 1, 1))
    color = g.scale(color, g.inv(g.mul(g.test(style, 3), edge)))
    soap = g.add(0.09, g.mul(0.91, g.pow(edge, 4)))
    gleam = g.pow(g.clip(g.vec("DOT_PRODUCT", n, (-0.7, 0.7, 0))), 9)
    shine = g.mul(g.test(style, 4), g.clip(g.add(gleam, g.mul(0.55, soap))))
    color = g.mix(shine, color, (1, 1, 1))
    af = g.choose(g.test(style, 4), 1, soap)
    af = g.choose(g.test(style, 5), af, g.inv(edge))
    af = g.mul(g.mul(g.mul(alpha, af), a), g.op("GREATER_THAN", count, 0))
    result, g.opacity = combine_over(g, color, af, g.color, g.mul(composite, g.opacity))
    return result


def drizzle(g):
    from . import perspective

    p = g.parameter
    w, h = g.size
    rate = p("滴落速率", max(5, w * h / 14000), 0, 10000)
    lifetime = p("持续时间", 1.7, 0.01, 300)
    rings = g.mul(1 / 360, p("波纹", 1080, -36000, 36000))
    shift = p("置换", 8, -2000, 2000)
    power = p("波纹高度", 0.57, -100, 100)
    reach = p("扩散半径", 0.16 * h, 0, 10000)
    seed = p("随机种子", 7, 0, 65535)
    describe(g, "持续时间", "s")
    describe(g, "波纹", "°")
    describe(g, ("置换", "扩散半径"), "px")
    pitch = g.op("SQRT", g.div(w * h * 7, g.maximum(1, g.mul(rate, lifetime))))
    clock = g.div(seconds(g), lifetime)
    k = Kernel(
        g,
        "同心波前",
        dict(编号=0.0, 坐标=centered(g), 时间=clock, 间距=pitch, 种子=seed, 圈数=rings, 半径=reach),
    )
    point = k.scale(k["坐标"], k.div(1, k["间距"]))
    delta, (a, _, _), d = cell(k, point, k.add(k["种子"], k.mul(k["编号"], 9.51)))
    age = k.frac(k.add(a, k["时间"]))
    # Each drop expands to its full radius once during its lifetime.
    radius = k.mul(k["半径"], age)
    length = k.mul(d, k["间距"])
    u = k.div(length, k.maximum(0.001, radius))
    decay = k.mul(k.sine(k.mul(pi, age)), k.inv(k.feather(u, 0.92, 0.16)))
    decay = k.mul(decay, k.inv(k.feather(d, 0.54, 0.24)))
    amp = k.mul(k.mul(decay, k.clip(k.mul(1.6, u))), k.clip(radius))
    phase = k.mul(tau, k.mul(k["圈数"], k.minus(u, 1)))
    slope = k.mul(k.sine(phase), amp)
    k.returns(斜率=k.scale(k.vec("NORMALIZE", delta), slope))
    total = (0.0, 0.0, 0.0)
    for i in range(7):
        gradient = k.call(f"波纹 {i + 1}", 编号=i)[0]
        total = g.vec("ADD", total, gradient)
    slope = g.scale(total, g.mul(power, g.op("GREATER_THAN", rate, 0)))
    uv = g.vec("ADD", g.uv, g.vec("MULTIPLY", g.scale(slope, shift), g.texel))
    base, g.opacity = g.sample(uv, 1)
    normal = g.vec("NORMALIZE", g.vec("ADD", slope, (0, 0, 1)))
    ink = perspective.shade(g, base, normal, True)
    weight = g.clip(g.mul(6, g.vec("LENGTH", slope)))
    return g.mix(weight, base, ink)


def stars(g):
    p = g.parameter
    pitch = p("网格间距", max(7.0, g.size[1] * 0.025), 1, 2000)
    size = g.mul(0.01, p("大小", 30, 0, 2000))
    shade = g.mul(0.01, p("着色", 70, -500, 500))
    scatter = p("散射", 30, -5000, 5000)
    speed = p("速度", 1, -500, 500)
    phase = p("相位", 0, -10000, 10000)
    mix = fraction(g, "与原始图像混合", 0)
    seed = p("随机种子", 1, 0, 65535)
    describe(g, "网格间距", "px")
    describe(g, "相位", "s")
    describe(g, ("大小", "着色"), "%")
    t = g.add(g.mul(seconds(g), speed), phase)
    layers = 8
    k = Kernel(
        g,
        "星点透视",
        dict(编号=0.0, 坐标=centered(g), 网格=pitch, 时间=t, 大小=size, 散射=scatter, 种子=seed),
    )
    i = k["编号"]
    cell_size = k["网格"]
    depth = k.frac(k.add(k.mul(0.18, k["时间"]), k.mul(i, 1 / layers)))
    z = k.add(0.07, k.mul(1.68, depth))
    # Zoom around the optical centre, keeping each star's source texel
    # fixed. A negative speed sends the field back into the distance.
    strength = k.clip(k.mul(0.05, k.abs(k["散射"])))
    zoom = k.choose(strength, 1.0, k.div(1, z))
    q = k.scale(k["坐标"], k.div(1, k.mul(cell_size, zoom)))
    key = k.vec("FLOOR", q)
    a, b, c = k.parts(k.white(key, k["种子"], True))
    plane = k.op("FLOOR", k.mul(c, layers))
    visible = k.test(plane, i)
    jitter = k.mul(0.48, k.op("TANH", k.mul(0.035, k["散射"])))
    delta = k.scale(k.combine(k.minus(k.mul(a, 2), 1), k.minus(k.mul(b, 2), 1)), jitter)
    source = k.vec("ADD", key, (0.5, 0.5, 0))
    offset = k.vec("SUBTRACT", k.vec("SUBTRACT", q, source), delta)
    radial = k.mul(k.vec("LENGTH", offset), k.mul(zoom, cell_size))
    r = k.mul(k.mul(0.5, k["大小"]), k.mul(zoom, cell_size))
    af = k.mul(visible, coverage(k, radial, r))
    edge = k.clip(k.div(radial, k.maximum(r, 0.0001)))
    uv = k.vec("ADD", (0.5, 0.5, 0), k.vec("MULTIPLY", k.scale(source, cell_size), g.texel))
    k.returns(覆盖=k.mul(af, inside(k, uv)), 来源=uv, 边缘=edge)
    af = falloff = 0.0
    uv = g.uv
    for j in range(layers):
        alpha, read, edge = k.call(f"星点 {j + 1}", 编号=j)
        uv = vector_mix(g, g.op("GREATER_THAN", alpha, 0), uv, read)
        falloff = g.choose(g.op("GREATER_THAN", alpha, 0), falloff, edge)
        af = g.add(af, g.mul(alpha, g.inv(af)))
    color, a = g.sample(uv, 1)
    color = g.scale(color, g.maximum(0, g.inv(g.mul(shade, g.mul(falloff, falloff)))))
    g.opacity = g.choose(mix, g.mul(af, a), g.opacity)
    return g.mix(mix, color, g.color)


def build(g):
    if g.kind == "CC_BUBBLES":
        return bubbles(g)
    if g.kind == "DRIZZLE":
        return drizzle(g)
    if g.kind == "STAR_BURST":
        return stars(g)
    return weather(g)
