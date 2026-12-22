# SPDX-License-Identifier: GPL-3.0-or-later
"""Native 5.3 action slots only. Never access another object's slot by index."""

import math
from dataclasses import dataclass

from bpy_extras.anim_utils import animdata_get_channelbag_for_assigned_slot

EPSILON = 0.0001


def bag(owner):
    data = owner.animation_data if owner else None
    if data and data.action and data.action_slot:
        return animdata_get_channelbag_for_assigned_slot(data)
    return None


def isolate(owner):
    """Keep the same slot, including for multi-slot native actions."""
    data = owner.animation_data if owner else None
    if not data or not data.action or data.action.users < 2:
        return
    slot = data.action_slot.identifier if data.action_slot else None
    data.action = data.action.copy()
    if slot:
        data.action_slot = data.action.slots.get(slot)


def owners(obj):
    if not obj:
        return
    yield obj
    if plane := obj.get("bae_2d_transform"):
        yield plane
    if obj.get("bae_adjust_tree"):
        from . import adjustment

        t = adjustment.tree(obj)
        if t:
            yield t
            for n in t.nodes:
                if n.get("bae_fx") and n.node_tree:
                    yield n.node_tree
    if obj.data and obj.data.users == 1:
        yield obj.data
        if getattr(obj.data, "shape_keys", None):
            yield obj.data.shape_keys
    for m in obj.modifiers:
        if m.type == "NODES" and m.node_group and m.node_group.users == 1 and m.node_group.animation_data:
            yield m.node_group
        if m.type == "NODES" and m.node_group and m.node_group.nodes.get("BA.WarpPoints"):
            from . import warp

            source = warp.data_object(m.node_group)
            if source:
                yield source.data
    seen = set()
    for slot in obj.material_slots:
        m = slot.material
        # The object's own Set Material nodes count as users, yet do not
        # make this material shared with another layer.
        own = 0
        if m and m.users > 1:
            for mod in obj.modifiers:
                if mod.type != "NODES" or not mod.node_group or mod.node_group.users != 1:
                    continue
                candidates = (
                    (mod.node_group.nodes.get("BA.SimMaterial"),)
                    if mod.node_group.get("bae_geometry_simulation")
                    else mod.node_group.nodes
                )
                own += sum(
                    1
                    for n in candidates
                    if n
                    and n.bl_idname == "GeometryNodeSetMaterial"
                    and n.inputs["Material"].default_value == m
                )
        if m and m.users == 1 + own and m not in seen:
            seen.add(m)
            yield m
            if m.node_tree:
                yield m.node_tree
                for n in m.node_tree.nodes:
                    if (
                        n.get("bae_fx")
                        and n.node_tree
                        and (n.node_tree.users == 1 or "bae_initial_ports" in n.node_tree)
                    ):
                        yield n.node_tree


def curves(obj):
    for owner in owners(obj):
        b = bag(owner)
        if b:
            yield from b.fcurves


def transform_keys(obj, pivot, scale=1.0, delta=0.0):
    if not obj or (not delta and scale == 1):
        return
    for owner in owners(obj):
        isolate(owner)
        b = bag(owner)
        if not b:
            continue
        for fc in b.fcurves:
            if fc.modifiers:
                from . import motion_curves

                motion_curves.retime(fc, pivot, scale, delta)
            if scale < 0:
                from .keys import Point

                points = [(k.co.x, Point.read(fc.array_index, k)) for k in fc.keyframe_points]
                # The interpolation belongs to the segment leaving a key. That
                # is the previous segment after reversing; handles swap sides.
                for i, k in enumerate(fc.keyframe_points):
                    j = len(points) - 1 - i
                    time, point = points[j]
                    point.write(k, pivot + (time - pivot) * scale + delta, scale, 1, points[j - 1][1])
                fc.update()
                continue
            for k in fc.keyframe_points:
                x, left, right = k.co.x, k.handle_left.x, k.handle_right.x
                k.co.x = pivot + (x - pivot) * scale + delta
                k.handle_left.x = pivot + (left - pivot) * scale + delta
                k.handle_right.x = pivot + (right - pivot) * scale + delta
            fc.update()
        owner.update_tag()


def anchor_info(obj):
    for m in obj.modifiers:
        if m.type == "NODES" and m.node_group and m.node_group.get("bae_anchor"):
            return m, m.node_group["bae_anchor"]
    return None, None


