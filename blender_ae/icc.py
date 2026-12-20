# SPDX-License-Identifier: GPL-3.0-or-later
"""Small ICC reader used to bake tables, independent of OS color settings.

Matrix/TRC, LUT8/LUT16 and lutAToB/lutBToA per ICC.1:2022 sections 6, 7,
9 and 10. Ignore vendor tags, programs, external paths and embedded previews.
The native renderer only needs the baked result.
"""

from dataclasses import dataclass
from math import prod
from struct import unpack_from

import numpy as np

MAX_FILE = 16 * 1024 * 1024
D50 = np.array([0.9642, 1.0, 0.8249])
D65 = np.array([0.3127, 0.329, 1 - 0.3127 - 0.329]) / 0.329
BRADFORD = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
PRESETS = {
    "linear": "项目工作空间（线性 sRGB）",
    "srgb": "sRGB IEC61966-2.1",
    "p3": "Display P3",
    "adobe": "Adobe RGB (1998)",
    "rec2020": "Rec. 2020（场景）",
    "rec709": "Rec. 709（场景）",
    "hd": "Rec. 709（显示，伽马 2.4）",
    "g22": "伽马 2.2",
    "g24": "伽马 2.4",
}
INTENTS = {
    "relative": "相对色度分析",
    "absolute": "绝对色度分析",
    "perceptual": "感性",
    "saturation": "饱和度",
}


def bounded(data, pos, size):
    if pos < 0 or size < 0 or pos + size > len(data):
        raise ValueError("ICC 数据不完整，无法读取使用的表格")
    return data[pos : pos + size]


def numbers(data, pos, fmt, count):
    size = np.dtype(fmt).itemsize * count
    return np.frombuffer(bounded(data, pos, size), dtype=fmt, count=count)


def ints(data, pos, n):
    return [int(x) for x in numbers(data, pos, ">u4", n)]


def fixed(data, pos, n):
    return numbers(data, pos, ">i4", n) / 65536.0


def xyz(data):
    if data[:4] != b"XYZ ":
        raise ValueError("配置文件的三刺激值格式不支持")
    return fixed(data, 8, 3)


def decode_curve(data, pos=0):
    signature = bytes(bounded(data, pos, 12)[:4])
    if signature == b"curv":
        n = ints(data, pos + 8, 1)[0]
        end = pos + 12 + 2 * n
        if n == 0:
            return None, end
        if n > 1048576:
            raise ValueError("ICC 曲线太长")
        values = numbers(data, pos + 12, ">u2", n)
        if n > 1:
            return values / 65535.0, end
        gamma = values[0] / 256.0
        if not gamma:
            raise ValueError("ICC 伽马无效")
        return (gamma,), end
    if signature == b"para":
        mode = unpack_from(">H", data, pos + 8)[0]
        if mode <= 4:
            count = (1, 3, 4, 5, 7)[mode]
            params = tuple(fixed(data, pos + 12, count))
            if params[0] > 0 and (count == 1 or params[1] > 0):
                return params, pos + 12 + 4 * count
    raise ValueError("不支持此 ICC 曲线类型或参数超出范围")


def transfer(x, curve):
    x = np.clip(x, 0.0, 1.0)
    if curve is None:
        return x
    if isinstance(curve, np.ndarray):
        return np.interp(x, np.linspace(0.0, 1.0, len(curve)), curve)
    if len(curve) == 1:
        return x ** curve[0]
    g, a, b, c, d, e, f = (*curve, 0.0, 0.0, 0.0, 0.0)[:7]
    if len(curve) < 5:
        d, e, f, c = -b / a, c, c, 0.0
    return np.clip(np.where(x >= d, np.maximum(a * x + b, 0.0) ** g + e, c * x + f), 0.0, 1.0)


def map_curves(v, curves, reverse=False):
    mapped = []
    for x, curve in zip(v.T, curves):
        if reverse and curve is not None:
            ramp = np.linspace(0.0, 1.0, 65537)
            values = transfer(ramp, curve)
            if np.min(np.diff(values)) < -0.001 or values[-1] <= values[0]:
                raise ValueError("ICC 输出曲线没有单调反函数")
            values = np.maximum.accumulate(values)
            y = np.interp(x, values, ramp)
            y = np.where(x <= values[0], 0.0, y)
        else:
            y = transfer(x, curve)
        mapped.append(y)
    return np.stack(mapped, axis=-1)


