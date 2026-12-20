# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy an effect instance, including its graph, controls, keys and labels.

The clipboard keeps one unused graph per effect in memory. Plain control data
can survive editing, deleting the source layer, saving and undoing.
"""

from dataclasses import dataclass

import bpy

from . import animation, clip_store, fx_geometry, keys, materials, model
from . import canvas as ui
from .timing import rate

clipboard = []
archive = None
TAG = "bae_fx_clip"


def value(v):
    if hasattr(v, "to_list"):
        return v.to_list()
    if hasattr(v, "to_dict"):
        return v.to_dict()
    if isinstance(v, (int, str, float, bool)):
        return v
    return tuple(v)


def clip_tree(record):
    tree = bpy.data.node_groups.get(record.tree)
    if tree and tree.get(TAG) == record.token:
        return tree
    return next((t for t in bpy.data.node_groups if t.get(TAG) == record.token), None)


def clear():
    global clipboard, archive
    for record in clipboard:
        tree = clip_tree(record)
        if tree:
            del tree[TAG]
            (fx_geometry.release if record.geometry else materials.release_graph)(tree)
    clipboard = []
    if archive:
        archive.retire()
        archive = None


@dataclass
class Driver:
    axis: int
    expression: str
    targets: list

    @classmethod
    def read(cls, fc):
        d = fc.driver
        targets = []
        for var in d.variables:
            dest = var.targets[0]
            if var.type != "SINGLE_PROP" or not dest.id or dest.id_type != "OBJECT":
                raise ValueError("该效果含原生驱动，请先在节点编辑器里处理驱动")
            targets.append((var.name, dest.id.name, dest.data_path))
        if d.type != "SCRIPTED":
            raise ValueError("该效果的原生驱动类型暂不支持复制")
        return cls(fc.array_index, d.expression, targets)

    def write(self, ch):
        refs = [(name, bpy.data.objects.get(obj), path) for name, obj, path in self.targets]
        if any(not obj for name, obj, path in refs):
            return False
        fc = ch.owner.driver_add(ch.path, self.axis if ch.indexed else -1)
        d = fc.driver
        d.type = "SCRIPTED"
        for v in list(d.variables):
            d.variables.remove(v)
        for name, obj, path in refs:
            var = d.variables.new()
            var.name = name
            var.type = "SINGLE_PROP"
            var.targets[0].id = obj
            var.targets[0].data_path = path
        d.expression = self.expression
        return True


@dataclass
class Parameter:
    key: str
    initial: object
    curves: list
    drivers: list

    @classmethod
    def read(cls, socket, ch):
        frames = []
        for fc in ch.fcurves():
            if not fc.keyframe_points:
                continue
            points = [keys.Point.read(fc.array_index, pt) for pt in fc.keyframe_points]
            frames.append((fc.array_index, fc.extrapolation, points))
        raw = ch.holder[ch.attr] if ch.custom else getattr(ch.holder, ch.attr)
        return cls(socket.identifier, value(raw), frames, [Driver.read(fc) for fc in ch.drivers()])

    def apply(self, socket, ch, scale, offset, ratio=None):
        current = tuple(v * r for v, r in zip(self.initial, ratio)) if ratio else self.initial
        assign(socket, ch, current)
        for axis, extend, samples in self.curves:
            ch.insert(samples[0].t * scale + offset, axis)
            fc = ch.fcurves(axis)[0]
            fc.extrapolation = extend
            fc.keyframe_points.add(len(samples) - 1)
            for src, p in zip(samples, fc.keyframe_points):
                src.write(p, src.t * scale + offset, scale, ratio[axis] if ratio else 1.0, src)
            fc.update()
        for d in self.drivers:
            if not d.write(ch):
                ui.status["text"] = "控件来源已被删除，保留复制时的数值"


def assign(socket, ch, raw):
    if ch.custom:
        ch.holder[ch.attr] = raw
        ch.owner.update_tag()
    else:
        setattr(ch.holder, ch.attr, raw)


def parameters(n):
    from . import fx_mix, temporal

    ports = {i.identifier: i for i in n.node_tree.interface.items_tree if i.item_type == "SOCKET"}
    for socket in n.inputs:
        if socket.is_linked or socket.hide_value and socket.name != fx_mix.AMOUNT:
            continue
        port = ports.get(socket.identifier)
        if not port or not hasattr(port, "default_value"):
            continue
        ch = materials.make_control(socket, "default_value", socket.name, socket.type, port)
        if ch:
            # The input on a scheduled effect is itself driven by an animated
            # property on the material. Copy the control, not the relay driver.
            if n.node_tree.get("bae_temporal"):
                temporal.control(n, ch)
            yield socket, port, ch


def reset(n, obj=None):
    """Reset exposed properties. Keep the user's edited graph and linked inputs."""
    if fx_geometry.geometry(n):
        fx_geometry.reset(n)
        return False
    if n.node_tree.get("bae_curves") or n.node_tree.get("bae_lumetri"):
        from . import tonality

        tonality.reset(n.node_tree)
        n["bae_pencil"] = False
        for name in list(n.keys()):
            if name.startswith("bae_curve_selected") or name == "bae_lumetri_selection":
                del n[name]
    if n.node_tree.get("bae_icc"):
        from . import icc_fx

        icc_fx.reset(n)
    if n.node_tree.get("bae_local_data") == "GRAIN_STATS":
        n.node_tree["bae_data_key"] = ""
        if "bae_grain_ready" in n:
            del n["bae_grain_ready"]
    if n.node_tree.get("bae_lumetri"):
        from . import color_tables, grade_lut

        for slot in grade_lut.SLOTS:
            color_tables.reset(n, slot)
    if n.node_tree.get("bae_table"):
        from . import color_tables

        color_tables.reset(n)
    if obj and n.node_tree.get("bae_inputs"):
        from . import references

        scene = references.scene_of(obj)
        for i in range(len(references.slots(n))):
            references.choose(scene, obj, n, i, references.fallback(n, i), force=True)
    for socket, port, ch in parameters(n):
        if ch.drivers():
            continue
        ch.disable()
        assign(socket, ch, value(port.default_value))
    paths = [key for key in n.keys() if key.startswith("bae_target_")]
    for key in paths:
        del n[key]
    n.id_data.update_tag()
    return bool(paths)