@dataclass
class Channel:
    holder: object
    attr: str
    label: str
    indices: tuple = (0,)
    factor: float = 1.0
    step: float = 0.01
    unit: str = ""
    lower: float = -1e6
    upper: float = 1e6
    indexed: bool = False
    custom: bool = False
    integer: bool = False
    is_color: bool = False
    boolean: bool = False
    choices: tuple = ()
    section: str = ""
    keyable: bool = True
    added: bool = False

    @property
    def owner(self):
        return self.holder.id_data

    @property
    def path(self):
        if self.custom:
            prefix = "" if self.holder == self.owner else self.holder.path_from_id()
            return prefix + '["' + self.attr + '"]'
        return self.holder.path_from_id(self.attr)

    def values(self):
        raw = self.holder[self.attr] if self.custom else getattr(self.holder, self.attr)
        return [self.factor * (raw[i] if self.indexed else raw) for i in self.indices]

    def set(self, i, shown):
        if not math.isfinite(shown):
            raise ValueError("请输入有效数字")
        val = max(self.lower, min(self.upper, shown)) / self.factor
        if self.integer:
            val = round(val)
        if self.boolean:
            val = bool(round(val))
        if self.custom:
            if self.indexed:
                self.holder[self.attr][i] = val
            else:
                self.holder[self.attr] = val
            self.owner.update_tag()
        elif self.indexed:
            getattr(self.holder, self.attr)[i] = val
        else:
            setattr(self.holder, self.attr, val)

    def drivers(self, index=None):
        data = self.owner.animation_data
        if not data or not data.drivers:
            return []
        path = self.path
        return [
            f
            for f in data.drivers
            if f.data_path == path
            and f.array_index in self.indices
            and (index is None or f.array_index == index)
        ]

    def fcurves(self, index=None):
        b = bag(self.owner)
        if not b:
            return []
        return [
            fc
            for fc in b.fcurves
            if fc.data_path == self.path
            and fc.array_index in self.indices
            and (index is None or fc.array_index == index)
        ]

    def times(self):
        return sorted({round(k.co.x, 4) for f in self.fcurves() for k in f.keyframe_points})

    def insert(self, frame, index=None):
        if not self.keyable:
            return
        isolate(self.owner)
        # Replacing a key must keep the user's easing or hold setting.
        existing = {fc.array_index: pt.interpolation for fc, pt in self.keys_at(frame)}
        for i in self.indices if index is None else [index]:
            self.owner.keyframe_insert(data_path=self.path, index=i if self.indexed else -1, frame=frame)
        for fc in self.fcurves(index):
            for k in fc.keyframe_points:
                if abs(k.co.x - frame) < EPSILON:
                    k.interpolation = existing.get(
                        fc.array_index, "CONSTANT" if self.boolean or self.choices else "LINEAR"
                    )
            fc.update()

    def auto(self, frame, index):
        armed = self.fcurves()
        if not armed:
            return
        # A combined stopwatch keys the entire vector. Individually armed axes stay separate.
        animated = {fc.array_index for fc in armed}
        if len(animated) == len(self.indices):
            self.insert(frame)
        elif index in animated:
            self.insert(frame, index)

    def disable(self, index=None):
        isolate(self.owner)
        b = bag(self.owner)
        for fc in self.fcurves(index):
            b.fcurves.remove(fc)
        self.owner.update_tag()

    def toggle(self, frame, index=None):
        if self.fcurves(index):
            self.disable(index)
        else:
            self.insert(frame, index)

    def keys_at(self, t):
        return [
            (fc, pt) for fc in self.fcurves() for pt in fc.keyframe_points if abs(t - pt.co.x) < EPSILON
        ]

    def delete(self, t):
        isolate(self.owner)
        b = bag(self.owner)
        for fc, k in self.keys_at(t):
            fc.keyframe_points.remove(k)
            if not fc.keyframe_points:
                b.fcurves.remove(fc)
            else:
                fc.update()
        self.owner.update_tag()

    def move(self, start, target):
        if abs(start - target) < EPSILON:
            return False
        isolate(self.owner)
        if self.keys_at(target):
            return False
        keys = self.keys_at(start)
        for fc, pt in keys:
            x, lh, rh = pt.co.x, pt.handle_left.x, pt.handle_right.x
            d = target - x
            pt.co.x = target
            pt.handle_left.x, pt.handle_right.x = lh + d, rh + d
            fc.update()
        self.owner.update_tag()
        return bool(keys)

    def ease(self, time, interpolation):
        isolate(self.owner)
        for fc, pt in self.keys_at(time):
            pt.interpolation = interpolation
            if interpolation == "BEZIER":
                pt.handle_left_type = pt.handle_right_type = "AUTO_CLAMPED"
            fc.update()
        self.owner.update_tag()