def clut(v, grid):
    """Tetrahedral interpolation. For CMYK, interpolate between two
    neighbouring cyan slices of the M/Y/K cube. In an ICC CLUT the
    last input channel is contiguous and changes fastest.
    """
    shape = np.array(grid.shape[:-1])
    if np.any(shape < 2):
        raise ValueError("ICC 颜色表的尺寸无效")
    p = np.clip(v, 0, 1) * (shape - 1)
    lo = np.minimum(p.astype(np.int32), shape - 2)
    f = p - lo
    flat = grid.reshape(-1, 3)
    stride = np.cumprod([1, *shape[:0:-1]])[::-1]
    offset = lo @ stride
    if len(shape) == 4:
        near = f[:, :1]
        f = f[:, 1:]
        extra = stride[0]
        stride = stride[1:]
    order = np.argsort(-f, axis=1)
    d = stride[order]
    x, y, z = np.take_along_axis(f, order, 1).T
    s1, s2, s3 = d.T

    def sample(idx):
        return (
            flat[idx] * (1 - x[:, None])
            + flat[idx + s1] * (x - y)[:, None]
            + flat[idx + s1 + s2] * (y - z)[:, None]
            + flat[idx + s1 + s2 + s3] * z[:, None]
        )

    a = sample(offset)
    if len(shape) == 4:
        a += near * (sample(offset + extra) - a)
    return a


def table(data, pos, n, precision):
    if precision not in (1, 2):
        raise ValueError("ICC 颜色表精度不受支持")
    return numbers(data, pos, "u1" if precision == 1 else ">u2", n).astype(np.float32) / (
        255 if precision == 1 else 65535
    )


def process(v, tag, to_pcs):
    inputs, outputs = bounded(tag, 8, 2)
    if inputs != v.shape[1] or inputs not in (3, 4) or outputs != 3 or (inputs != 3 and not to_pcs):
        raise ValueError("ICC 颜色表与输入通道不匹配")
    signature = bytes(tag[:4])
    if signature in (b"mft1", b"mft2"):
        size = tag[10] if len(tag) > 10 else 0
        if inputs == 3:
            v = v @ fixed(tag, 12, 9).reshape((3, 3)).T
        if signature == b"mft1":
            pos, precision, n, m = 48, 1, 256, 256
        else:
            n, m = unpack_from(">HH", bounded(tag, 48, 4))
            pos, precision = 52, 2
        if min(n, m, size) < 2:
            raise ValueError("ICC 输入表或输出表的尺寸无效")
        v = map_curves(v, table(tag, pos, n * inputs, precision).reshape(inputs, n))
        pos += n * inputs * precision
        grid = table(tag, pos, 3 * size**inputs, precision).reshape((size,) * inputs + (3,))
        v = clut(v, grid)
        return map_curves(v, table(tag, pos + grid.size * precision, m * 3, precision).reshape(3, m))
    if signature != (b"mAB " if to_pcs else b"mBA "):
        raise ValueError("不支持这种 ICC 查找表")
    b, matrix, m, lut, a = ints(tag, 12, 5)
    if not b or bool(a) != bool(lut) or bool(matrix) != bool(m) or (inputs != 3 and not lut):
        raise ValueError("ICC 颜色转换表缺少配套数据")

    def curves(pos, x):
        if not pos:
            return x
        samples = []
        for _ in range(x.shape[1]):
            curve, pos = decode_curve(tag, pos)
            samples.append(curve)
            pos = (pos + 3) & ~3
        return map_curves(x, samples)

    def color_table(x):
        if not lut:
            return x
        header = bounded(tag, lut, 20)
        shape = (*header[:inputs], 3)
        grid = table(tag, lut + 20, prod(shape), header[16]).reshape(shape)
        return clut(x, grid)

    def affine(x):
        if not matrix:
            return x
        w = fixed(tag, matrix, 12)
        return x @ w[:9].reshape((3, 3)).T + w[9:]

    if to_pcs:
        return curves(b, affine(curves(m, color_table(curves(a, v)))))
    return curves(a, color_table(curves(m, affine(curves(b, v)))))


def pcs(data, v, to_xyz, legacy):
    # ICC PCS encodes XYZ in unsigned 1.15. The legacy mft2 Lab encoding
    # places L*=100 at 0xff00. The v4 Lab encoding uses the whole range.
    if data == b"XYZ ":
        return v * (65535 / 32768 if to_xyz else 32768 / 65535)
    k = 65535 / 65280 if legacy else 1.0
    d = 6 / 29
    if to_xyz:
        l, a, b = (v * k * (100.0, 255.0, 255.0) - (0, 128, 128)).T
        y = (l + 16) / 116
        f = np.stack((y + a / 500, y, y - b / 200), axis=1)
        return D50 * np.where(f > d, f**3, 3 * d * d * (f - 4 / 29))
    t = v / D50
    x, y, z = np.where(t > d**3, np.cbrt(t), t / (3 * d * d) + 4 / 29).T
    return (
        np.stack(((116 * y - 16) / 100, (500 * (x - y) + 128) / 255, (200 * (y - z) + 128) / 255), axis=1)
        / k
    )


