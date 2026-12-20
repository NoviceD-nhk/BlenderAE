# SPDX-License-Identifier: GPL-3.0-or-later
"""Check three independent clocks, movies' material paths and nested scene cleanup."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from frame_probe import WORK, FrameProbe

from blender_ae import compositions, engine, flat, layer_stack, projected
from blender_ae.timing import Span

p = FrameProbe("multistage", 144, 80, 3)
s = p.scene


def center(pic):
    y, x = np.nonzero(pic[..., 3] > 0.75)
    assert x.size > 175
    return x.mean()


for camera in (False, True):
    target = engine.create(s, "SOLID", "动点", size=(1.1, 1), color=(0.85, 0.3, 0.05, 1)).obj
    if camera:
        target.location.z = 0.2
    for t, x in ((0, -2), (40, 2)):
        target.location.x = x
        target.keyframe_insert("location", index=0, frame=t)
    s.frame_set(0)
    if camera:
        eye = engine.create(s, "CAMERA", "镜头")
        eye.obj.location.x = 0.4
        for r in s.bae.layers:
            r.selected = r.kind == "SOLID" or r.name == eye.name
    a = compositions.nest(s, "镜头一")
    assert a.kind == "FLAT" and bool(a.stage) == camera
    engine.change_span(s, a, Span.read(a).retime(200))
    early = center(p.render(20))
    middle = center(p.render(40))
    assert middle - early > 17
    b = compositions.nest(s, "镜头二")
    assert b.kind == "COMP"
    assert abs(center(p.render(40)) - middle) < 0.7
    engine.change_span(s, b, Span.read(b).retime(200))
    assert abs(center(p.render(40)) - early) < 0.7
    assert abs(center(p.render(80)) - middle) < 0.7
    flat.toggle(s, b)
    assert abs(center(p.render(40)) - early) < 0.8
    assert abs(center(p.render(80)) - middle) < 0.8
    other = engine.duplicate(s, b)
    engine.change_span(s, other, Span.read(other).retime(100))
    other.obj.location.x = 2.0
    both = p.render(40)
    expected = middle + p.w * 0.2
    assert both[40, round(expected), 3] > 0.9 and both[40, round(early), 3] > 0.9
    assert both[40, round(middle), 3] < 0.01
    if camera:
        save = str(WORK / "multi.blend")
        bpy.ops.wm.save_as_mainfile(filepath=save)
        bpy.ops.wm.open_mainfile(filepath=save)
        p.scene = s = bpy.context.scene
        assert abs(both - p.render(40)).mean() < 0.002
    engine.delete(s, s.bae.layers[0])
    assert abs(center(p.render(40)) - early) < 0.8
    engine.delete(s, s.bae.layers[0])
    assert not any(sc.get(projected.BRANCH) for sc in bpy.data.scenes)
    assert not any(obj.get(projected.LINK) for obj in bpy.data.objects)
    assert not layer_stack.current(s)
    print("nested", camera, early, middle, flush=True)
p.finish("multistage")
