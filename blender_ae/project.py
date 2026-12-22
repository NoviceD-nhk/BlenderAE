# SPDX-License-Identifier: GPL-3.0-or-later
"""Sources belong to the .blend project, not the active timeline.

An asset keeps the original Blender image or sound alive. An occurrence only
references the source ID. In particular, adding footage is different from
duplicating a layer, which also duplicates masks, transforms and animation.
"""

import json
import os
from dataclasses import dataclass

import bpy

from . import engine, materials, model
from .timing import nearest, rate

MEDIA = {"SOLID", "IMAGE", "SOUND", "MOVIE", "PSD"}


def scenes():
    return (s for s in bpy.data.scenes if s.bae.version and not s.library)


def assets():
    for sc in scenes():
        yield from sc.bae.assets


def find(uid):
    if not uid:
        return None
    for scene in scenes():
        a = scene.bae.assets.get(uid)
        if a:
            return a


def scene_key(sc):
    # Used for transient selection and drag targets only. The actual layer
    # references always use Blender's persistent scene pointers.
    return "@" + str(sc.session_uid)


def normal(path):
    if not path:
        return ""
    return os.path.normcase(os.path.normpath(bpy.path.abspath(path)))


def folder(scene, title, system="", parent=""):
    if system:
        old = next((a for a in assets() if a.kind == "FOLDER" and a.system == system), None)
        if old:
            return old
    a = scene.bae.assets.add()
    a.name = model.unique()
    a.kind = "FOLDER"
    a.label = title.strip() or "新建文件夹"
    a.system = system
    a.folder = parent
    return a


def remember(row, *, label=""):
    from . import audio_time, audiofx

    if not row or not row.obj or row.kind not in MEDIA:
        return
    if row.asset_id:
        known = find(row.asset_id)
        if known:
            return known
    sc = row.id_data
    kind = row.kind
    sequence = row.obj.get("bae_exr_sequence", "")
    path = normal(row.path)
    if path:
        for a in assets():
            if (
                a.kind == kind
                and a.psd_id == row.original_layer_id
                and bool(a.sequence) == bool(sequence)
                and normal(a.path) == path
            ):
                row.asset_id = a.name
                return a
    t = materials.tree_for(row.obj) if kind != "SOUND" else None
    tex = t.nodes.get("BA.Image") if t else None
    pic = tex.image if tex else None
    sound = engine.sound_strip(sc, row)
    original = row.obj.get(audiofx.ORIGINAL)
    if not original and sound and sound.sound:
        original = audio_time.original(sound.sound)
        if original.get(audiofx.BAKED):
            original = None
    if kind == "SOUND" and not original:
        return
    if kind not in {"SOLID", "SOUND"} and not pic:
        return
    parent = ""
    if kind == "SOLID":
        parent = folder(sc, "纯色", "solid").name
    elif kind == "PSD":
        parent = folder(sc, os.path.basename(row.path), "psd:" + path).name
    a = sc.bae.assets.add()
    a.name = model.unique()
    a.label = label or (
        os.path.basename(row.path) if path and kind != "PSD" and not sequence else row.title
    )
    a.kind = kind
    a.path = row.path
    a.folder = parent
    if pic:
        a.width, a.height = pic.size
        if not sequence:
            a.image = pic
    elif kind == "SOLID":
        w, h = row.obj["bae_size"]
        factor = sc.render.resolution_x / sc.bae.width
        a.width, a.height = max(1, nearest(w * factor)), max(1, nearest(h * factor))
    a.sound = original
    a.sequence = sequence
    a.psd_id = row.original_layer_id
    if kind == "PSD":
        a.rect = row.obj.get("bae_psd_rect", (0, 0, a.height, a.width))
    a.color = tuple(row.obj.color)
    if row.media_length:
        a.seconds = row.media_length / rate(sc)
        a.fps = row.media_fps or rate(sc)
    row.asset_id = a.name
    return a


def migrate():
    """Older project files only kept a reference on each layer."""
    from . import compositions, filter_loop, levels, sequences

    for scene in list(scenes()):
        sequences.repair_gap_markers(scene)
        for row in scene.bae.layers:
            if row.managed and row.obj and row.obj.active_material:
                filter_loop.upgrade(row.obj)
            if row.obj and levels.LEVEL not in row.obj and levels.present(row):
                levels.ensure(row.obj)
                if row.source:
                    compositions.rebuild(scene, row)
                if strip := engine.sound_strip(scene, row):
                    levels.bind(strip, row, row.obj)
            if row.managed and row.obj and not row.asset_id and (row.path or row.kind == "SOLID"):
                remember(row)


