# SPDX-License-Identifier: GPL-3.0-or-later
"""Check all native light types by data, pixels, animation and .blend round trip."""

import sys
from math import radians
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import animation, engine, model

probe = FrameProbe("lights", 128, 88, 4)
s = probe.scene
engine.create(s, "CUBE", "立方体", color=(0.33, 0.33, 0.33, 1))
image = bpy.data.images.new("底图", width=8, height=8)
image.generated_color = (0.36, 0.65, 0.22, 1)
engine.create(s, "IMAGE", size=(1.1, 1.1), image=image).obj.location.x = -3
unlit = probe.render()
assert unlit[41:47, 23:29, 3].min() > 0.99 and unlit[41:47, 23:29, :3].max() > 0.1
ambient = np.mean(unlit[40:48, 60:68, :3])
saved = {}
specs = {
    "AREA": dict(area_shape="RECTANGLE", area_x=2.6, area_y=1.9),
    "POINT": dict(radius=0.35),
    "SPOT": dict(spot_angle=radians(55), spot_blend=0.28, radius=0.11),
    "SUN": dict(sun_angle=radians(0.62), sun_power=2.5),
}
for kind, args in specs.items():
    assert bpy.ops.bae.create(
        form="LIGHT",
        light_type=kind,
        title=kind,
        light_color=(1, 0.71, 0.53),
        shadows=False,
        light_power=850,
        **args,
    ) == {"FINISHED"}
    row = model.active(s)
    ob = row.obj
    l = ob.data
    saved[kind] = row.name
    assert l.type == kind and ob.type == "LIGHT" and row.kind == "LIGHT"
    assert not l.use_shadow and np.allclose(l.color, (1, 0.71, 0.53))
    assert l.energy == (2.5 if kind == "SUN" else 850)
    if kind == "AREA":
        assert l.shape == "RECTANGLE" and np.allclose([l.size, l.size_y], [2.6, 1.9])
    if kind == "SUN":
        assert np.isclose(l.angle, radians(0.62))
    if kind == "SPOT":
        assert np.allclose((l.spot_size, l.spot_blend), (radians(55), 0.28))
    if kind in {"SPOT", "POINT"}:
        assert np.isclose(l.shadow_soft_size, args["radius"])
    frame = probe.render()
    value = np.mean(frame[40:48, 60:68, :3])
    print(kind, "EEVEE", ambient, value, flush=True)
    assert value > ambient + 0.005
    assert np.allclose(unlit[41:47, 23:29, :3], frame[41:47, 23:29, :3], atol=0.005)
    ch = animation.channels(row)["T"]
    assert ch.label == ("强度" if kind == "SUN" else "功率")
    ch.insert(0)
    l.energy *= 0.8
    ch.insert(10)
    row.enabled = False
    engine.refresh(s)
path = str(WORK / "四种灯光.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = bpy.context.scene
for kind, uid in saved.items():
    r = s.bae.layers[uid]
    assert r.obj.data.type == kind and animation.channels(r)["T"].times() == [0, 10]
for shape in ("SQUARE", "DISK", "ELLIPSE"):
    assert bpy.ops.bae.create(
        form="LIGHT", light_type="AREA", area_shape=shape, area_x=2.25, area_y=1.25
    ) == {"FINISHED"}
    light = model.active(s).obj.data
    assert light.shape == shape and light.size == 2.25
    if shape == "ELLIPSE":
        assert light.size_y == 1.25
probe.finish("lights")