@dataclass
class Profile:
    matrix: object
    curves: tuple
    white: object
    tags: dict
    pcs_type: bytes = b"XYZ "
    scene: bool = False
    model: bytes = b"RGB "

    def apply(self, v, to_pcs, intent, linear):
        if self.model == b"GRAY":
            if to_pcs:
                gray = v @ np.array([0.2126, 0.7152, 0.0722])
                if not linear:
                    gray = transfer(gray, self.curves[0])
                return gray[:, None] * D50
            luminance = v[:, 1:2]
            if not linear:
                luminance = map_curves(luminance, self.curves, True)
            return np.repeat(luminance, 3, axis=1)
        suffix = {"perceptual": b"0", "relative": b"1", "saturation": b"2", "absolute": b"1"}[intent]
        prefix = b"A2B" if to_pcs else b"B2A"
        tag = self.tags.get(prefix + suffix) or self.tags.get(prefix + b"0")
        if tag and not linear:
            legacy = tag[:4] == b"mft2"
            if to_pcs:
                return pcs(self.pcs_type, process(v, tag, True), True, legacy)
            return process(pcs(self.pcs_type, v, False, legacy), tag, False)
        if self.matrix is None:
            if linear:
                raise ValueError("该配置文件不含 RGB 原色矩阵，不能单独线性化")
            raise ValueError("此配置文件没有所选方向的 RGB 转换表")
        if to_pcs:
            raw = v if linear else map_curves(v, self.curves)
            return raw @ self.matrix.T
        raw = v @ np.linalg.inv(self.matrix).T
        return raw if linear else map_curves(raw, self.curves, True)

    def black(self, linear):
        if b"bkpt" in self.tags:
            return xyz(self.tags[b"bkpt"])
        try:
            dark = np.ones((1, 4)) if self.model == b"CMYK" else np.zeros((1, 3))
            return self.apply(dark, True, "relative", linear)[0]
        except ValueError:
            return np.zeros(3)


def read_tags(blob, model=b"RGB "):
    if not 132 <= len(blob) <= MAX_FILE:
        raise ValueError("ICC 文件过大或缺少文件头")
    size = ints(blob, 0, 1)[0]
    if blob[36:40] != b"acsp" or blob[8] not in (2, 4) or size > len(blob) or size < 132:
        raise ValueError("请选择有效的 ICC v2 或 v4 文件")
    if (
        blob[16:20] != model
        or blob[20:24] not in (b"XYZ ", b"Lab ")
        or blob[12:16] not in (b"mntr", b"scnr", b"prtr", b"spac")
    ):
        raise ValueError("颜色模式与配置文件不符或设备链接不受支持")
    n = ints(blob, 128, 1)[0]
    if n > 4096 or 132 + 12 * n > size:
        raise ValueError("ICC 标签目录无效")
    tags = {}
    view = memoryview(blob)[:size]
    for i in range(n):
        key, pos, length = unpack_from(">4sII", blob, 132 + 12 * i)
        if pos < 132 + n * 12 or pos + length > size:
            raise ValueError("ICC 标签位置无效")
        tags[key] = view[pos : pos + length]
    return tags


def read_cmyk(blob):
    # Four-channel press profiles are input transforms for layered image
    # decoding. The layer inside Blender is always RGB plus independent alpha.
    tags = read_tags(blob, b"CMYK")
    if not (b"A2B0" in tags or b"A2B1" in tags):
        raise ValueError("CMYK 配置文件缺少输入颜色表")
    white = xyz(tags[b"wtpt"]) if b"wtpt" in tags else D50
    return Profile(None, (), white, tags, blob[20:24], model=b"CMYK")


def gray_curve(blob):
    tags = read_tags(blob, b"GRAY")
    if b"kTRC" not in tags:
        raise ValueError("灰度配置文件缺少响应曲线")
    return decode_curve(tags[b"kTRC"])[0]


def scene_state(tags):
    # ICC.1:2022 §9.2, colorimetricIntentImageStateTag. Output-referred
    # profiles may omit ciis entirely, regardless of the device class.
    state = tags.get(b"ciis", b"")
    return state[:4] == b"sig " and bytes(state[8:12]) in {b"fpce", b"scoe", b"sape"}


