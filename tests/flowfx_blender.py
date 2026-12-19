"""Pixel checks for layer-space flow, two-sided page mapping and wire replacement."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

p = FrameProbe("flowfx", 128, 80, 3)
p.image()
base = p.render()


def different(a, b, minimum=0.01):
    err = abs(a - b).mean()
    print("diff", float(err), flush=True)
    assert err > minimum


def same(a, b, maximum=0.004):
    err = abs(a - b).mean()
    print("err", float(err), flush=True)
    assert err < maximum


p.add("E07.05")
same(base, p.render())
a = p.render(**{"数量 1": 2})
different(base, a)
b = p.render(精细控制=True, **{"数量 1": 40})
same(a, b)
p.clear()

p.add("E07.12")
a = p.render()
different(base, a)
zero = p.render(范围=0)
same(zero[:6], a[:6], 0.0001)
same(base, zero)
p.clear()

p.add("E17.03")
same(base, p.render())
a = p.render(灼烧=30)
assert a[40, 64, 3] < 0.02 and a[1, 1, 3] > 0.98
assert p.render(灼烧=100)[..., 3].max() < 0.01
p.clear()

p.add("E17.02")
assert p.render()[..., 3].max() < 0.01
a = p.render(完成度=10)
assert a[:12, :, 3].mean() < 0.01 and a[-12:, :, 3].mean() > 0.99
different(a, p.render(双线性=True))
same(base, p.render(完成度=100))
p.clear()

p.add("E07.08", 折叠方向=0, 折叠位置=(0, 0, 0), 折叠半径=5)
a = p.render()
assert a[:, 75:, 3].mean() < 0.01 and a[:, 5:51, 3].mean() > 0.98
front = p.render(渲染=2)
back = p.render(渲染=3)
different(a, front)
assert back[:, 5:51, 3].mean() > 0.5 and back[:, 75:, 3].mean() < 0.01
p.clear()

p.add("E02.06", 类型=4, 数量=0)
same(base, p.render())
a = p.render(数量=19)
different(base, a)
different(a, p.render(角度偏移=90))
p.clear()

p.add("E17.07")
a = p.render()
different(base, a)
different(a, p.render(相位=70))
p.clear()

p.add("E07.04", 属性=1, 切除=50)
a = p.render()
assert a[:, :40, 3].mean() < 0.02 and a[:, 80:, 3].mean() > 0.98
assert p.render(切除=100)[..., 3].max() < 0.01
p.clear()

p.image(abs(p.x - 0.5) < 0.015, 0, 0)
p.add("E11.01", 厚度=8)
a = p.render()
assert a[4:-4, 61:66, 0].max() < 0.02
assert p.render(移除样式=1)[4:-4, 63:65, 3].max() < 0.01
assert p.render(移除样式=2)[4:-4, 63:65, 0].mean() > 0.95
p.clear()
p.finish("flowfx")
