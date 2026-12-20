# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer-space stabilization objectives. All clocks stay on the source layer."""

import numpy as np

from . import animation, materials, references, stabilize_edges

STABLE, REVERSIBLE, INVERSE, TARGET, OVER = range(1, 6)
OBJECTIVES = ("稳定", "可逆稳定", "反向稳定", "向目标应用运动", "在原始图层上向目标应用运动")
ATTRIBUTE = "bae_reverse_motion"
OFFSET = "BA.ReverseOffset"
COORD = "BA.ReverseCoord"
TARGET_ID = "bae_warp_target"


class Selection(animation.Channel):
    def values(self):
        name = self.holder.get(self.attr, "")
        return [self.targets.index(name) + 1 if name in self.targets else 1]

    def set(self, i, shown):
        option = round(shown) - 1
        if not 0 <= option < len(self.targets):
            raise ValueError("找不到目标图层")
        self.holder[self.attr] = self.targets[option]
        self.holder.update_tag()


def target_control(m):
    obj = m.id_data
    scene = references.scene_of(obj)
    candidates = [r for r in references.candidates(scene, obj) if not r.stage]
    choice = Selection(
        m.node_group,
        TARGET_ID,
        "目标图层",
        integer=True,
        choices=("无", *(r.title for r in candidates)),
        keyable=False,
        custom=True,
    )
    choice.targets = ("", *(r.name for r in candidates))
    return choice


def offsets(mesh, delta):
    if not mesh.attributes.get(ATTRIBUTE):
        mesh.attributes.new(ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    data = np.c_[delta, np.zeros(len(delta))].astype(np.float32)
    mesh.attributes[ATTRIBUTE].data.foreach_set("vector", data.ravel())


def pair(obj, enable):
    mat = materials.tree_for(obj)
    if not mat:
        return
    shift = mat.nodes.get(OFFSET)
    if enable == bool(shift):
        return
    if enable:
        shift = materials.node(mat, "ShaderNodeAttribute", -1300, 760, "ReverseOffset")
        shift.attribute_name = ATTRIBUTE
        add = materials.node(mat, "ShaderNodeVectorMath", -1070, 580, "ReverseCoord")
        add.operation = "ADD"
        add.label = "还原原始镜头运动"
        mat.links.new(shift.outputs["Vector"], add.inputs[1])
    else:
        mat.nodes.remove(shift)
        if coord := mat.nodes.get(COORD):
            mat.nodes.remove(coord)
    materials.rewire(obj, materials.effects(obj))


def build(label, role):
    t, g = stabilize_edges.graph("向目标应用运动 · " + label)
    t["bae_objective"] = role
    attr = g.make("Attribute")
    attr.attribute_name = ATTRIBUTE
    uv = g.vec("ADD", g.start.outputs["Vector"], attr.outputs["Vector"])
    top, alpha = references.reference(g, "目标图层", uv=uv, stretch=0, optional=True)
    active = g.make("Value")
    active.name = "BA.TargetActive"
    alpha = g.mul(alpha, active.outputs[0])
    if role == OVER:
        opacity = g.add(alpha, g.mul(g.start.outputs["Alpha"], g.inv(alpha)))
        top = g.mix(g.div(alpha, g.maximum(1e-7, opacity)), g.start.outputs["Color"], top)
        alpha = opacity
    g.wire(top, g.end.inputs["Color"])
    g.wire(alpha, g.end.inputs["Alpha"])
    g.align_nodes()
    return t


def reference(scene, row, t, goal):
    group = stabilize_edges.sync(row.obj, True, goal)
    node = materials.tree_for(row.obj).nodes[stabilize_edges.NAME]
    uid = t.get(TARGET_ID, "")
    r = scene.bae.layers.get(uid)
    present = bool(r and r.obj and r != row and not r.stage and materials.tree_for(r.obj))
    references.choose(scene, row.obj, node, 0, uid if present else references.NONE, 1)
    shown = float(present and r.first <= scene.frame_current_final < r.end)
    value = group.nodes["BA.TargetActive"].outputs[0]
    if value.default_value != shown:
        value.default_value = shown
    if t.get("bae_missing_target") != (not present):
        t["bae_missing_target"] = not present
