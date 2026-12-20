# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer clipboard. Snapshots are unlinked and never become scene objects.

Blender IDs may be replaced by undo. Keep session IDs, not RNA wrappers. A
snapshot shares immutable footage and precomp sources. Its object, materials,
node controls, actions, mask paths and pin geometry are independent.
"""

import json
from dataclasses import dataclass

import bpy

from . import (
    adjustment,
    animation,
    audiofx,
    clip_store,
    engine,
    expressions,
    markers,
    materials,
    model,
    references,
)
from .timing import nearest, rate

TAG = "bae_clip_layer"
SOUND = "bae_clip_sound"
clipboard = None


def clear():
    global clipboard
    if clipboard:
        previous, clipboard = clipboard, None
        previous.archive.retire()


def relink(objects, *, destination=None):
    """Reconnect parents, native constraints and managed drivers as a set."""
    for obj in objects.values():
        if obj.parent in objects:
            obj.parent = objects[obj.parent]
        elif destination and obj.parent and obj.parent not in destination:
            obj.parent = None
            obj.matrix_parent_inverse.identity()
        for holder in (*obj.modifiers, *obj.constraints):
            for attr in ("target", "object", "mirror_object", "offset_object"):
                link = getattr(holder, attr, None)
                if isinstance(link, bpy.types.Object) and link in objects:
                    setattr(holder, attr, objects[link])
        for owner in animation.owners(obj):
            data = owner.animation_data
            if not data:
                continue
            for curve in list(data.drivers):
                lost = False
                for var in curve.driver.variables:
                    for target in var.targets:
                        if target.id in objects:
                            target.id = objects[target.id]
                        elif (
                            destination is not None
                            and expressions.binding(curve)
                            and (not target.id or target.id not in destination)
                        ):
                            lost = True
                if lost:
                    expressions.disconnect(owner, curve)


def reconnect(scene, ids):
    """Reconnect layer selectors after all destination layer IDs exist."""
    rows = scene.bae.layers
    for uid in ids.values():
        row = rows[uid]
        matte = ids.get(row.matte_id, row.matte_id)
        row.matte_id = matte if matte in rows else ""
        if not row.matte_id:
            row.matte_mode = "NONE"
        controllers = expressions.stack(row.obj)
        for item in controllers:
            if item.get("layer"):
                ref = ids.get(item["layer"], item["layer"])
                item["layer"] = ref if ref in rows else ""
        if controllers:
            expressions.save(row.obj, controllers)
        for fx in materials.effects(row.obj):
            for slot, _ in enumerate(references.slots(fx)):
                old = references.uid(fx, slot)
                ref = ids.get(old, old)
                if ref not in {references.LOCAL, references.NONE} and ref not in rows:
                    ref = references.fallback(fx, slot)
                fx[f"bae_source_{slot}"] = ref
    for uid in ids.values():
        obj = rows[uid].obj
        for fx in materials.effects(obj):
            for slot, _ in enumerate(references.slots(fx)):
                references.choose(
                    scene, obj, fx, slot, references.uid(fx, slot), references.mode(fx, slot), force=True
                )


@dataclass
class Record:
    uid: str
    name: str
    token: str
    fields: dict
    source: int
    sound: bool

    @classmethod
    def capture(cls, scene, row):
        fields = engine.layer_state(row)
        uid = model.unique()
        clone = engine.copy_object(row.obj)
        clone.name = ".剪贴板 · " + uid
        clone[TAG] = uid
        clone["bae_id"] = uid
        if row.kind == "ADJUST":
            t = adjustment.copy_tree(adjustment.tree(row.obj))
            t["bae_adjust"] = uid
            clone["bae_adjust_tree"] = t.name
        strip = engine.sound_strip(scene, row)
        if strip:
            from . import audio_time

            clone[SOUND] = audio_time.original(strip.sound)
        src = row.source.session_uid if row.source else 0
        record = cls(row.name, row.obj.name, uid, fields, src, bool(strip))
        return record, clone

    def timing(self, row, scale, at):
        old = self.fields
        offset = at - old["first"] * scale if at is not None else 0.0
        row.first = nearest(old["first"] * scale + offset)
        row.end = max(row.first + 1, nearest(old["end"] * scale + offset))
        row.origin = old["origin"] * scale + offset
        row.media_length = old["media_length"] * scale
        if scale != 1 and row.obj.get(markers.KEY):
            marks = markers.read(row.obj)
            for m in marks:
                m["time"] *= scale
                m["duration"] *= scale
            row.obj[markers.KEY] = json.dumps(marks, ensure_ascii=False, separators=(",", ":"))
        animation.transform_keys(row.obj, 0.0, scale, offset)


@dataclass
class Buffer:
    fps: float
    layers: list
    archive: clip_store.Archive

    def resolve(self, scene):
        from . import project

        self.archive.ensure()
        objects = {o.get(TAG): o for o in bpy.data.objects if o.get(TAG)}
        sources = {s.session_uid: s for s in bpy.data.scenes}
        resolved = []
        for item in self.layers:
            obj = objects.get(item.token)
            source = sources.get(item.source)
            if not obj or item.source and not source or item.sound and not obj.get(SOUND):
                raise ValueError("图层剪贴板中的素材已不可用，请重新复制")
            if source and project.depends_on(source, scene):
                raise ValueError("合成不能嵌套自身或其上级合成")
            if item.fields["kind"] == "ADJUST" and not adjustment.tree(obj):
                raise ValueError("调整图层的效果已不可用，请重新复制")
            resolved.append((item, obj, source))
        return resolved


def copy(scene, *, cut=False):
    from . import fx_clip, keys

    global clipboard
    picked = model.picked(scene)
    if not picked:
        raise ValueError("请选择要剪切或复制的图层")
    initial = clip_store.ids()
    records, objects = [], {}
    try:
        for row in picked:
            data, obj = Record.capture(scene, row)
            records.append(data)
            objects[row.obj] = obj
        relink(objects)
    except Exception:
        clip_store.discard(clip_store.ids() - initial)
        raise
    owned = clip_store.ids() - initial
    clear()
    fx_clip.clear()
    keys.clipboard = None
    roots = {obj.session_uid for obj in objects.values()}
    roots.update(adjustment.tree(obj).session_uid for obj in objects.values() if obj.get("bae_adjust_tree"))
    clipboard = Buffer(rate(scene), records, clip_store.Archive(owned, roots))
    if cut:
        for record in records:
            engine.delete(scene, scene.bae.layers[record.uid])
    return len(records)


def paste(scene, *, at=None):
    if not clipboard:
        raise ValueError("请先复制或剪切图层")
    from . import compositions

    resolved = clipboard.resolve(scene)
    scale = rate(scene) / clipboard.fps
    p = scene.bae
    selected = [r.name for r in model.selection(scene)]
    index = p.layers.find(selected[0]) if selected else 0
    previous = [r.name for r in model.picked(scene)]
    focus = p.focus
    objects, ids = {}, {}
    try:
        for record, original, source in resolved:
            obj = engine.copy_object(original)
            del obj[TAG]
            if SOUND in obj:
                del obj[SOUND]
            obj.name = record.name
            objects[original] = obj
            row = engine.insert_copy(scene, obj, index, record.fields, source)
            uid = row.name
            ids[record.uid] = uid
            if p.layers.find(uid) != index:
                p.layers.move(p.layers.find(uid), index)
                row = p.layers[uid]
            index += 1
            if row.kind == "ADJUST":
                adjustment.attach(scene, row, adjustment.tree(original))
            record.timing(row, scale, at)
            if record.sound:
                row.sound = audiofx.attach(scene, obj, original[SOUND], nearest(row.origin)).name
            engine.update_media(scene, row)
        relink(objects, destination={r.obj for r in p.layers if r.obj})
        reconnect(scene, ids)
        for uid in ids.values():
            row = p.layers[uid]
            if row.source:
                compositions.rebuild(scene, row)
        model.select_ids(scene, list(ids.values()), sync=False)
        engine.refresh(scene)
    except Exception:
        for uid in reversed(ids.values()):
            if uid in p.layers:
                engine.delete(scene, p.layers[uid])
        model.select_ids(scene, previous, focus=focus, sync=False)
        raise
    return list(ids.values())
