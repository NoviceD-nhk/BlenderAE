"""Minimal EEVEE harness for effects whose output must be verified in pixels."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, engine, materials

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))


class FrameProbe:
    def __init__(self, filename, w=128, h=80, samples=3):
        ba.register()
        self.w, self.h = w, h
        s = self.scene = engine.new_scene(width=w, height=h, duration=180)
        bpy.context.window.scene = s
        s.eevee.taa_render_samples = samples
        s.render.dither_intensity = 0
        s.render.filepath = str(WORK / (filename + ".png"))
        s.render.film_transparent = True
        s.render.image_settings.color_mode = "RGBA"
        s.view_settings.view_transform = "Raw"
        self.row = None
        self.fx = None
        y, x = np.mgrid[:h, :w]
        self.x = (x + 0.5) / w
        self.y = (y + 0.5) / h
        self.checks = ((x // 9 + y // 9) % 2).astype(float)
        self.disc = (((self.x - 0.5) * w) ** 2 + ((self.y - 0.5) * h) ** 2 < (h * 0.4) ** 2).astype(float)

    @property
    def row(self):
        return self.scene.bae.layers.get(self.uid) if self.uid else None

    @row.setter
    def row(self, value):
        self.uid = value.name if value else ""

    def image(self, red=None, green=None, blue=None, alpha=1):
        if self.row:
            engine.delete(self.scene, self.row)
        data = np.empty((self.h, self.w, 4), np.float32)
        data[..., 0] = self.x if red is None else red
        data[..., 1] = self.y if green is None else green
        data[..., 2] = self.checks if blue is None else blue
        data[..., 3] = alpha
        pic = bpy.data.images.new("图像", width=self.w, height=self.h, alpha=True, float_buffer=True)
        # RGB inputs are premultiplied, including after the packed EXR
        # is reopened. Non-Color would treat a reloaded EXR as raw channels.
        pic.colorspace_settings.name = "Linear Rec.709"
        pic.alpha_mode = "PREMUL"
        pic.pixels.foreach_set(data.ravel())
        pic.update()
        pic.pack()
        self.row = engine.create(self.scene, "IMAGE", "前景", image=pic, color=(1, 1, 1, 1))
        self.fx = None
        return self.row

    def add(self, code, **values):
        print("TEST", code, flush=True)
        self.fx = catalog.apply(self.scene, self.row, code)
        self.params(**values)
        for n in materials.effects(self.row.obj):
            assert all(l.is_valid for l in n.node_tree.links), code
            assert not materials.edited(n), code
        assert not self.scene.compositor_effects[:]
        return self.fx

    def params(self, **values):
        for label, val in values.items():
            self.fx.inputs[label].default_value = val

    def clear(self):
        for n in reversed(materials.effects(self.row.obj)):
            materials.change(self.row.obj, n["bae_fx"], "delete")
        self.fx = None

    def render(self, t=0, **values):
        self.params(**values)
        s = self.scene
        s.frame_set(t)
        path = Path(bpy.path.abspath(s.render.filepath))
        prior = path.stat().st_mtime_ns if path.exists() else None
        status = bpy.ops.render.render(write_still=True)
        assert "FINISHED" in status and path.exists() and path.stat().st_mtime_ns != prior, (
            s.name,
            t,
            path,
            status,
        )
        pic = bpy.data.images.load(s.render.filepath, check_existing=False)
        pic.colorspace_settings.name = "Non-Color"
        data = np.empty(self.h * self.w * 4, np.float32)
        pic.pixels.foreach_get(data)
        bpy.data.images.remove(pic)
        assert np.isfinite(data).all()
        return data.reshape(self.h, self.w, 4)

    def finish(self, name):
        print(name.upper() + " PASS", flush=True)
        ba.unregister()
