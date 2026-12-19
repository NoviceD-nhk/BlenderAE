"""Drawing effects must be seekable and store independent paths per copy."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import engine, materials, paintdata

p = FrameProbe("ink", 144, 96, 3)
s = p.scene
s.render.fps = 30
p.image(0, 0, 0)
w, h = p.row.obj["bae_size"]


def stroke(code):
    s.frame_set(0)
    n = p.add(code)
    if code == "E09.25":
        p.params(绘画样式=2, 画笔大小=5)
    else:
        p.params(描边宽度=10, 反射=0)
    f = paintdata.channels(n)
    brush = f["画笔位置"]
    for t, x, y in [(0, -0.375, -0.20), (15, 0.25, -0.20), (30, 0.25, 0.25)]:
        brush.set(0, x * w)
        brush.set(1, y * h)
        brush.insert(t)
    return n


n = stroke("E09.25")
a = p.render(30)
b = p.render(0)
c = p.render(15)
print("ink", [(px[29, 53, 3], px[56, 108, 3], px[..., 3].mean()) for px in (a, b, c)], flush=True)
assert a[29, 53, 3] > 0.9 and a[56, 108, 3] > 0.9
assert b[29, 53, 3] < 0.02 and b[56, 108, 3] < 0.02
assert c[29, 53, 3] > 0.9 and c[56, 108, 3] < 0.02
assert abs(a - p.render(30)).mean() < 0.005
d = p.render(30, 描边长度=0.35)
assert d[29, 53, 3] < 0.02 and d[56, 108, 3] > 0.85
e = p.render(30, 描边长度=0, 画笔间距=0.12)
assert e[..., 3].mean() < 0.8 * a[..., 3].mean()
p.params(画笔间距=0.01)
cl = engine.duplicate(s, p.row)
assert paintdata.bank(materials.effects(cl.obj)[0].node_tree) != paintdata.bank(n.node_tree)
engine.delete(s, cl)
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "ink.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "ink.blend"))
p.scene = s = bpy.context.scene
p.fx = materials.effects(p.row.obj)[0]
assert abs(a - p.render(30)).mean() < 0.005
p.clear()
stroke("E09.05")
a = p.render(30)
assert a[29, 53, 0] > 0.1 and a[56, 108, 0] > 0.1
assert p.render(30, 时间跨度=0.3)[29, 53, 0] < 0.02
p.clear()
p.finish("ink")
