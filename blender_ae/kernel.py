# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable subgroups for computations repeated within one effect."""

import bpy

from . import materials
from .deform import Graph, new_socket
from .shaderfx import Shader


def socket_type(v):
    if isinstance(v, tuple) and len(v) == 3:
        return "NodeSocketVector"
    kind = getattr(v, "type", None)
    return {
        "RGBA": "NodeSocketColor", "VECTOR": "NodeSocketVector", "BUNDLE": "NodeSocketBundle",
    }.get(kind, "NodeSocketFloat")


class Kernel(Shader):
    """A shader function with ordinary, visible sockets in the node editor."""

    def __init__(self, parent, name, inputs):
        tree = bpy.data.node_groups.new(name, parent.t.bl_idname)
        Graph.__init__(self, tree)
        tree["bae_iteration"] = True
        self.parent = parent
        self.bindings = inputs
        for label, source in inputs.items():
            new_socket(tree, label, socket_type(source))
        self.start = materials.node(tree, "NodeGroupInput", -760)
        self.end = materials.node(tree, "NodeGroupOutput", 760)
        self.fps = getattr(parent, "fps", 24.0)
        self.size = getattr(parent, "size", None)
        self.texel = parent.texel
        self.extent = getattr(parent, "extent", None)

    def make(self, name, *args):
        if name == "SeparateColor" and self.t.bl_idname == "CompositorNodeTree":
            n = materials.node(self.t, "CompositorNodeSeparateColor", 0)
            self.wire(args[0], n.inputs[0])
            return n
        return super().make(name, *args)

    def __getitem__(self, label):
        return self.start.outputs[label]

    def returns(self, **results):
        self.output_count = len(results)
        for label, source in results.items():
            new_socket(self.t, label, socket_type(source), True)
            self.wire(source, self.end.inputs[label])
        self.align_nodes()

    def call(self, label, **overrides):
        n = (
            materials.node(self.parent.t, "CompositorNodeGroup", 0)
            if self.t.bl_idname == "CompositorNodeTree"
            else self.parent.make("Group")
        )
        n.node_tree = self.t
        n.label = label
        n.width = 205
        for key, source in self.bindings.items():
            self.parent.wire(overrides.get(key, source), n.inputs[key])
        return n.outputs[: self.output_count]