@dataclass
class Item:
    uid: str
    title: str
    kind: str
    width: int
    height: int
    seconds: float
    fps: float
    parent: str
    asset: object = None
    scene: object = None

    @property
    def category(self):
        if self.scene:
            return "预合成" if self.scene.bae.is_source else "合成"
        if self.kind == "FOLDER":
            return "文件夹"
        if self.asset.sequence:
            return "EXR 序列"
        return model.LABELS.get(self.kind, model.LABELS["OBJECT"])[0]

    def move(self, parent):
        if self.scene:
            self.scene.bae.project_folder = parent
        else:
            self.asset.folder = parent


def entries():
    for sc in sorted(scenes(), key=lambda v: v.bae.is_source):
        yield Item(
            scene_key(sc),
            sc.name,
            "COMP",
            sc.render.resolution_x,
            sc.render.resolution_y,
            (sc.frame_end - sc.frame_start + 1) / rate(sc),
            rate(sc),
            sc.bae.project_folder,
            scene=sc,
        )
    for a in assets():
        yield Item(a.name, a.label, a.kind, a.width, a.height, a.seconds, a.fps, a.folder, asset=a)


def items():
    return {x.uid: x for x in entries()}


def selection(scene):
    return [a for a in scene.bae.project_selection.split("|") if a]


def select(scene, uid, *, toggle=False, extend=False, order=None):
    selected = selection(scene)
    if toggle:
        if uid in selected:
            selected.remove(uid)
        else:
            selected.append(uid)
    elif extend and selected and order and selected[0] in order and uid in order:
        low, high = order.index(selected[0]), order.index(uid)
        step = 1 if high >= low else -1
        selected = [order[i] for i in range(low, high + step, step)]
    else:
        selected = [uid] if uid else []
    scene.bae.project_selection = "|".join(selected)


def tree(scene, records):
    """Search returns matching items regardless of folder disclosure."""
    query = scene.bae.project_filter.strip().casefold()
    folded = set(scene.bae.folded.split("|"))
    ordering = scene.bae.project_sort
    channel = ordering.lstrip("-")

    def order(seq):
        if not ordering:
            return seq

        def by(x):
            if channel == "kind":
                return x.category.casefold()
            if channel == "size":
                return (x.width * x.height, x.width)
            return x.title.casefold()

        return sorted(seq, key=by, reverse=ordering.startswith("-"))

    if query:
        for x in order(records.values()):
            if query in (x.title + " " + x.category).casefold():
                yield x, 0
        return
    folders = {}
    for x in records.values():
        parent = x.parent if x.parent in records else ""
        folders.setdefault(parent, []).append(x)

    def children(uid, depth):
        for x in order(folders.get(uid, ())):
            yield x, depth
            if x.kind == "FOLDER" and "bin:" + x.uid not in folded:
                yield from children(x.uid, depth + 1)

    yield from children("", 0)


def organize(scene, ids, destination):
    records = items()
    if destination and (destination not in records or records[destination].kind != "FOLDER"):
        raise ValueError("请选择一个项目文件夹")
    chosen = [records[k] for k in ids if k in records]

    def parents(uid):
        seen = set()
        while uid and uid in records and uid not in seen:
            yield uid
            seen.add(uid)
            uid = records[uid].parent

    if set(parents(destination)) & set(ids):
        raise ValueError("文件夹不能放进自身或子文件夹")
    for x in chosen:
        if not set(parents(x.parent)) & set(ids):
            x.move(destination)
    if destination:
        scene.bae.folded = "|".join(x for x in scene.bae.folded.split("|") if x != "bin:" + destination)


def uses(item):
    for sc in scenes():
        for row in sc.bae.layers:
            if row.source == item.scene if item.scene else row.asset_id == item.uid:
                yield sc, row


def depends_on(src, target):
    visit = [src]
    seen = set()
    while visit:
        sc = visit.pop()
        if sc == target:
            return True
        if sc in seen:
            continue
        seen.add(sc)
        visit.extend(r.source for r in sc.bae.layers if r.source)
    return False


def range_of(a, scene):
    fps = a.fps or rate(scene)
    n = max(1, nearest(a.seconds * fps))
    start = min(a.frame_in, n - 1)
    end = max(start + 1, min(a.frame_out or n, n))
    return fps, n, start, end


