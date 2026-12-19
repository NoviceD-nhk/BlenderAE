"""Exercise turn-over cards and two-layer wipes at the start, middle, and end."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, materials, references

p = FrameProbe("wipes", 128, 80, 3)
s = p.scene
p.image()
base = p.render()


def clean(a):
    err = abs(a - base).mean()
    print("start", err, flush=True)
    assert err < 0.005


p.add("E20.09")
clean(p.render())
a = p.render(缩放=3)
assert abs(base[-18:] - a[-18:]).mean() > 0.02 and abs(base[3:30] - a[3:30]).mean() < 0.005
p.clear()
for i in (4, 8, 1, 2, 10, 11):
    code = f"E20.{i:02d}"
    label = "过渡完成度" if i == 1 else "完成度"
    fx = p.add(code)
    clean(p.render())
    a = p.render(**{label: 45})
    print(code, "mid", a[..., 3].mean(), flush=True)
    assert 0.05 < a[..., 3].mean() < 0.97
    b = p.render(**{label: 100})
    print("end", b[..., 3].mean(), flush=True)
    assert b[..., 3].mean() < 0.005
    if i in {1, 2, 10, 11}:

        def control():
            return next(ch for _, ch in references.controls(p.row.obj, fx) if "无" in ch.choices)

        ctrl = control()
        assert ctrl.values() == [1] and ctrl.choices[:2] == ("无", "本图层")
        ctrl.set(0, 2)
        clean(p.render())
        other = engine.create(s, "SOLID", "青色", color=(0, 1, 1, 1))
        uid = other.name
        other.obj.location.x = 30
        ctrl = control()
        ctrl.set(0, ctrl.choices.index(other.title) + 1)
        a = p.render()
        assert a[..., 0].mean() < 0.01 and a[..., 1].mean() > 0.97 and a[..., 2].mean() > 0.97
        engine.delete(s, s.bae.layers[uid])
        assert control().values() == [1] and p.render()[..., 3].mean() < 0.005
        assert not materials.edited(fx)
    p.clear()

for code in ("P34.00", "P34.01", "P34.02"):
    s.frame_set(0)
    fx = p.add(code)
    clean(p.render())
    assert 0.01 < p.render(20)[..., 3].mean() < 0.98
    assert p.render(46)[..., 3].mean() < 0.01
    p.clear()
p.finish("wipes")
