# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-pixel blend equations shared by the live viewport and Blender node groups.

The graph accepts and returns premultiplied scene-linear RGBA. The separable
and HSL operations use straight colours. The alpha terms come from the
source-over rules in https://www.w3.org/TR/compositing-1/#blending .
"""

from functools import lru_cache

GROUPS = (
    (("NORMAL", "正常"), ("DISSOLVE", "溶解"), ("DANCING_DISSOLVE", "动态抖动溶解")),
    (
        ("DARKEN", "变暗"),
        ("MULTIPLY", "相乘"),
        ("BURN", "颜色加深"),
        ("CLASSIC_BURN", "经典颜色加深"),
        ("LINEAR_BURN", "线性加深"),
        ("DARKER", "较深的颜色"),
    ),
    (
        ("ADD", "相加"),
        ("LIGHTEN", "变亮"),
        ("SCREEN", "屏幕"),
        ("DODGE", "颜色减淡"),
        ("CLASSIC_DODGE", "经典颜色减淡"),
        ("LINEAR_DODGE", "线性减淡"),
        ("LIGHTER", "较浅的颜色"),
    ),
    (
        ("OVERLAY", "叠加"),
        ("SOFT_LIGHT", "柔光"),
        ("HARD_LIGHT", "强光"),
        ("LINEAR_LIGHT", "线性光"),
        ("VIVID_LIGHT", "亮光"),
        ("PIN_LIGHT", "点光"),
        ("HARD_MIX", "纯色混合"),
    ),
    (
        ("DIFFERENCE", "差值"),
        ("CLASSIC_DIFFERENCE", "经典差值"),
        ("EXCLUSION", "排除"),
        ("SUBTRACT", "相减"),
        ("DIVIDE", "相除"),
    ),
    (("HUE", "色相"), ("SATURATION", "饱和度"), ("COLOR", "颜色"), ("LUMINOSITY", "发光度")),
    (
        ("STENCIL_ALPHA", "模板 Alpha"),
        ("STENCIL_LUMA", "模板亮度"),
        ("SILHOUETTE_ALPHA", "轮廓 Alpha"),
        ("SILHOUETTE_LUMA", "轮廓亮度"),
    ),
    (("ALPHA_ADD", "Alpha 添加"), ("LUMINESCENT", "冷光预乘")),
)
HINTS = {
    "MULTIPLY": "正片叠底",
    "SCREEN": "滤色",
    "DISSOLVE": "以图层透明度随机保留像素",
    "DANCING_DISSOLVE": "每帧改变溶解图案",
    "ALPHA_ADD": "相加互补的透明度，消除接缝",
    "LUMINESCENT": "保留超过透明度范围的发光分量",
}
MODES = [(key, name, HINTS.get(key, "")) for group in GROUPS for key, name in group]
NAMES = {key: name for key, name, hint in MODES}
PSD = dict(
    zip(
        (
            b"norm",
            b"diss",
            b"dark",
            b"mul ",
            b"idiv",
            b"lbrn",
            b"dkCl",
            b"lite",
            b"scrn",
            b"div ",
            b"lddg",
            b"lgCl",
            b"over",
            b"sLit",
            b"hLit",
            b"lLit",
            b"vLit",
            b"pLit",
            b"hMix",
            b"diff",
            b"smud",
            b"fsub",
            b"fdiv",
            b"hue ",
            b"sat ",
            b"colr",
            b"lum ",
        ),
        "NORMAL DISSOLVE DARKEN MULTIPLY BURN LINEAR_BURN DARKER LIGHTEN SCREEN DODGE LINEAR_DODGE LIGHTER OVERLAY SOFT_LIGHT HARD_LIGHT LINEAR_LIGHT VIVID_LIGHT PIN_LIGHT HARD_MIX DIFFERENCE EXCLUSION SUBTRACT DIVIDE HUE SATURATION COLOR LUMINOSITY".split(),
        strict=True,
    )
)
DISSOLVE = {"DISSOLVE", "DANCING_DISSOLVE"}
CUT = {"STENCIL_ALPHA", "STENCIL_LUMA", "SILHOUETTE_ALPHA", "SILHOUETTE_LUMA"}
SOURCE = ("fr", "fg", "fb", "fa")
BACK = ("br", "bg", "bb", "ba")
COORD = ("cx", "cy", "moment")
GLSL = {
    "ADD": "({0}+{1})",
    "MULTIPLY": "({0}*{1})",
    "SUBTRACT": "({0}-{1})",
    "DIVIDE": "({0}/{1})",
    "MINIMUM": "min({0},{1})",
    "MAXIMUM": "max({0},{1})",
    "ABSOLUTE": "abs({0})",
    "SQRT": "sqrt({0})",
    "LESS_THAN": "float({0}<{1})",
    "GREATER_THAN": "float({0}>{1})",
    "FRACT": "fract({0})",
    "FLOOR": "floor({0})",
}


class Scalar:
    def __init__(self, code, key):
        self.code, self.key = code, key

    def op(self, operation, *values):
        args = tuple(v.key if isinstance(v, Scalar) else float(v) for v in values)
        key = (operation, *args)
        if key not in self.code:
            self.code[key] = f"v{len(self.code)}"
        return Scalar(self.code, self.code[key])

    def __add__(self, x):
        return self.op("ADD", self, x)

    def __sub__(self, x):
        return self.op("SUBTRACT", self, x)

    def __rsub__(self, x):
        return self.op("SUBTRACT", x, self)

    def __mul__(self, x):
        return self.op("MULTIPLY", self, x)

    def __truediv__(self, x):
        return self.op("DIVIDE", self, x)

    __radd__ = __add__
    __rmul__ = __mul__


def lo(a, b):
    return a.op("MINIMUM", a, b)


def hi(a, b):
    return a.op("MAXIMUM", a, b)


def greater(a, b):
    return a.op("GREATER_THAN", a, b)


def less(a, b):
    return a.op("LESS_THAN", a, b)


def unit(v):
    return lo(hi(v, 0), 1)


def mix(p, a, b):
    return (1 - p) * a + p * b


def lum(c):
    return 0.30 * c[0] + 0.59 * c[1] + 0.11 * c[2]


def low(c):
    return lo(lo(c[0], c[1]), c[2])


def high(c):
    return hi(hi(c[0], c[1]), c[2])


def set_sat(color, ref):
    minimum = low(color)
    amount = (high(ref) - low(ref)) / hi(high(color) - minimum, 1e-7)
    return [(c - minimum) * amount for c in color]


def set_lum(color, ref):
    level = lum(ref)
    delta = level - lum(color)
    moved = [c + delta for c in color]
    mn, mx = low(moved), high(moved)
    gain = lo(level / hi(level - mn, 1e-7), 1)
    scale = lo((1 - level) / hi(mx - level, 1e-7), 1)
    # Choose a common multiplier so clipped colours keep their hue.
    gain = mix(less(mn, 0), 1, gain)
    scale = mix(greater(mx, 1), 1, scale)
    return [level + (c - level) * gain * scale for c in moved]


def burn(b, s, classic=False):
    x = 1 - lo((1 - b) / hi(s, 1.0e-7), 1)
    return greater(s, 0) * x if classic else mix(less(b, 1), 1, greater(s, 0) * x)


def dodge(b, s, classic=False):
    x = lo(b / hi(1 - s, 1.0e-7), 1)
    return mix(less(s, 1), 1, x) if classic else greater(b, 0) * mix(less(s, 1), 1, x)


def overlay(b, s):
    return mix(greater(b, 0.5), 2 * s * b, 1 - 2 * (1 - b) * (1 - s))


def channel(mode, b, s):
    if mode == "DARKEN":
        return lo(b, s)
    if mode == "LIGHTEN":
        return hi(b, s)
    if mode == "MULTIPLY":
        return b * s
    if mode == "SCREEN":
        return 1 - (1 - b) * (1 - s)
    if mode == "LINEAR_BURN":
        return hi(b + s - 1, 0)
    if mode in {"BURN", "CLASSIC_BURN"}:
        return burn(b, s, mode == "CLASSIC_BURN")
    if mode in {"DODGE", "CLASSIC_DODGE"}:
        return dodge(b, s, mode == "CLASSIC_DODGE")
    if mode in {"LINEAR_DODGE", "ADD"}:
        return b + s
    if mode == "OVERLAY":
        return overlay(b, s)
    if mode == "HARD_LIGHT":
        return overlay(s, b)
    if mode == "SOFT_LIGHT":
        x = mix(greater(b, 0.25), ((16 * b - 12) * b + 4) * b, b.op("SQRT", hi(b, 0)))
        return mix(greater(s, 0.5), b - (1 - 2 * s) * b * (1 - b), b + (2 * s - 1) * (x - b))
    if mode == "LINEAR_LIGHT":
        return b + 2 * s - 1
    if mode == "VIVID_LIGHT":
        return mix(greater(s, 0.5), burn(b, 2 * s), dodge(b, 2 * s - 1))
    if mode == "PIN_LIGHT":
        return mix(greater(s, 0.5), lo(b, 2 * s), hi(b, 2 * s - 1))
    if mode == "HARD_MIX":
        return 1 - less(b + s, 1)
    if mode in {"DIFFERENCE", "CLASSIC_DIFFERENCE"}:
        return b.op("ABSOLUTE", b - s)
    if mode == "EXCLUSION":
        return b + s - 2 * b * s
    if mode == "SUBTRACT":
        return b - s
    if mode == "DIVIDE":
        return b / hi(s, 1.0e-7)
    raise ValueError(mode)


def apply(mode, b, s):
    if mode == "HUE":
        return set_lum(set_sat(s, b), b)
    if mode == "SATURATION":
        return set_lum(set_sat(b, s), b)
    if mode == "COLOR":
        return set_lum(s, b)
    if mode == "LUMINOSITY":
        return set_lum(b, s)
    if mode in {"DARKER", "LIGHTER"}:
        a, b0 = sum(b), sum(s)
        keep = greater(a, b0) if mode == "DARKER" else less(a, b0)
        return [mix(keep, x, y) for x, y in zip(b, s)]
    return [channel(mode, x, y) for x, y in zip(b, s)]


@lru_cache(maxsize=128)
def program(mode, depth=False, atop=False):
    """Return a reusable instruction list and the four output identifiers."""
    ops = {}
    B = [Scalar(ops, k) for k in BACK]
    F = [Scalar(ops, k) for k in SOURCE]
    ba, fa = B.pop(), F.pop()
    if mode in CUT:
        weight = fa if mode.endswith("_ALPHA") else unit(lum(F))
        if mode.startswith("SILHOUETTE"):
            weight = 1 - weight
        result = [v * weight for v in (*B, ba)]
    elif mode in DISSOLVE:
        x, y, t = (Scalar(ops, k) for k in COORD)
        pos = x.op("FLOOR", x) * 0.06711056 + y.op("FLOOR", y) * 0.00583715
        if mode == "DANCING_DISSOLVE":
            temporal = x.op("FRACT", t * 0.75487766)
            pos = pos + temporal * 0.3379 + x.op("FRACT", pos) * temporal * 0.618
        noise = x.op("FRACT", x.op("FRACT", pos) * 52.982)
        take = less(noise, fa)
        keep = ba if atop else 1.0
        result = [mix(take, b, keep * f / hi(fa, 1.0e-7)) for b, f in zip(B, F)] + [mix(take, ba, keep)]
    else:
        alpha = fa + (1 - fa) * ba
        if atop:
            # Source-atop leaves the base alpha unchanged. An ordinary
            # source-over after multiplying the two alphas darkens soft edges.
            alpha = ba
            b = [v / hi(ba, 1.0e-7) for v in B]
            s = [v / hi(fa, 1.0e-7) for v in F]
            blend = s if mode in {"NORMAL", "LUMINESCENT", "ALPHA_ADD"} else apply(mode, b, s)
            rgb = [(1 - fa) * base + fa * ba * color for base, color in zip(B, blend)]
        elif depth:
            # The foreground from a holdout pass is already attenuated by
            # nearer surfaces. Only its overlap with more distant samples
            # participates in blending. The intact scene supplies the union.
            overlap = lo(fa * ba, hi(fa + ba - Scalar(ops, "unionAlpha"), 0))
            alpha = fa + ba - overlap
            b = [v / hi(ba, 1.0e-7) for v in B]
            s = [v / hi(fa, 1.0e-7) for v in F]
            blend = s if mode in {"NORMAL", "LUMINESCENT"} else apply(mode, b, s)
            rgb = [
                base + front + overlap * (col - bg - fg)
                for base, front, col, bg, fg in zip(B, F, blend, b, s)
            ]
        elif mode in {"NORMAL", "LUMINESCENT", "ALPHA_ADD"}:
            rgb = [f + b * (1 - fa) for b, f in zip(B, F)]
            if mode == "ALPHA_ADD":
                alpha = lo(ba + fa, 1)
                rgb = [f + b * lo((1 - fa) / hi(ba, 1.0e-7), 1) for b, f in zip(B, F)]
        else:
            b = [v / hi(ba, 1.0e-7) for v in B]
            s = [v / hi(fa, 1.0e-7) for v in F]
            blend = apply(mode, b, s)
            rgb = [
                (1 - fa) * base + (1 - ba) * front + fa * ba * color
                for base, front, color in zip(B, F, blend)
            ]
        result = [*rgb, alpha]
    return tuple((key, op, args) for (op, *args), key in ops.items()), tuple(r.key for r in result)


def source(mode, depth=False, atop=False):
    def gl(v):
        return v if isinstance(v, str) else repr(v)

    code, out = program(mode, depth, atop)
    lines = [f"float {k} = {GLSL[op].format(*map(gl, args))};" for k, op, args in code]
    return "\n".join(lines) + "\nreturn vec4(" + ",".join(out) + ");"


def emit(mode, g, background, foreground, position=(0.0, 0.0, 0.0), combined=None, atop=False):
    """Run the same operations on native shader or compositor sockets."""
    values = dict(zip(BACK + SOURCE + COORD, (*background, *foreground, *position)))
    if combined is not None:
        values["unionAlpha"] = combined
    code, result = program(mode, combined is not None, atop)
    for key, op, args in code:
        values[key] = g.op(op, *(values[v] if isinstance(v, str) else v for v in args))
    return tuple(values[k] for k in result)


def clusters(rows):
    """Yield base and consecutive clipped layers, from bottom to top."""
    batch = []
    for row in rows:
        if not row.obj or row.kind in {"CAMERA", "SOUND", "FIELD", "NULL", "LIGHT"}:
            continue
        if batch and (not row.clipping or batch[0].kind == "ADJUST" or row.kind == "ADJUST"):
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch
