# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-time signals for the marker- and neighbour-driven behavior presets."""

from . import animation, bounds, markers
from .deform import new_socket
from .effect_time import seconds
from .photofx import point, to_uv
from .projector import RAD, describe


def signal(g, name, initial):
    port = new_socket(g.t, name)
    port.default_value = initial
    port.hide_value = True
    return g.start.outputs[name]


def sample(g, uv):
    color, g.opacity = g.sample(uv)
    g.opacity = g.mul(g.opacity, bounds.clipping(g.t, uv))
    return color


def timed(g, k):
    from .time_motion import impulse

    p = g.parameter
    g.t["bae_span_clock"] = True
    age = signal(g, markers.SINCE, 0)
    if k.startswith("SCROLL_"):
        speed = p("滚动速度", 100, -1.0e6, 1.0e6)
        describe(g, "滚动速度", "px/s")
        x, y = g.xy
        shift = g.mul(age, speed)
        # Offset the source sample in the opposite direction to the
        # visible travel. The backing texture stays anchored to the layer.
        if k == "SCROLL_VERTICAL":
            y = g.frac(g.add(y, g.div(shift, g.size[1])))
        else:
            x = g.frac(g.minus(x, g.div(shift, g.size[0])))
        color, g.opacity = g.sample(g.combine(x, y))
        return color

    if k in {"FADE_FRAMES", "FADE_MSEC"}:
        remain = signal(g, markers.UNTIL, 0)
        frames = k == "FADE_FRAMES"
        factor = signal(g, markers.FPS, g.fps) if frames else 1000
        low, high = 15 if frames else 500, 1.0e6 if frames else 1.0e8

        def ease(name, dt):
            length = p(name, low, 0, high)
            value = g.clip(g.div(g.mul(factor, dt), g.maximum(0.00001, length)))
            return g.choose(g.op("GREATER_THAN", length, 0), 1, value)

        alpha = g.minimum(ease("淡入时长", age), ease("淡出时长", remain))
        describe(g, ("淡入时长", "淡出时长"), "帧" if frames else "ms")
    elif k == "BLINK_LAYER":
        top = g.mul(0.01, p("最高不透明度", 100, 0, 100))
        bottom = g.mul(0.01, p("最低不透明度", 0, 0, 100))
        speed = p("频率", 1, 0, 1000)
        phase = p("相位偏移", -0.25, -10000, 10000)
        describe(g, ("最高不透明度", "最低不透明度"), "%")
        describe(g, "频率", "Hz")
        wave = g.sine(g.mul(360 * RAD, g.add(g.mul(age, speed), phase)))
        alpha = g.choose(g.mul(0.5, g.add(1, wave)), bottom, top)
    else:
        which = "闪烁概率" if k == "RANDOM_FLASH" else "开启概率"
        chance = g.mul(0.01, p(which, 50, 0, 100))
        speed = p("每秒变化次数", 4, 0, 1000)
        seed = p("随机种子", 3, 0, 100000)
        describe(g, which, "%")
        time = g.mul(age, speed)
        if k == "RANDOM_FLASH":
            width = g.mul(0.01, p("闪烁宽度", 50, 0, 100))
            describe(g, "闪烁宽度", "%")
            alpha = g.inv(impulse(g, time, chance, width, seed))
        else:
            sample = g.white(g.combine(g.op("FLOOR", time), seed, 41))
            alpha = g.op("LESS_THAN", sample, chance)
    g.opacity = g.mul(g.opacity, alpha)
    return g.color


