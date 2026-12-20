# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the color controls on images and on a deliberately created adjustment layer."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from colorsys import hls_to_rgb, rgb_to_hls, rgb_to_yiq, yiq_to_rgb

import numpy as np
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials

p = FrameProbe("basic_color", 96, 64, 2)
s = p.scene
source = np.array((0.2, 0.42, 0.68))
alpha = 0.7
p.image(*(source * alpha), alpha)


def close(a, b, tol=0.012):
    assert np.allclose(a, b, atol=tol), (a, b)


def pixel(t=0, **kwargs):
    return p.render(t, **kwargs)[32, 46]


def visible():
    return {ch.label: (tag, ch) for tag, ch in materials.fx_controls(p.fx, shown=True)}


base = pixel()
close(base, (*source, alpha))
cases = {}


def expect(code, controls):
    cases.setdefault(code, []).append((controls, pixel(**controls)))
    return cases[code][-1][1]


code = "E04.06"
n = p.add(code)
assert len(visible()["通道"][1].choices) == 13
h, l, sat = rgb_to_hls(*source)
y, i, q = rgb_to_yiq(*source)
for idx in range(1, 14):
    v = expect(code, {"通道": idx})
    if idx <= 4:
        a = source.copy()
        if idx == 1:
            a = 1 - a
        else:
            a[idx - 2] = 1 - a[idx - 2]
    elif idx <= 8:
        a = hls_to_rgb(*[1 - c if idx in (5, j) else c for j, c in enumerate((h, l, sat), 6)])
    elif idx <= 12:
        a = yiq_to_rgb(
            1 - y if idx in (9, 10) else y, -i if idx in (9, 11) else i, -q if idx in (9, 12) else q
        )
    else:
        a = source
    close(v, (*a, 1 - alpha if idx == 13 else alpha), 0.025)
close(pixel(通道=1, 与原始图像混合=100), base)
close(pixel(与原始图像混合=50), (0.5, 0.5, 0.5, alpha))
p.row.obj.color[3] = 0.4
close(pixel(通道=13, 与原始图像混合=0)[3], 0.4 * (1 - alpha))
p.row.obj.color[3] = 1
p.clear()
code = "E06.03"
n = p.add(code)
bw = expect(code, {})
close(bw, (0.384, 0.384, 0.384, alpha))
assert "色调颜色" not in visible()
tinted = expect(code, {"淡色": True, "色调颜色": (1.0, 0.3, 0.3, 1.0)})
assert tinted[0] > tinted[1] + 0.2 and "色调颜色" in visible()
p.clear()
code = "E06.04"
n = p.add(code)
close(expect(code, {}), base)
lift = expect(code, {"亮度": 40.0})
assert np.all(lift[:3] > base[:3])
contrast = expect(code, {"对比度": 40.0, "亮度": 0})
assert contrast[0] < base[0] and contrast[2] > base[2]
p.clear()
code = "E06.20"
n = p.add(code)
close(expect(code, {}), base)
close(expect(code, {"曝光度": -1}), (*(0.5 * source), alpha))
close(expect(code, {"通道": 2, "红色曝光度": 1.0}), (0.4, 0.42, 0.68, alpha))
assert "曝光度" not in visible() and "蓝色偏移" in visible()
close(expect(code, {"绿色灰度系数": 2, "蓝色偏移": -0.2}), (0.4, 0.42**0.5, 0.48, alpha))
raw = expect(code, {"不使用线性光转换": True})
assert raw[0] > 0.85
p.clear()
code = "E06.22"
n = p.add(code)
close(expect(code, {}), base)
assert set(visible()) == {"通道控制", "主色相", "主饱和度", "主亮度", "彩色化"}
close(expect(code, {"主色相": 120}), (0.68, 0.2, 0.42, alpha))
close(expect(code, {"主色相": 0, "主饱和度": -100}), (0.44, 0.44, 0.44, alpha))
close(
    expect(code, {"主饱和度": 0, "彩色化": True, "着色色相": 120, "着色饱和度": 100}), (0, 0.88, 0, alpha)
)
p.clear()
r = engine.create(s, "ADJUST")
for code, records in cases.items():
    print("ADJUST", code, flush=True)
    n = p.fx = catalog.apply(s, r, code)
    for controls, target in records:
        v = pixel(**controls)
        close(v, target, 0.025)
    materials.change(r.obj, n["bae_fx"], "delete")
engine.delete(s, r)
samples = np.array([hls_to_rgb(d / 360, 0.5, 1.0) for d in (0, 15, 30, 45, 60, 120, 240, 330)]).repeat(
    12, axis=0
)
p.image(*samples.T)
n = p.add("E06.22", 通道控制=2)
assert "红色色相" in visible() and "主色相" not in visible()
_, red = visible()["红色色相"]
red.set(0, 0)
red.insert(0)
red.set(0, 120)
red.insert(20)
close(p.render(0)[32, 6::12, :3], samples[::12], 0.018)
row = p.render(20)[32, 6::12, :3]
close(row, np.array([hls_to_rgb(d / 360, 0.5, 1.0) for d in (120, 135, 90, 45, 60, 120, 240, 30)]))
p.params(红色右边界=36.0)
close(p.render(20)[32, 30, :3], hls_to_rgb(150 / 360, 0.5, 1.0))
p.clear()
n = p.add("E06.03")
close(p.render()[32, [6, 54, 66, 78], 0], [0.4, 0.6, 0.4, 0.2])
p.finish("basic_color")
