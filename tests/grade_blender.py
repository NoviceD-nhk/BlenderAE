# SPDX-License-Identifier: GPL-3.0-or-later
"""Check both Lumetri lookup slots with independent amounts and packed files."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import catalog, engine, fx_clip, materials
from blender_ae import color_tables as ct
from blender_ae import curve_motion as cm
from blender_ae import lumetri_curves as lm

p = FrameProbe("trygrade", 84, 54, 3)
s = p.scene
row = p.image(0.16, 0.64, 0.12)
plain = p.render()
path = WORK / "grade-rgb.cube"
path.write_text(
    "LUT_3D_SIZE 2\n" + "".join(f"{g} {b} {r}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1))
)
name, data = ct.read(path, "LUT")


def check(adj):
    global row
    if adj:
        row = engine.create(s, "ADJUST")
        n = catalog.apply(s, row, "E06.26")
        p.fx = n
    else:
        n = p.add("E06.26")
    t = n.node_tree
    print(
        "TYPE",
        t.bl_idname,
        len(t.nodes),
        len(n.inputs),
        len([l for l in t.links if not l.is_valid]),
        flush=True,
    )

    def value(stage, expected, **params):
        a = p.render(**params)
        print(stage, a[24, 42].round(4), flush=True)
        assert np.allclose(a[24, 42], expected, atol=0.025)

    value("identity", plain[24, 42])
    ct.apply(n, name, data, "Input")
    value("first", [0.64, 0.12, 0.16, 1])
    ct.apply(n, name, data, "Look")
    value("both", [0.12, 0.16, 0.64, 1])
    value("bypass", [0.64, 0.12, 0.16, 1], 外观强度=0)
    value("partial", [0.38, 0.14, 0.4, 1], 外观强度=50)
    if not adj:
        fx_clip.copy(s, row, [n])
    ct.reset(n, "Input")
    value("look", [0.64, 0.12, 0.16, 1], 外观强度=100)
    fx_clip.reset(n, row.obj)
    value("clear", plain[24, 42])
    lm.add_sample(n, 5, plain[24, 42], 0)
    cm.move(t, 5, 2, lm.center(plain[24, 42], 5), 0)
    value("select", [0.64, 0.64, 0.64, 1])
    fx_clip.reset(n, row.obj)
    assert not materials.edited(n)
    if not adj:
        p.clear()
        fx_clip.insert(s, [row], fx_clip.clipboard)
        fx_clip.clear()
        n = p.fx = materials.effects(row.obj)[0]
        assert all(n["bae_filename" + slot] == name for slot in ("Look", "Input"))
        value("paste", [0.38, 0.14, 0.4, 1])
        ct.reset(n, "Look")
        value("single", [0.64, 0.12, 0.16, 1])
        p.clear()


check(False)
check(True)

ct.apply(p.fx, name, data, "Input")
ct.apply(p.fx, name, data, "Look")
path.unlink()
file = WORK / "packed-grade.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(file))
bpy.ops.wm.open_mainfile(filepath=str(file))
s = p.scene = bpy.context.scene
row = next(r for r in s.bae.layers if r.kind == "ADJUST")
n = p.fx = materials.effects(row.obj)[0]
for slot in ("Input", "Look"):
    assert all(a.image and a.image.packed_file for a in ct.taps_for(n.node_tree, slot))
b = p.render()
print("Reopen", b[24, 42], flush=True)
assert np.allclose(b[24, 42], [0.12, 0.16, 0.64, 1], atol=0.025)
p.finish("grade")