def read(blob):
    if blob[16:20] == b"GRAY":
        curve = gray_curve(blob)
        tags = read_tags(blob, b"GRAY")
        white = xyz(tags[b"wtpt"]) if b"wtpt" in tags else D50
        return Profile(None, (curve,), white, tags, blob[20:24], scene_state(tags), b"GRAY")
    tags = read_tags(blob)
    white = xyz(tags[b"wtpt"]) if b"wtpt" in tags else D50
    if b"chad" in tags and tags[b"chad"][:4] == b"sf32":
        try:
            white = np.linalg.solve(fixed(tags[b"chad"], 8, 9).reshape(3, 3), white)
        except np.linalg.LinAlgError:
            raise ValueError("ICC 色适应矩阵无效") from None
    if np.any(white <= 0.0001) or np.any(white > 8.0):
        raise ValueError("ICC 白点无效")
    colors = (b"r", b"g", b"b")
    matrix = None
    curves = ()
    if blob[20:24] == b"XYZ " and all(
        key + suffix in tags for key in colors for suffix in (b"XYZ", b"TRC")
    ):
        matrix = np.column_stack([xyz(tags[k + b"XYZ"]) for k in colors])
        if abs(np.linalg.det(matrix)) < 1e-10:
            raise ValueError("ICC 原色矩阵无效")
        curves = tuple(decode_curve(tags[k + b"TRC"])[0] for k in colors)
    if matrix is None and not any(k[:3] in {b"A2B", b"B2A"} for k in tags):
        raise ValueError("没有可读取的 RGB 矩阵或颜色表")
    return Profile(matrix, curves, white, tags, blob[20:24], scene_state(tags))


def builtin(key):
    # xy primaries and transfer curves. Derive the common D50 colorant
    # matrix from the D65 primaries with a Bradford chromatic adaptation.
    if key not in PRESETS:
        raise ValueError("未知颜色空间")
    xy = {
        "p3": ((0.68, 0.32), (0.265, 0.69), (0.15, 0.06)),
        "adobe": ((0.64, 0.33), (0.21, 0.71), (0.15, 0.06)),
        "rec2020": ((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)),
    }.get(key, ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06)))
    cols = np.array([(x, y, 1 - x - y) for x, y in xy]).T
    rgb = cols * np.linalg.solve(cols, D65)
    matrix = np.linalg.solve(BRADFORD, np.diag((BRADFORD @ D50) / (BRADFORD @ D65)) @ BRADFORD @ rgb)
    a, b = 1.09929682680944, 0.018053968510807
    curve = {
        "linear": None,
        "g22": (2.2,),
        "g24": (2.4,),
        "hd": (2.4,),
        "rec709": (1 / 0.45, 1 / 1.099, 0.099 / 1.099, 1 / 4.5, 0.081),
        "adobe": (563 / 256,),
        "rec2020": (1 / 0.45, 1 / a, (a - 1) / a, 1 / 4.5, 4.5 * b),
    }.get(key, (2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045))
    return Profile(matrix, (curve,) * 3, D65, {}, scene=key in {"rec709", "rec2020"})


def convert(
    samples,
    source,
    destination,
    intent="relative",
    lin_src=False,
    lin_dst=False,
    compensate=False,
    clip=True,
    scene_compensation=False,
):
    if intent not in INTENTS:
        raise ValueError("请选择渲染意图")
    pixels = np.asarray(samples, dtype=np.float64)
    count = 4 if source.model == b"CMYK" else 3
    if not pixels.ndim or pixels.shape[-1] != count or destination.model == b"CMYK":
        raise ValueError("颜色配置文件和像素通道不匹配")
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        try:
            result = source.apply(pixels.reshape(-1, count), True, intent, lin_src)
            if scene_compensation and source.scene != destination.scene:
                # Approximate the HDTV image state adjustment on the PCS
                # luminance. Keep neutral colours neutral and preserve xy.
                gamma = (2.2 / 1.9) if source.scene else (1.9 / 2.2)
                result *= np.maximum(np.abs(result[:, 1:2]), 1e-10) ** (gamma - 1)
            if intent == "absolute":
                result *= source.white / destination.white
            elif compensate:
                # Endpoint mapping in relative XYZ. Not the printer
                # black point estimator used for CMYK separation.
                src = np.clip(source.black(lin_src), 0.0, D50 * 0.95)
                dst = np.clip(destination.black(lin_dst), 0.0, D50 * 0.95)
                result = (result - src) * ((D50 - dst) / (D50 - src)) + dst
            result = destination.apply(result, False, intent, lin_dst)
            if not np.isfinite(result).all():
                raise ValueError("无效的转换结果")
            result = result.reshape((*pixels.shape[:-1], 3))
            return result.clip(0.0, 1.0) if clip else result
        except (FloatingPointError, np.linalg.LinAlgError, OverflowError) as exc:
            raise ValueError("配置文件中的数值超出范围") from exc


def bake(size, src, dst, **options):
    # More samples near black for steep encoding curves. Red varies inside
    # each tile. Green varies vertically and blue selects a horizontal tile.
    ramp = np.linspace(0.0, 1.0, size) ** 2
    g, b, r = np.meshgrid(ramp, ramp, ramp, indexing="ij")
    out = np.ones((size, size * size, 4), np.float32)
    out[:, :, :3] = convert(np.stack((r, g, b), axis=-1), src, dst, **options).reshape(size, size * size, 3)
    return out
