# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference a raw layer, mask or effect output inside a compositor effect."""

from types import SimpleNamespace

import bpy

from . import bounds, deform, materials, references, sampling, uv_shader


def empty():
    t = bpy.data.node_groups.new("蒙版图层", "CompositorNodeTree")
    t["bae_sampler"] = True
    t["bae_external"] = True
    deform.new_socket(t, "采样坐标", "NodeSocketVector")
    deform.new_socket(t, "图层画面", "NodeSocketColor")
    deform.new_socket(t, "颜色", "NodeSocketVector", True)
    deform.new_socket(t, "透明度", output=True)
    materials.node(t, "NodeGroupInput", -1900, 0, "Input")
    materials.node(t, "NodeGroupOutput", 660, 0, "Output")
    return t


def tap(g, slot):
    node = materials.node(g.t, "CompositorNodeGroup", 0)
    if not hasattr(g, "blank_sources"):
        g.blank_sources = {}
    if slot not in g.blank_sources:
        g.blank_sources[slot] = empty()
    node.node_tree = g.blank_sources[slot]
    g.wire(g.start.outputs[0], node.inputs[1])
    return node


class Source(uv_shader.Surface):
    def __init__(self, t, src, level):
        inp = t.nodes["BA.Input"].outputs
        super().__init__(t, deform.Graph(t), SimpleNamespace(objects=[src]), inp[0], inp[1])
        self.level = level
        self.solid = self.new("ShaderNodeValue").outputs[0]
        self.solid.default_value = 1

    def read(self, scope, sock):
        # Layer references precede transform opacity and track mattes.
        n = sock.node
        if scope.tree == self.root:
            if n.name == "BA.Info" and sock.name == "Alpha":
                return self.solid
            if n.name in ("BA.Matte", "BA.LayerOpacity", "BA.TextFade", "BA.ShadowBlend"):
                return self.input(scope, n.inputs[0])
        return super().read(scope, sock)

    def input(self, scope, sock):
        if scope.tree == self.root and self.level < 3:
            if (
                sock.node.name in ("BA.Image", "BA.Flat") and sock == sock.node.inputs[0]
            ) or sock.name == "效果坐标":
                return self.uv
        return super().input(scope, sock)

    def apply(self, local):
        scope = uv_shader.Scope(self.root)
        if local:
            color, alpha = self.lookup(self.image, self.uv)
        elif self.level >= 3:
            color = self.input(scope, self.root.nodes["BA.Surface"].inputs[0])
            alpha = self.input(scope, self.root.nodes["BA.Opacity"].inputs[0])
        else:
            src = self.root.nodes.get("BA.Flat") or self.root.nodes.get("BA.Image")
            if src:
                color, alpha = (self.output(scope, s) for s in src.outputs[:2])
            else:
                color = self.output(scope, self.root.nodes["BA.Info"].outputs["Color"])
                alpha = self.solid
            if self.level == 2 and (mask := self.root.nodes.get("BA.Mask")):
                alpha = self.g.op("MULTIPLY", alpha, self.output(scope, mask.outputs[0]))
        alpha = self.g.op("MULTIPLY", alpha, bounds.clipping(self.t, self.uv), clamp=True)
        end = self.t.nodes["BA.Output"]
        self.wire(color, end.inputs[0])
        self.wire(alpha, end.inputs[1])


def choose(scene, obj, fx, slot, source, level, force):
    row = scene.bae.layers.get(source) if scene else None
    if source not in {references.NONE, references.LOCAL} and not (
        row and row.obj and materials.surface_tree(row.obj)
    ):
        source = references.fallback(fx, slot)
    local = source == references.LOCAL
    src = None if source == references.NONE else obj if local else row.obj
    if src is None or local:
        level = 1
    elif level == 3 and references.contains(scene, src, obj, set()):
        raise ValueError("图层之间的效果引用不能形成循环")
    sig = source if not src or local else references.source_signature(obj, src, level)
    key = f"bae_ref_sig_{slot}"
    if not force and fx.get(key) == sig and references.uid(fx, slot) == source:
        return
    taps = [n for n in fx.node_tree.nodes if n.get("bae_remote") == slot]
    if not taps:
        return
    group = empty()
    w, h = obj.get("bae_size", (1, 1))
    sw, sh = src.get("bae_size", (w, h)) if src else (w, h)
    if src:
        try:
            group.name = "图层来源 · " + src.name
            Source(group, src, level).apply(local)
        except Exception:
            sampling.cleanup([group])
            raise
    old = {n.node_tree for n in taps}
    for n in taps:
        n.node_tree = group
    for n in fx.node_tree.nodes:
        if n.get("bae_ratio") == slot:
            n.inputs[1].default_value = (w / max(sw, 1e-7), h / max(sh, 1e-7), 1)
    if present := fx.node_tree.nodes.get(f"BA.InputPresent.{slot}"):
        present.outputs[0].default_value = 1 if src else 0
    fx[key] = sig
    fx[f"bae_source_{slot}"] = source
    fx[f"bae_mode_{slot}"] = level
    sampling.cleanup(old)
    fx.id_data.update_tag()