@dataclass
class Record:
    origin: str
    fps: float
    tree: str
    token: str
    kind: str
    label: str
    muted: bool
    attrs: dict
    ports: list
    geometry: bool = False

    @classmethod
    def capture(cls, scene, row, n, snapshot):
        if fx_geometry.geometry(n):
            return fx_geometry.capture(cls, scene, row, n, snapshot)
        ports = [Parameter.read(socket, ch) for socket, _, ch in parameters(n)]
        attrs = {
            k: value(v)
            for k, v in n.items()
            if k not in {"bae_fx", "kind", "order", "bae_curve_key", "_RNA_UI"}
        }
        tree = n.node_tree
        token = ""
        if snapshot:
            tree = materials.clone_graph(tree)
            token = model.unique()
            tree.name = ".剪贴板 · " + token
            tree[TAG] = token
        return cls(row.name, rate(scene), tree.name, token, n["kind"], n.label, n.mute, attrs, ports)

    def original(self):
        if self.token and archive:
            archive.ensure()
        tree = clip_tree(self) if self.token else bpy.data.node_groups.get(self.tree)
        if not tree:
            raise ValueError("剪贴板里的效果已经失效，请重新复制")
        return tree

    def times(self):
        for port in self.ports:
            for axis, ext, points in port.curves:
                if points:
                    yield points[0].t
        if self.geometry:
            from . import warp

            obj = warp.data_object(self.original())
            b = animation.bag(obj.data) if obj else None
            if b:
                for fc in b.fcurves:
                    if fc.keyframe_points:
                        yield fc.keyframe_points[0].co.x
        bag = animation.bag(self.original())
        if bag:
            for fc in bag.fcurves:
                if fc.keyframe_points:
                    yield fc.keyframe_points[0].co.x

    def put(self, scene, row, target, created, first):
        from . import effect_time, fx_mix, references

        tree = materials.clone_graph(self.original())
        if TAG in tree:
            del tree[TAG]
        if self.token:
            tree.name = self.label or "粘贴效果"
        typ = "CompositorNodeGroup" if target.bl_idname == "CompositorNodeTree" else "ShaderNodeGroup"
        n = materials.node(target, typ, 0)
        n.node_tree = tree
        n["kind"] = self.kind
        n["bae_fx"] = model.unique()
        created.append((row, n["bae_fx"]))
        n.label = self.label
        n.width = 190
        n.mute = self.muted
        for k, v in self.attrs.items():
            n[k] = v
        if self.origin != row.name:
            if fx_mix.refs(n):
                n[fx_mix.REFS] = ""
                ui.status["text"] = "已粘贴效果，蒙版引用需在目标图层上重新选择"
            for k in list(n.keys()):
                if k.startswith("bae_target_"):
                    del n[k]
        scale = rate(scene) / self.fps
        offset = scene.frame_current + scene.frame_subframe - scale * first if first is not None else 0.0
        if first is not None and (offset or scale != 1):
            bag = animation.bag(tree)
            if bag:
                for fc in bag.fcurves:
                    for key in fc.keyframe_points:
                        src = keys.Point.read(fc.array_index, key)
                        src.write(key, src.t * scale + offset, scale, 1.0, src)
                    fc.update()
        if tree.get("bae_temporal"):
            from . import temporal

            temporal.init(row.obj.active_material, n)
        params = {param.key: param for param in self.ports}
        for socket, port, ch in parameters(n):
            if param := params.get(socket.identifier):
                param.apply(socket, ch, scale, offset)
        if tree.get("bae_local_data"):
            row.obj["bae_local_data"] = True
            tree["bae_data_key"] = ""
        if tree.get("bae_clock"):
            effect_time.initialize(row.obj, n)
        if tree.get("bae_inputs"):
            for slot, _ in enumerate(references.slots(n)):
                source = references.uid(n, slot)
                if (
                    source == row.name
                    or source not in {references.LOCAL, references.NONE}
                    and not scene.bae.layers.get(source)
                ):
                    n["bae_source_" + str(slot)] = references.fallback(n, slot)
            references.refresh(scene, row.obj, n)
        return n