def place_media(scene, a, at):
    from . import audiofx, exr

    if a.sequence:
        pattern = json.loads(a.sequence)
        files = [exr.filename(pattern, j) for j in range(nearest(a.fps * a.seconds))]
        row = exr.sequence(scene, files, at, asset_id=a.name)
        row.media_fps = a.fps
        row.obj.name = a.label
    else:
        unit = scene.bae.width / scene.render.resolution_x
        row = engine.create(
            scene,
            a.kind,
            a.label,
            color=a.color,
            size=(a.width * unit, a.height * unit),
            image=a.image,
            first=at,
            asset_id=a.name,
        )
        if a.kind == "PSD":
            row.obj["bae_psd_rect"] = tuple(a.rect)
            row.obj["bae_psd_unit"] = unit
            row.original_layer_id = a.psd_id
        if a.sound:
            try:
                row.sound = audiofx.attach(scene, row.obj, a.sound, at).name
            except Exception:
                engine.delete(scene, row)
                raise
    row.path = a.path
    row.asset_id = a.name
    if a.seconds > 0:
        row.media_length = a.seconds * rate(scene)
        row.media_fps = a.fps
        fps, n, start, end = range_of(a, scene)
        row.origin = at - start * rate(scene) / fps
        row.end = at + max(1, nearest((end - start) * rate(scene) / fps))
    engine.update_media(scene, row)
    return row


def validate(scene, item):
    if item.scene:
        if depends_on(item.scene, scene):
            raise ValueError("合成不能嵌套自身或其上级合成")
        return
    a = item.asset
    if a.kind == "FOLDER":
        raise ValueError("请先选择素材")
    if a.kind == "SOLID":
        return
    if a.kind == "SOUND" and not a.sound or a.kind != "SOUND" and not a.image and not a.sequence:
        raise ValueError("项目素材缺失，请重新导入 " + a.label)
    if a.path and not (
        a.image and a.image.packed_file or a.sound and a.sound.packed_file and a.kind == "SOUND"
    ):
        if not os.path.isfile(bpy.path.abspath(a.path)):
            raise ValueError("找不到源文件 " + a.label)


def place(scene, ids, at=None, index=None, position=None, *, snap=False):
    """Place fresh layers in selection order. Validate before touching the scene."""
    from . import canvas, compositions

    records = items()
    chosen = []
    seen = set()

    def enlist(uid):
        item = records.get(uid)
        if not item or uid in seen:
            return
        seen.add(uid)
        if item.kind == "FOLDER":
            for child in records.values():
                if child.parent == uid:
                    enlist(child.uid)
        else:
            validate(scene, item)
            chosen.append(item)

    for key in ids:
        enlist(key)
    if not chosen:
        raise ValueError("请先在项目中选择素材")
    if at is None:
        at = scene.frame_current
    p = scene.bae
    if index is None:
        index = next((i for i, r in enumerate(p.layers) if r.selected), 0)
    index = max(0, min(index, len(p.layers)))
    old = p.focus, [r.name for r in p.layers if r.selected]
    added = []
    try:
        for i, item in enumerate(chosen):
            if item.scene:
                row = compositions.place(scene, item.scene, at)
            else:
                row = place_media(scene, item.asset, at)
            uid = row.name
            added.append(uid)
            if position is not None and row.obj and row.kind != "SOUND":
                xy = list(position)
                if snap:
                    size = row.obj.get("bae_size", (0, 0))
                    w = scene.bae.width
                    for n, target in enumerate((w, w * engine.aspect(scene))):
                        margin = (target - size[n]) / 2
                        xy[n] = min((0, margin, -margin), key=lambda v: abs(v - xy[n]))
                if "bae_plane_location" in row.obj:
                    row.obj.location = engine.layer_offset(row.obj, (*xy, 0))
                else:
                    row.obj.location.xy = xy
            p.layers.move(p.layers.find(uid), index + i)
        for r in p.layers:
            r.selected = r.name in added
        p.focus = added[0]
        p.layer_filter = ""
        p.scroll = 0
        canvas.key_selection.clear()
        engine.refresh(scene)
    except Exception:
        for uid in reversed(added):
            if uid in p.layers:
                engine.delete(scene, p.layers[uid])
        p.focus = old[0]
        for r in p.layers:
            r.selected = r.name in old[1]
        raise
    return added


