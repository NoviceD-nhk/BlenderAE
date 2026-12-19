# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable subgroups for computations repeated within one effect."""

import bpy

from . import materials
from .deform import Graph, new_socket
from .shaderfx import Shader


def socket_type(v):
    kind = getattr(v, "type", None)
    return {"RGBA": "NodeSocketColor", "VECTOR": "NodeSocketVector"}.get(kind, "NodeSocketFloat")


class Kernel(Shader):
    """A shader function with ordinary, visible sockets in the node editor."""

    def __init__(self, parent, name, inputs):
        tree = bpy.data.node_groups.new(name, "ShaderNodeTree")
        Graph.__init__(self, tree)
        tree["bae_iteration"] = True
        self.parent = parent
        self.bindings = inputs
        for label, source in inputs.items():
            new_socket(tree, label, socket_type(source))
        self.start = materials.node(tree, "NodeGroupInput", -760)
        self.end = materials.node(tree, "NodeGroupOutput", 760)
        self.fps = getattr(parent, "fps", 24.0)
        self.size = parent.size
        self.texel = parent.texel
        self.extent = parent.extent

    def __getitem__(self, label):
        return self.start.outputs[label]

    def returns(self, **results):
        self.output_count = len(results)
        for label, source in results.items():
            new_socket(self.t, label, socket_type(source), True)
            self.wire(source, self.end.inputs[label])
        self.align_nodes()

    def call(self, label, **overrides):
        n = self.parent.make("Group")
        n.node_tree = self.t
        n.label = label
        n.width = 205
        for key, source in self.bindings.items():
            self.parent.wire(overrides.get(key, source), n.inputs[key])
        return n.outputs[: self.output_count]