def channels(row):
    obj = row.obj if row else None
    if not obj:
        return {}

    if row.kind == "SHOT" and row.shot_camera:
        # The shot row exposes the native camera action, never a second copy.
        camera = row.shot_camera
        ref = row.id_data.bae.layers.get(camera.get("bae_id", ""))
        if ref and ref.kind == "CAMERA" and ref.obj == camera:
            if ref.locked:
                return {}
            data = channels(ref)
            result = {key: data[key] for key in ("P", "R", "T") if key in data}
            for ch in result.values():
                ch.label = "相机" + ch.label
            return result

    def with_time(channels):
        from . import levels

        if levels.LEVEL in obj and levels.present(row):
            channels["D"] = Channel(
                obj, levels.LEVEL, "音频电平", step=0.1, unit=" dB", lower=-96, upper=12, custom=True
            )
        if row.remap:
            channels["M"] = Channel(
                obj, "bae_seconds", "时间重映射", step=0.01, unit="s", lower=0, custom=True
            )
        return channels

    if row.kind == "SOUND":
        return with_time({"T": Channel(obj, "color", "音量", (3,), 100, 0.5, "%", 0, 100, True)})
    if row.kind == "ADJUST" and obj.type != "MESH":
        return {"T": Channel(obj, "color", "不透明度", (3,), 100, 0.5, "%", 0, 100, True)}
    xyz = (0, 1, 2)
    transform = obj
    xy = xyz
    flat = False
    if row.is_2d:
        from . import layer_space, model

        transform = layer_space.transform(row)
        xy = (0, 1)
        flat = row.kind in model.CARDS
    result = {}
    mod, key = anchor_info(obj)
    if mod:
        socket = getattr(mod.properties.inputs, key, None)
        if socket:
            result["A"] = Channel(socket, "value", "锚点", (0, 1) if flat else xyz, 1, 0.01, "m", indexed=True)
    result["P"] = Channel(transform, "location", "位置", xy, 1, 0.01, "m", indexed=True)
    if transform.rotation_mode not in {"QUATERNION", "AXIS_ANGLE"}:
        result["R"] = Channel(
            transform, "rotation_euler", "旋转", (2,) if flat else xyz, 180 / math.pi, 0.5, "°", indexed=True
        )
    result["S"] = Channel(transform, "scale", "缩放", xy if flat else xyz, 100, 0.5, "%", indexed=True)
    if obj.type == "FONT":
        result["L"] = Channel(obj.data, "space_character", "字间距", step=0.005, lower=0, upper=10)
        scene = row.id_data
        px = scene.render.resolution_x / scene.bae.width
        result["text:size"] = Channel(
            obj.data, "size", "字号", factor=px, unit=" px", step=1, lower=0.1, upper=100000
        )
        result["text:leading"] = Channel(
            obj.data, "space_line", "行距", factor=100, unit="%", step=1, lower=0, upper=1000
        )
        result["text:word"] = Channel(
            obj.data, "space_word", "词距", factor=100, unit="%", step=1, lower=0, upper=1000
        )
        if obj.data.text_boxes:
            result["text:width"] = Channel(
                obj.data.text_boxes[0], "width", "段落宽度", factor=px, unit=" px", step=2, lower=0, upper=100000
            )
    if row.kind == "FIELD" and obj.field:
        result["T"] = Channel(obj.field, "strength", "力场强度", step=0.1)
    elif row.kind == "LIGHT":
        if obj.data.type == "SUN":
            result["T"] = Channel(obj.data, "energy", "强度", step=0.05, unit="W/m²", lower=0)
        else:
            result["T"] = Channel(obj.data, "energy", "功率", step=2, unit="W", lower=0)
    elif row.kind == "CAMERA":
        if obj.data.type == "ORTHO":
            result["T"] = Channel(obj.data, "ortho_scale", "正交比例", step=.025, unit="m", lower=.001)
        else:
            result["T"] = Channel(obj.data, "lens", "焦距", step=0.25, unit="mm", lower=1)
    elif row.kind not in {"NULL", "FIELD"} and obj.active_material and obj.active_material.get("bae"):
        result["T"] = Channel(obj, "color", "不透明度", (3,), 100, 0.5, "%", 0, 100, True)
    with_time(result)
    if obj.type == "MESH":
        from . import deform

        result.update(deform.pin_channels(obj))
        result.update(deform.mask_channels(obj))
    return result


def resolve(row, tag):
    if tag == "motion_fill":
        return Channel(
            row.obj, "color", "填充颜色", (0, 1, 2, 3), lower=0, upper=1, indexed=True, is_color=True
        )
    if tag.startswith("warp:"):
        from . import warp

        key, number = tag[5:].rsplit(":", 1)
        m = row.obj.modifiers.get(key)
        if m and m.type == "NODES" and m.node_group and m.node_group.get("bae_grid"):
            return warp.channel(m, int(number))
        return None
    if tag.startswith("rig:"):
        from .physics import rig_controls

        return dict(rig_controls(row.obj)).get(tag)
    if tag.startswith("au:"):
        from . import audiofx

        return dict(audiofx.controls(row.obj)).get(tag)
    if tag.startswith("ctrl:"):
        from . import expressions

        return dict(expressions.controls(row.obj)).get(tag)
    if tag.startswith(("fx:", "mod:")):
        from .materials import controls

        return dict(controls(row.obj)).get(tag)
    return channels(row).get(tag)
