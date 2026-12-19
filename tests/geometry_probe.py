"""Shared checks for native geometry effects and their layer controls."""

import bpy
import numpy as np
from frame_probe import WORK, FrameProbe

from blender_ae import catalog, materials


class GeometryProbe(FrameProbe):
    def effect(self, code, **kwargs):
        print("TEST", code, flush=True)
        self.mod = catalog.apply(self.scene, self.row, code)
        assert all(k.is_valid for k in self.mod.node_group.links)
        assert not self.scene.compositor_effects[:]
        self.set(**kwargs)
        return self.mod

    def controls(self):
        return {ch.label: ch for _, ch in materials.mod_controls(self.mod)}

    def set(self, **kwargs):
        for label, v in kwargs.items():
            ctrl = self.controls()[label]
            if isinstance(v, str):
                v = ctrl.choices.index(v) + 1
            if not isinstance(v, tuple):
                v = (v,)
            for axis, value in enumerate(v):
                ctrl.set(axis, value)

    def frame(self, name, t=0, **values):
        self.set(**values)
        self.scene.render.filepath = str(WORK / (name + ".png"))
        return self.render(t)

    def points(self, t=0):
        self.scene.frame_set(t)
        mesh = self.row.obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        values = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", values)
        return values.reshape(-1, 3)

    def remove(self):
        materials.change(self.row.obj, "m:" + self.mod.name, "delete")
        assert not materials.tree_for(self.row.obj).nodes.get("BA.Simulation")