def remove(ids):
    """Unlink inside this .blend only. The operator confirms any used layers."""
    from . import compositions

    records = items()
    chosen = [records[k] for k in ids if k in records]
    if any(x.scene for x in chosen):
        raise ValueError("请选择素材或文件夹。合成可在 Blender 的场景列表中管理")
    used = [(sc, r.name) for x in chosen for sc, r in uses(x)]
    if any(sc.bae.layers[key].locked for sc, key in used):
        raise ValueError("素材有已锁定的图层，请先解锁")
    for sc, uid in used:
        engine.delete(sc, sc.bae.layers[uid])
    for child in records.values():
        destination = child.parent
        while destination in ids and destination in records:
            destination = records[destination].parent
        if destination != child.parent:
            child.move(destination)
    # Removing from a Blender collection invalidates references to other rows.
    for uid in ids:
        asset = find(uid)
        if asset:
            group = asset.id_data.bae.assets
            group.remove(group.find(uid))
    for sc in {sc for sc, uid in used}:
        compositions.update_parents(sc)


def replace(scene, ids, uid):
    """Alt-drag changes the source, preserving this layer's transforms and stack."""
    from . import audiofx, compositions, projected, sampling
    from .timing import Span

    if len(ids) != 1 or not (item := items().get(ids[0])):
        raise ValueError("替换时请选择一项素材")
    validate(scene, item)
    rows = scene.bae.layers
    target = rows.get(uid)
    if not target:
        raise ValueError("请拖到要替换的图层")
    chosen = model.selection(scene) if target.selected else [target]
    pictures = {"IMAGE", "MOVIE", "PSD"}
    source = item.asset
    duration = item.seconds * rate(scene)
    for row in chosen:
        if row.locked or not row.obj:
            raise ValueError("请先解锁目标图层")
        if row.native_parts:
            raise ValueError("原生组合层与布局中的物体共用，无法直接替换来源")
        compatible = (
            item.scene
            and row.source
            or item.kind == row.kind
            and item.kind in {"SOUND", "SOLID"}
            or item.kind in pictures
            and row.kind in pictures
            and source.image
            and materials.tree_for(row.obj)
            and materials.tree_for(row.obj).nodes.get("BA.Image")
        )
        if not compatible or row.obj.get("bae_exr_sequence"):
            raise ValueError("请用同类素材替换。图像与视频可互换，合成、纯色和音频分别替换")
        if row.remap and not duration:
            raise ValueError("时间重映射需要有时长的素材")
        if duration and not row.remap:
            a, b = Span.read(row).bounds(duration)
            if max(row.first, a) >= min(row.end, b):
                raise ValueError("新素材长度不足以保留当前裁剪，请调整入点或出点")
        if row.obj.get("bae_audio_stack") and not (source and source.sound) and row.sound:
            raise ValueError("请为已有声音效果的图层选择有声素材")
    prepared = {}
    if source and source.sound:
        try:
            for row in chosen:
                prepared[row.name] = audiofx.attach(scene, row.obj, source.sound, nearest(row.origin))
        except Exception:
            for strip in prepared.values():
                scene.sequence_editor.strips.remove(strip)
            raise
    for row in chosen:
        obj = row.obj
        if item.scene:
            if row.stage:
                projected.release(scene, row)
            row.source = item.scene
            compositions.rebuild(scene, row)
        else:
            strip = engine.sound_strip(scene, row)
            if strip:
                old = strip.sound
                strip.driver_remove("volume")
                scene.sequence_editor.strips.remove(strip)
                audiofx.drop(old)
                row.sound = ""
            if row.name in prepared:
                row.sound = prepared[row.name].name
                if audiofx.stack(obj):
                    obj[audiofx.ORIGINAL] = source.sound
            row.kind = item.kind
            row.path = source.path
            row.asset_id = source.name
            row.original_layer_id = source.psd_id
            if row.kind == "SOLID":
                obj.color = (*source.color[:3], obj.color[3])
            elif row.kind in pictures:
                tex = materials.tree_for(obj).nodes["BA.Image"]
                tex.image = source.image
                if row.kind != "MOVIE":
                    tex.image_user.driver_remove("frame_offset")
                    for key in ("bae_media_clock", "bae_media_fps"):
                        if key in tex:
                            del tex[key]
                sampling.refresh_image(tex)
                if row.kind == "PSD":
                    obj["bae_psd_rect"] = tuple(source.rect)
                    obj["bae_psd_unit"] = scene.bae.width / scene.render.resolution_x
                else:
                    for key in ("bae_psd_rect", "bae_psd_unit"):
                        if key in obj:
                            del obj[key]
        row.media_length = duration
        row.media_fps = item.fps
        if duration and not row.remap:
            a, b = Span.read(row).bounds(duration)
            row.first, row.end = max(row.first, a), min(row.end, b)
        obj.name = item.title
        if row.obj.get("bae_audio_stack"):
            audiofx.sync(scene, row)
        engine.update_media(scene, row)
    engine.refresh(scene)
