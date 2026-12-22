# SPDX-License-Identifier: GPL-3.0-or-later
"""Nested Photoshop folders and their group opacity, mask and visibility."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe
from psd_fixture import folders

from blender_ae import compositions, engine, model, psd

p = FrameProbe("folders", 96, 64, 8)


def sample(t=6):
    print("FRAME", t, p.scene.name, bpy.context.scene.name, flush=True)
    data = p.render(t)[32, [19, 74]]
    print("LEFT/RIGHT", data, flush=True)
    return data


def check(nested=False, pass_through=False):
    if nested or pass_through:
        p.scene = engine.new_scene(width=96, height=64)
        bpy.context.window.scene = p.scene
        p.scene.eevee.taa_render_samples = 8
        p.scene.view_settings.view_transform = "Raw"
        p.scene.render.dither_intensity = 0
        p.scene.render.filepath = str(WORK / "folders.png")
        p.scene.render.image_settings.color_mode = "RGBA"
    s = p.scene
    path = WORK / f"文件夹{int(nested)}{int(pass_through)}.psd"
    folders(path, nested=nested, hidden=not pass_through, pass_through=pass_through)
    r = engine.load(s, str(path), 6)
    print("GROUP", r.kind, r.title, r.enabled, r.source, r.first, r.end, flush=True)
    if pass_through:
        assert len(model.selection(s)) == 2 and r.kind == "GROUP" and not r.source
        assert r.collection and not s.get("bae_stack_id")
        children = [item for item in s.bae.layers if item.folder == r.name]
        assert [item.title.split(".")[0] for item in children] == ["草稿", "手指", "手掌"]
        assert [item.enabled for item in children] == [False, True, True]
        assert np.allclose(sample(), [0, 1, 0, 1], atol=0.015)
        return
    assert len(model.selection(s)) == 2 and len(s.bae.layers) == 3
    assert r.kind == "FLAT"
    assert r.first == 6 and r.source and r.enabled == pass_through
    inner = r.source
    children = list(inner.bae.layers)
    if nested:
        group = next(l for l in children if l.kind == "GROUP")
        children = [l for l in children if l.folder == group.name]
    assert [l.title.split(".")[0] for l in children] == ["草稿", "手指", "手掌"]
    assert [l.enabled for l in children] == [False, True, True]
    assert np.allclose(sample(), [1, 0, 0, 1], atol=0.015)
    r.enabled = True
    engine.refresh(s)
    pair = np.array([[0.498, 0.502, 0, 1], [1, 0, 0, 1]])
    assert np.allclose(sample(), pair, atol=0.025)
    folders(path, inverse=True, nested=nested)
    assert psd.reload(inner, children[1]) == (4, 0)
    assert np.allclose(sample(), pair[::-1], atol=0.025)
    compositions.update_parents(inner)
    assert np.allclose(sample(), pair[::-1], atol=0.025)
    assert np.allclose(sample(4)[:, 3], 0, atol=0.02)


check()
check(nested=True)
check(pass_through=True)
p.finish("folders")
