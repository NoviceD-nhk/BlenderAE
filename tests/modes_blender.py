# SPDX-License-Identifier: GPL-3.0-or-later
"""Render all menu entries and inspect RGBA, temporal changes, ordering and cleanup."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import blending, engine, layer_stack, mixmath

ba.register()
s = engine.new_scene(width=112, height=80, duration=80)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 3
s.render.dither_intensity = 0
s.view_settings.view_transform = "Raw"
s.render.filepath = str(WORK / "modes.png")
a = np.array([0.21, 0.68, 0.79])
b = np.array([0.78, 0.27, 0.53])
low = engine.create(s, "SOLID", "底图", color=(*a, 1)).obj
high = engine.create(s, "SOLID", "前景", color=(*b, 1)).obj
primary = s.view_layers[0].name


def render(t=0):
    s.frame_set(t)
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    pixels = np.array(img.pixels[:]).reshape(80, 112, 4)
    bpy.data.images.remove(img)
    assert np.isfinite(pixels).all()
    return pixels[5:-5, 5:-5]


def mid(t=0):
    img = render(t)
    return img[35, 51]


def near(got, expected, tol=0.013):
    assert np.allclose(got, expected, atol=tol), (got, expected)


def normal():
    assert len(s.view_layers) == 1 and s.view_layers[primary].use
    assert not layer_stack.collections(s)
    assert not s.compositor_effects[:]
    assert len(engine.container(s).objects) == len(s.bae.layers)


def overlay(x, y):
    return np.where(x <= 0.5, 2 * x * y, 1 - 2 * (1 - x) * (1 - y))


def burn(x, y):
    return 1 - np.minimum((1 - x) / np.maximum(y, 1.0e-8), 1)


def dodge(x, y):
    return np.minimum(x / np.maximum(1 - y, 1.0e-8), 1)


D = np.where(a <= 0.25, ((16 * a - 12) * a + 4) * a, np.sqrt(a))
known = {
    "NORMAL": b,
    "DARKEN": np.minimum(a, b),
    "MULTIPLY": a * b,
    "BURN": burn(a, b),
    "CLASSIC_BURN": burn(a, b),
    "LINEAR_BURN": a + b - 1,
    "DARKER": b if b.sum() < a.sum() else a,
    "ADD": a + b,
    "LIGHTEN": np.maximum(a, b),
    "SCREEN": 1 - (1 - a) * (1 - b),
    "DODGE": dodge(a, b),
    "CLASSIC_DODGE": dodge(a, b),
    "LINEAR_DODGE": a + b,
    "LIGHTER": b if b.sum() > a.sum() else a,
    "OVERLAY": overlay(a, b),
    "SOFT_LIGHT": np.where(b <= 0.5, a - (1 - 2 * b) * a * (1 - a), a + (2 * b - 1) * (D - a)),
    "HARD_LIGHT": overlay(b, a),
    "LINEAR_LIGHT": a + 2 * b - 1,
    "VIVID_LIGHT": np.where(b <= 0.5, burn(a, 2 * b), dodge(a, 2 * b - 1)),
    "PIN_LIGHT": np.where(b <= 0.5, np.minimum(a, 2 * b), np.maximum(a, 2 * b - 1)),
    "HARD_MIX": (a + b >= 1).astype(float),
    "DIFFERENCE": abs(a - b),
    "CLASSIC_DIFFERENCE": abs(a - b),
    "EXCLUSION": a + b - 2 * a * b,
    "SUBTRACT": a - b,
    "DIVIDE": a / b,
    "ALPHA_ADD": b,
    "LUMINESCENT": b,
}
luma = np.array([0.30, 0.59, 0.11])
assert len(mixmath.NAMES) == 38
for mode in mixmath.NAMES:
    high.color[3] = 0.43 if mode in mixmath.DISSOLVE | mixmath.CUT else 1.0
    blending.set_blend(high, mode)
    engine.refresh(s)
    if mode != "NORMAL":
        assert len(s.view_layers) == 3 and len(layer_stack.collections(s)) == 2
        t = layer_stack.current(s).node_group
        assert all(l.is_valid for l in t.links), mode
    if mode in mixmath.DISSOLVE:
        p = render(0)
        q = render(2)
        print(mode, np.mean(p[:, :, :3], axis=(0, 1)), abs(p - q).mean(), flush=True)
        near(np.mean(p[:, :, :3], axis=(0, 1)), 0.57 * a + 0.43 * b, 0.025)
        assert (np.abs(p - q).mean() > 0.04) == (mode == "DANCING_DISSOLVE")
        continue
    value = mid()
    print(mode, np.round(value, 3), flush=True)
    if mode in known:
        near(value, np.r_[np.clip(known[mode], 0, 1), 1.0])
    elif mode in mixmath.CUT:
        weight = 0.43 * (1 if mode.endswith("ALPHA") else b @ luma)
        if mode.startswith("SILHOUETTE"):
            weight = 1 - weight
        near(value, np.r_[a, weight])
    else:
        assert mode in {"HUE", "SATURATION", "COLOR", "LUMINOSITY"}
        near(value[:3] @ luma, (b if mode == "LUMINOSITY" else a) @ luma)
        assert np.max(abs(value[:3] - a)) > 0.02
blending.set_blend(high, "NORMAL")
normal()
high.color[3] = 0.5
low.color[3] = 0.5
blending.set_blend(high, "ALPHA_ADD")
near(mid(), np.r_[(a + b) * 0.5, 1])
blending.set_blend(high, "DIFFERENCE")
near(mid(), np.r_[(a + b + abs(a - b)) / 3, 0.75])
low.color[3] = 1
high.color[3] = 1
low.location.z = 1
near(mid(), np.r_[a, 1])
low.color[3] = 0.4
near(mid(), np.r_[0.4 * a + 0.6 * b, 1])
low.color[3] = 1
low.location.z = -1
near(mid(), np.r_[abs(a - b), 1])
s.render.film_transparent = False
blending.set_blend(high, "MULTIPLY")
near(mid(), np.r_[a * b, 1])
s.render.film_transparent = True
blending.set_blend(high, "STENCIL_ALPHA")
s.bae.layers[0].first = 20
engine.refresh(s)
high.color[3] = 0.42
near(mid(0), np.r_[a, 1])
near(mid(20), np.r_[a, 0.42])
blend_path = str(WORK / "modes.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend_path)
bpy.ops.wm.open_mainfile(filepath=blend_path)
s = bpy.context.scene
near(mid(20), np.r_[a, 0.42])
blending.set_blend(s.bae.layers[0].obj, "NORMAL")
normal()
print("MODES PASS", flush=True)
ba.unregister()
