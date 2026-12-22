# SPDX-License-Identifier: GPL-3.0-or-later
"""Photoshop layer groups become ordinary, editable nested compositions."""

import bpy

from . import compositions, engine, materials, model, project, psd, sequences

MASK = "bae_psd_group_mask"
GROUP = "bae_psd_group_id"
PATH = "bae_psd_group_path"


def structure(items):
    # PSD records run from bottom to top. A group ends at the folder record.
    stack = [[]]
    for item in items:
        if item.group == 3:
            stack.append([])
        elif item.group in (1, 2):
            if len(stack) == 1:
                raise ValueError("PSD 图层组缺少边界记录")
            item.children = stack.pop()
            if item.children:
                stack[-1].append(item)
        elif min(item.shape) > 0 and any(k in (0, 1, 2) for k, _ in item.entries):
            stack[-1].append(item)
    if len(stack) != 1:
        raise ValueError("PSD 图层组不完整")
    return stack[0]


def contents(items):
    for item in items:
        yield item
        if item.children:
            yield from contents(item.children)


def use_mask(source, mask):
    output = next(n for n in source.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output)
    uv = next(n for n in source.nodes if n.bl_idname == "ShaderNodeTexCoord")
    x, y = output.location
    tex = materials.node(source, "ShaderNodeTexImage", x - 520, y - 290, "PsdMask")
    tex.image = mask
    tex.label = "原始组蒙版"
    tex.extension = "CLIP"
    mult = materials.node(source, "ShaderNodeMath", x - 210, y - 230)
    mult.operation = "MULTIPLY"
    link = source.links.new
    link(uv.outputs["UV"], tex.inputs[0])
    link(output.inputs[1].links[0].from_socket, mult.inputs[0])
    link(tex.outputs["Alpha"], mult.inputs[1])
    link(mult.outputs[0], output.inputs[1])


def group_mask(reader, item, width, height, depth):
    from dataclasses import replace

    key, mask = psd.raster_key(item)
    if not mask or mask[5] & 2 or not any(k == key and n > 2 for k, n in item.entries):
        return
    # The group carries mask channels only, in document coordinates.
    source = replace(item, rect=(0, 0, height, width), name=item.name + " · 组蒙版")
    return psd.image_from_record(reader, source, depth, mask_only=True)


class Import:
    def __init__(self, scene, reader, path, width, height, depth):
        self.root = scene
        self.reader = reader
        self.path = path
        self.width, self.height = width, height
        self.depth = depth
        self.unit = scene.bae.width / scene.render.resolution_x
        self.sources = []
        self.media = []
        self.images = {}
        self.warning = False

    def read(self):
        # Do not create any layers until even the last raster has decoded.
        for item in contents(self.reader.layers):
            if item.children:
                image = group_mask(self.reader, item, self.width, self.height, self.depth)
            else:
                image = psd.image_from_record(self.reader, item, self.depth)
            self.images[id(item)] = image

    def group(self, scene, item, first):
        span = max(1, scene.frame_end + 1 - first)
        if (item.opacity == 1 and not self.images[id(item)] and not item.vector
                and not item.clipping and not any(i.clipping for i in contents(item.children))):
            ids = self.place(scene, item.children, first)
            return sequences.make_group(scene, item.name, ids, first, first+span, "GROUP")
        src = engine.new_scene(
            item.name,
            camera=False,
            width=self.width,
            height=self.height,
            fps=scene.render.fps,
            duration=span,
        )
        self.sources.append(src)
        src.bae.width = self.unit * src.render.resolution_x
        src.render.fps_base = scene.render.fps_base
        src.render.engine = scene.render.engine
        src.view_settings.view_transform = scene.view_settings.view_transform
        src.eevee.taa_render_samples = scene.eevee.taa_render_samples
        src.eevee.taa_samples = scene.eevee.taa_samples
        src.bae.is_source = True
        src.camera = compositions.default_camera(src)
        src[PATH] = self.path
        src[GROUP] = item.uid
        mask = self.images[id(item)]
        if mask:
            src[MASK] = mask
        self.place(src, item.children, 0)
        # Pass-through groups share their parent's 3D stack. Effects or
        # opacity on the group need an isolated image before compositing.
        through = (
            item.blend == b"pass"
            and item.opacity == 1
            and not mask
            and not item.clipping
            and not item.vector
        )
        r = compositions.place(
            scene, src, first, duration=span, kind="COMP" if through else "FLAT", title=item.name
        )
        r.obj.color = (1, 1, 1, item.opacity)
        return r

    def layer(self, scene, item, first):
        w, h = item.shape
        unit = self.unit
        r = engine.create(
            scene,
            "PSD",
            item.name,
            color=(1, 1, 1, item.opacity),
            image=self.images[id(item)],
            size=(unit * w, unit * h),
            first=first,
            defer_refresh=True,
        )
        r.path = self.path
        r.original_layer_id = item.uid
        top, left, bottom, right = item.rect
        r.obj.location = engine.layer_offset(r.obj, (
            (left + right - self.width) * unit * 0.5,
            (self.height - top - bottom) * unit * 0.5,
            0,
        ))
        r.obj["bae_psd_rect"] = item.rect
        r.obj["bae_psd_unit"] = unit
        self.media.append((scene, r.name, item.name))
        return r

    def place(self, scene, items, first):
        ids = []
        for item in items:
            r = self.group(scene, item, first) if item.children else self.layer(scene, item, first)
            if item.vector:
                from . import psd_paths

                psd_paths.apply(r, item, self.width, self.height, self.unit)
            r.enabled = not item.hidden
            r.blend = "NORMAL"
            r.clipping = bool(ids and item.clipping)
            self.warning |= (
                item.unsupported
                or item.blend not in {b"norm", b"pass"}
                or (bool(item.clipping) and not ids)
            )
            ids.append(r.name)
        engine.refresh(scene)
        model.select_ids(scene, ids[::-1] if scene == self.root else ids[-1:], sync=False)
        return ids

    def run(self, first):
        from . import clip_store

        scene = self.root
        existing = {r.name for r in scene.bae.layers}
        initial = clip_store.ids()
        selected = [r.name for r in model.selection(scene)]
        focus = scene.bae.focus
        try:
            self.read()
            self.place(scene, self.reader.layers, first)
        except Exception:
            for uid in [r.name for r in scene.bae.layers if r.name not in existing]:
                engine.delete(scene, scene.bae.layers[uid])
            for src in self.sources:
                for item in list(src.bae.layers):
                    if item.stage:
                        from . import projected

                        projected.release(src, item)
                bpy.data.scenes.remove(src)
            clip_store.discard(clip_store.ids() - initial)
            model.select_ids(scene, selected, focus=focus, sync=False)
            raise
        for owner, uid, label in self.media:
            project.remember(owner.bae.layers[uid], label=label)