def build(g):
    k = g.kind
    if k in {
        "SCROLL_HORIZONTAL",
        "SCROLL_VERTICAL",
        "BLINK_LAYER",
        "FADE_FRAMES",
        "FADE_MSEC",
        "RANDOM_FLASH",
        "RANDOM_SWITCH",
    }:
        return timed(g, k)
    if k == "RANDOM_COLOR":
        base = g.parameter("基色", (0.08, 0.36, 0.95))
        speed = g.parameter("每秒变化次数", 3, 0, 1000)
        hue = g.mul(g.parameter("色相变化", 90, 0, 180), 1 / 360)
        saturation = g.mul(g.parameter("饱和度变化", 20, 0, 100), 0.01)
        value = g.mul(g.parameter("明度变化", 20, 0, 100), 0.01)
        seed = g.parameter("随机种子", 0, -65536, 65536)
        smooth = g.checkbox("平滑过渡")
        alpha = g.mul(g.parameter("强度", 100, 0, 100), 0.01)
        describe(g, "色相变化", "°")
        describe(g, ("饱和度变化", "明度变化", "强度"), "%")
        time = g.mul(seconds(g), speed)
        index = g.op("FLOOR", time)
        step = g.mul(smooth, g.frac(time))
        left = g.white(g.combine(index, seed, 1), 0, True)
        right = g.white(g.combine(g.add(index, 1), seed, 1), 0, True)
        delta = g.vec("SUBTRACT", g.scale(g.mix(step, left, right), 2), (1, 1, 1))
        shift = g.vec("MULTIPLY", delta, g.combine(hue, saturation, value))
        hsv = g.combine(*g.split_color(base, "HSV"))
        h, s, v = g.parts(g.vec("ADD", hsv, shift))
        varied = g.colorize((g.frac(h), g.clip(s), g.clip(v)), "HSV")
        return g.mix(alpha, g.color, varied)
    if k.startswith("BELOW_"):
        f = signal(g, markers.FADE, 1.0)
        strength = g.mul(0.01, g.parameter("强度", 100, 0, 100))
        g.opacity = g.mul(g.opacity, g.choose(strength, 1, f))
        return g.color
    if k in {"MARK_SCALE", "WIGGLE_SHEAR"}:
        mod, key = animation.anchor_info(g.obj)
        x, y = getattr(mod.properties.inputs, key).value[:2] if mod else (0.0, 0.0)
        center = to_uv(g, point(g, "变换中心", x, y))
    if k == "WIGGLE_SHEAR":
        speed = g.parameter("摆动速度", 1, 0, 1000)
        amount = g.parameter("摆动幅度", 20, 0, 75)
        describe(g, "摆动幅度", "°")
        seed = g.parameter("随机种子", 3, -10000, 10000)
        t = g.mul(seconds(g), speed)
        # Smoothly interpolate deterministic random key values.
        i = g.op("FLOOR", t)
        f = g.frac(t)
        f = g.mul(g.mul(f, f), g.minus(3, g.mul(2, f)))
        a = g.white(g.combine(i, seed, 0))
        b = g.white(g.combine(g.add(i, 1), seed, 0))
        angle = g.mul(g.minus(g.mul(2, g.choose(f, a, b)), 1), g.mul(amount, RAD))
        p, q = g.parts(center)[:2]
        x, y = g.xy
        off = g.mul(g.mul(g.op("TANGENT", angle), g.minus(x, p)), g.extent[0] / g.extent[1])
        return sample(g, g.combine(x, g.minus(y, off)))
    distance = signal(g, markers.CUE, 1.0e6)
    label = "回弹时长" if k == "MARK_SCALE" else "闪烁宽度"
    duration = g.parameter(label, 200 if k == "MARK_LIGHT" else 500, 0.01, 360000)
    describe(g, label, "ms")
    side = g.clip(g.div(g.mul(distance, 2000), duration))
    if k == "MARK_SCALE":
        scale = g.parameter("目标缩放", 200, 1, 2000)
        describe(g, "目标缩放", "%")
        factor = g.choose(g.mul(g.inv(side), g.inv(side)), 1.0, g.mul(0.01, scale))
        uv = g.vec("ADD", center, g.scale(g.vec("SUBTRACT", g.uv, center), g.div(1, factor)))
        return sample(g, uv)
    f = g.inv(g.mul(side, side))
    if k == "MARK_OPACITY":
        opacity = g.mul(0.01, g.parameter("最低不透明度", 0, 0, 100))
        describe(g, "最低不透明度", "%")
        g.opacity = g.mul(g.opacity, g.choose(f, 1, opacity))
        return g.color
    tint = g.parameter("漏光颜色", (1, 1, 1))
    power = g.mul(0.01, g.parameter("强度", 100, 0, 500))
    brightness = g.mul(power, f)
    warm = g.mix(g.mul(0.5, brightness), g.color, tint)
    return g.vec("ADD", warm, g.scale(g.color, brightness))