def copy(scene, row, selected):
    global clipboard, archive
    initial = clip_store.ids()
    records = []
    try:
        for n in selected:
            records.append(Record.capture(scene, row, n, True))
    except Exception:
        clip_store.discard(clip_store.ids() - initial)
        raise
    from . import layer_clip

    layer_clip.clear()
    clear()
    clipboard = records
    archive = clip_store.Archive(clip_store.ids() - initial, {clip_tree(r).session_uid for r in records})
    keys.clipboard = None


def prepare(row, trees):
    from . import bounds

    obj = row.obj
    if not obj or row.locked:
        raise ValueError("请选择可编辑的画面图层")
    target = materials.tree_for(obj)
    if not target:
        raise ValueError("目标图层没有可用的图像效果控件")
    if any(tree.bl_idname != target.bl_idname for tree in trees):
        raise ValueError("请选择相同类型的图层。普通效果和调整图层使用不同的节点编辑器")
    if not obj.get("bae_adjust_tree"):
        if not target.nodes.get("BA.Surface") or not (
            target.nodes.get("BA.Image") or target.nodes.get("BA.Info")
        ):
            raise ValueError("目标图层需要 Blender AE 的基础材质")
        if any(t.get("bae_filter") for t in trees) and not bounds.rectangular(obj):
            if any(t.get("bae_temporal") for t in trees):
                raise ValueError("时间效果需要平面素材")
    return target


def pasted_order(previous, built):
    """Replace an unambiguous single instance in place. Independently
    authored custom groups must never displace one another."""
    swaps = {}
    removals = []
    for old in previous:
        kind = old.get("kind")
        if not kind or kind == "CUSTOM" or sum(n.get("kind") == kind for n in previous) != 1:
            continue
        clone = next((n for n in built if n.get("kind") == kind), None)
        if clone:
            swaps[old] = clone
            removals.append(old["bae_fx"])
    return ([swaps.get(n, n) for n in previous] + [n for n in built if n not in swaps.values()], removals)


def insert(scene, targets, records, *, duplicate=False):
    from . import deform, fx_mix, paths

    if not records:
        raise ValueError("没有可粘贴的效果")
    trees = [rec.original() for rec in records if not rec.geometry]
    plans = []
    for row in targets:
        for rec in records:
            if rec.geometry:
                fx_geometry.validate(row, rec)
        plans.append((row, prepare(row, trees) if trees else None))
    first = None if duplicate else min((t for rec in records for t in rec.times()), default=None)
    created = []
    result = {}
    removals = []
    try:
        for row, target in plans:
            previous = materials.effects(row.obj)
            original = [m for m in row.obj.modifiers if fx_geometry.managed(m)]
            geo = [
                (rec, fx_geometry.put(scene, row, rec, created, first)) for rec in records if rec.geometry
            ]
            if geo:
                removals.extend((row, uid) for uid in fx_geometry.arrange(row, original, geo, duplicate))
            image_records = [rec for rec in records if not rec.geometry]
            built = [rec.put(scene, row, target, created, first) for rec in image_records]
            result[row.name] = [fx_geometry.key(m) for _, m in geo] + [n["bae_fx"] for n in built]
            if not built:
                continue
            if duplicate:
                order = []
                for n in previous:
                    order.append(n)
                    for rec, clone in zip(image_records, built):
                        if rec.tree == n.node_tree.name and clone not in order:
                            order.append(clone)
            else:
                order, replace = pasted_order(previous, built)
                removals.extend((row, uid) for uid in replace)
            for i, n in enumerate(order):
                n["order"] = i
            mask = deform.mask_node(row.obj)
            if mask and any(fx_mix.refs(n) or n.node_tree.get("bae_paths") for n in built):
                paths.migrate(row.obj, mask, False)
                if any(n.node_tree.get("bae_guide") for n in built):
                    paths.ensure_guide(row.obj, mask)
                paths.rebuild(row.obj, mask)
            else:
                materials.rewire(row.obj, order)
            if any(
                n.node_tree.get("bae_span_clock") or n["kind"].startswith(("MARK_", "BELOW_"))
                for n in built
            ):
                from . import markers

                row.obj["bae_behavior"] = True
                markers.sync(scene, row)
    except Exception:
        for row, key in reversed(created):
            materials.change(row.obj, key, "delete")
        raise
    # Keep the originals intact until all destinations have accepted
    # every incoming graph, link, mask and parameter.
    for row, uid in removals:
        materials.change(row.obj, uid, "delete")
    return result
