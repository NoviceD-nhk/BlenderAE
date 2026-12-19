"""Verify seam wrapping, eye isolation and spherical view orientation."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

p = FrameProbe("immersive", 128, 64, 3)
p.image(p.x, p.y, 0.2 + 0.5 * p.checks)
base = p.render()
p.add("E10.09")
assert abs(base[2:-2, 2:-2] - p.render()[2:-2, 2:-2]).mean() < 0.012
a = p.render(**{"平移 Y": 90})
b = p.render(反转旋转=True)
assert abs(a[32, 64, 0] - 0.25) < 0.025 and abs(b[32, 64, 0] - 0.75) < 0.025
assert abs(b[32, 111, 0] - 0.121) < 0.03
p.clear()
p.add("E10.11")
a = p.render()
assert 0.372 < a[32, 2, 0] < 0.406 and 0.59 < a[32, -3, 0] < 0.633
p.clear()
p.add("E10.08", 缩放角度=90)
a = p.render()
assert a[32, 64, 3] > 0.99 and a[32, 4, 3] < 0.01
assert 0.04 < a[..., 3].mean() < 0.12
p.clear()
p.add("E10.03")
a = p.render()
assert 0.75 < a[..., 3].mean() < 0.82
for mode in (1, 4, 5, 6):
    b = p.render(输出格式=mode, 输入格式=mode)
    mask = b[..., 3] > 0.999
    assert mask.sum() > 3000
    assert abs(b[mask, :2] - base[mask, :2]).mean() < 0.025, mode
p.clear()
for code in ("E10.01", "E10.02", "E10.05", "E10.06", "E10.07", "E10.10", "E10.04"):
    n = p.add(code)
    if code == "E10.01":
        p.params(红色色差=-15, 蓝色色差=18)
    if code == "E10.04":
        p.params(杂色级别=0.95)
    a = p.render(7)
    print("change", code, abs(a - base).mean(), flush=True)
    assert abs(a - base).mean() > 0.001 and a[..., 3].mean() > 0.94
    if code == "E10.06":
        assert abs(a[:, 0, 0] - a[:, -1, 0]).mean() < 0.18
        assert abs(a - p.render(7, 演化=180)).mean() > 0.03
    if code == "E10.05":
        assert abs(a - p.render(26)).mean() > 0.01
    p.clear()
p.image((p.x < 0.5) * 1.0, (p.x >= 0.5) * 1.0, 0)
p.add("E10.00", 模糊度=7)
blur = p.render()
assert 0.12 < blur[32, 1, 1] < 0.59
stereo = p.render(帧布局=3)
assert stereo[32, 1, 1] < 0.025 and stereo[32, 62, 1] < 0.025 and stereo[32, 65, 0] < 0.025
p.finish("immersive")
