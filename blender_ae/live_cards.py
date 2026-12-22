# SPDX-License-Identifier: GPL-3.0-or-later
"""Current GPU inputs for the isolated blend passes of unlit image planes.

Each slot is the original RGBA16F result through a given layer, including all
of its lower holdouts. Neither the scene nor the final compositor reads it.
"""

from array import array
from collections import OrderedDict
from weakref import WeakSet

from bpy.app.handlers import persistent

from . import mixmath, motion_blur

BUDGET = 128 * 1024 * 1024
POSE_BUDGET = 64 * 1024 * 1024
KINDS = {"SOLID", "IMAGE", "MOVIE", "PSD", "SHAPE"}
UNSUPPORTED = mixmath.CUT | mixmath.DISSOLVE | {"ADJUST"}
_active = WeakSet()


@persistent
def frame_changed(scene, graph=None):
    invalidate(scene, graph, frame_change=True)


@persistent
def invalidate(scene, graph=None, *, frame_change=False):
    """Mark external edits on the CPU. GPU resources belong to the draw thread.

    Blender may mark an ID type dirty for the entire depsgraph. Check which
    data actually changed. A movie's frame driver touches its own material and
    tree on every frame, even when returning to an already rendered picture.
    """
    if not _active or not graph or not any(
        graph.id_type_updated(k)
        for k in ("MATERIAL", "NODETREE", "MESH", "IMAGE", "WORLD", "COLLECTION")
    ):
        return
    changes = set()
    images = set()
    geometry = dirty = False
    for update in graph.updates:
        data = update.id
        if data.id_type in {"MATERIAL", "NODETREE"}:
            changes.add(data.original.session_uid)
        elif data.id_type == "MESH" and update.is_updated_geometry:
            geometry = True
        elif data.id_type == "IMAGE":
            images.add(data.original.session_uid)
        elif data.id_type in {"WORLD", "COLLECTION"}:
            dirty = True
    for cache in tuple(_active):
        if cache.scene == scene.session_uid:
            # A direct shader edit and a frame driver can tag exactly the
            # same IDs. Ignore the movie IDs only during frame evaluation.
            edits = changes - cache.movies if frame_change else changes
            if cache.planes:
                # An animated movie or shader underneath the canvas is not
                # an input to the isolated 2D texture.
                cache.dirty |= dirty or not cache.inputs.isdisjoint(edits | images)
            else:
                cache.dirty |= dirty or bool(edits or images)
            if geometry:
                cache.geometry.clear()


def supported(row):
    obj = row.obj
    if (
        not row.managed or row.kind not in KINDS or obj.type != "MESH" or obj.is_instancer
        or len(obj.data.polygons) != 1 or len(obj.data.loops) > 96 or obj.data.shape_keys
    ):
        return False
    if any(
        m.show_viewport and not (
            m.type == "NODES" and m.node_group and
            any(m.node_group.get(k) for k in ("bae_anchor", "bae_pins", "bae_puppet"))
        )
        for m in obj.modifiers
    ):
        return False
    mat = obj.active_material
    if (
        not mat or not mat.get("bae") or mat.get("lit") or not mat.node_tree
        or mat.surface_render_method != "BLENDED" or len(obj.material_slots) != 1
        or mat.use_transparency_overlap or mat.use_backface_culling or mat.animation_data
    ):
        return False
    tree = mat.node_tree
    nodes = tree.nodes
    image = nodes.get("BA.Image")
    if (
        len(nodes) != (7 if image else 5) or len(tree.links) != (7 if image else 5)
        or not nodes.get("BA.Info") or not nodes.get("BA.Opacity")
        or not (emission := nodes.get("BA.Surface")) or emission.type != "EMISSION"
        or emission.inputs[1].default_value != 1.0
    ):
        return False
    anim = tree.animation_data
    if anim and (
        anim.action or anim.nla_tracks or not image or image.type != "TEX_IMAGE"
        or any(c.data_path != image.image_user.path_from_id("frame_offset") for c in anim.drivers)
    ):
        return False
    if not image:
        return row.kind in {"SOLID", "SHAPE"}
    if image.type != "TEX_IMAGE" or not (pic := image.image):
        return False
    if row.kind == "MOVIE":
        return pic.source == "MOVIE"
    return (pic.source == "FILE" and not pic.is_dirty) or (pic.source == "GENERATED" and pic.get("bae_psd"))


def coordinates(mesh):
    # Evaluated meshes change in place during pin/IK manipulation. Object
    # transform and current frame alone cannot identify the pose.
    data = array("f", [0.0]) * (3 * len(mesh.vertices))
    mesh.vertices.foreach_get("co", data)
    return data.tobytes()


def uv_map(mesh):
    # A change to a pin also tags the original mesh for update. Inspect its UVs
    # instead of discarding every unaffected texture on each mouse event.
    uv = mesh.uv_layers.active
    if uv:
        data = array("f", [0.0]) * (2 * len(uv.uv))
        uv.uv.foreach_get("vector", data)
        return data.tobytes()


class Cache:
    def __init__(self, size):
        self.limit = min(96, BUDGET // (8 * size[0] * size[1]))
        self.capacity = self.limit
        self.slots = set()
        self.saved = OrderedDict()
        self.scene = None
        self.dirty = False
        self.geometry = {}
        self.inputs = set()
        self.movies = set()
        self.shutters = {}
        self.recipe = ()
        self.planes = ()
        self.prefix = {}
        self.opaque = None

    def clear(self):
        self.slots.clear()
        self.saved.clear()
        self.prefix.clear()
        self.geometry.clear()
        self.inputs.clear()
        self.movies.clear()
        self.shutters.clear()
        self.recipe = ()
        self.planes = ()
        self.opaque = None
        self.dirty = False
        _active.discard(self)

    def prepare(self, scene, parts):
        # Retain indices and IDs, never references to Blender objects across undo.
        def eligible(p):
            return not (
                p.path or (p.split and not p.blur) or p.clips or p.atop or p.mode in UNSUPPORTED
                or p.stage or p.matte or p.row.is_matte
            )

        aux = scene.get("bae_2d_canvas")
        if aux:
            # Preserve the accumulated prefixes of a multi-pass blend stack
            # under a 2D foreground. For models or a single camera pass, cache
            # isolated overlays instead so moving the camera won't evict them.
            valid = [p for p in parts if eligible(p) and all(supported(r) for r in p.rows)]
            if (len(valid) != len(parts) or sum(not p.canvas for p in parts) < 2
                    or not scene.render.film_transparent or scene.camera.data.dof.use_dof):
                parts = [p for p in valid if p.canvas][:self.limit]
                self.planes = tuple(p.index for p in parts)
        elif any(not eligible(p) for p in parts):
            return
        if not parts:
            return
        items = scene.bae.layers
        indices = {r.name: i for i, r in enumerate(items)}
        recipe = []
        movies = set()
        for part in parts:
            group = []
            for r in part.rows:
                if not aux and not supported(r):
                    return
                obj = r.obj
                if self.planes:
                    mat = obj.active_material
                    self.inputs.update((mat.session_uid, mat.node_tree.session_uid))
                    if node := mat.node_tree.nodes.get("BA.Image"):
                        self.inputs.add(node.image.session_uid)
                if r.kind == "MOVIE":
                    movies.update((obj.active_material.session_uid, obj.active_material.node_tree.session_uid))
                anim = obj.animation_data
                dynamic = len(obj.modifiers) != 1 or bool(anim and (
                    anim.action or anim.nla_tracks or any(
                        d.data_path not in {"hide_viewport", "hide_render"} for d in anim.drivers
                    )
                ))
                group.append((
                    indices[r.name], obj.session_uid, r.kind, dynamic, len(obj.modifiers),
                    obj.active_material.session_uid, len(obj.active_material.node_tree.nodes), part.blur, r.is_2d,
                ))
            recipe.append((part.mode, group))
        if not self.planes and sum(len(g) for _, g in recipe) != sum(
            o.type not in {"EMPTY", "CAMERA", "LIGHT", "SPEAKER"} for o in scene.objects
        ):
            return
        self.recipe = recipe
        self.movies = movies
        self.scene = scene.session_uid
        self.count = len(items), len(scene.objects)
        _active.add(self)

    def key(self, ctx, graph, view, projection):
        scene, space = ctx.scene, ctx.space_data
        rows = scene.bae.layers
        stage = scene.get("bae_2d_canvas") if self.planes else scene
        if (
            not self.recipe or not stage or self.count != (len(rows), len(scene.objects))
            or not stage.render.film_transparent or stage.render.engine != "BLENDER_EEVEE"
            or stage.camera.data.dof.use_dof or space.local_view or space.overlay.show_overlays
            or not space.show_object_viewport_mesh or space.region_3d.use_clip_planes
            or (stage.world and stage.world.node_tree and any(
                n.type == "OUTPUT_WORLD" and n.inputs["Volume"].is_linked
                for n in stage.world.node_tree.nodes
            ))
        ):
            return
        layers = []
        pose_bytes = 0
        previous = -float("inf")
        for mode, entries in self.recipe:
            group = []
            for i, uid, kind, dynamic, modifiers, material, nodes, blur, flat in entries:
                row = rows[i]
                src = row.obj
                if (
                    not src or src.session_uid != uid or row.blend != mode or row.kind != kind
                    or row.is_2d != flat
                    or blur != (row.motion_blur and scene.bae.motion_blur_master)
                    or row.stage or row.clipping or row.preserve_alpha or row.is_matte or row.matte_id
                    or src.type != "MESH" or len(src.modifiers) != modifiers
                    or not (mat := src.active_material) or mat.session_uid != material
                    or not mat.node_tree or len(mat.node_tree.nodes) != nodes
                ):
                    return
                obj = src.evaluated_get(graph)
                matrix = obj.matrix_world if flat else view @ obj.matrix_world
                if matrix[2][0] or matrix[2][1]:
                    return
                geo = self.geometry.get(uid)
                if dynamic or geo is None:
                    mesh = obj.data
                    box = obj.bound_box
                    if (
                        not mesh or not mesh.polygons or len(mesh.vertices) > 66049
                        or len(src.data.polygons) != 1 or len(src.data.loops) > 96
                        or box[0][2] != box[1][2]
                    ):
                        return
                    geo = (box[0][2], coordinates(mesh), uv_map(src.data))
                    if dynamic:
                        pose_bytes += len(geo[1])
                    else:
                        self.geometry[uid] = geo
                z = matrix[2][3] + matrix[2][2] * geo[0]
                if not flat and z <= previous:
                    return
                previous = -float("inf") if flat else z
                frame = None
                if kind == "MOVIE":
                    if not supported(row):
                        return
                    tex = obj.active_material.node_tree.nodes.get("BA.Image")
                    if not tex or tex.type != "TEX_IMAGE" or not tex.image:
                        return
                    user = tex.image_user
                    frame = (
                        tex.image.original.session_uid, scene.frame_current_final, user.frame_offset,
                        user.frame_start, user.frame_duration, user.use_cyclic,
                    )
                # Identical poses can have different speeds. Include the exact
                # GPU inputs so edits to neighbouring keyframes invalidate just
                # this layer and the layers above it.
                shutter = None
                if blur:
                    shutter = self.shutters[row.name] = motion_blur.samples(scene, row)
                group.append((
                    uid, tuple(map(tuple, matrix)), tuple(obj.color), frame, shutter,
                    obj.hide_viewport, src.hide_get(view_layer=ctx.view_layer), geo,
                ))
            layers.append((mode, tuple(group)))
        # Pin and IK poses can contain more data than a small viewport.
        # Intermediate keys from a frame share their coordinate snapshots.
        self.capacity = min(self.limit, POSE_BUDGET // max(1, pose_bytes))
        if self.capacity < 2 or len(self.saved) > self.capacity:
            return
        base = (tuple(map(tuple, projection)), stage.camera.session_uid, ctx.view_layer.as_pointer(),
                space.shading.use_scene_world_render, scene.render.filter_size, scene.bae.width,
                scene.render.motion_blur_shutter if self.shutters else None)
        return base, tuple(layers)

    def get(self, key):
        slot = self.saved.get(key)
        if slot is not None:
            self.saved.move_to_end(key)
        return slot

    def _pass(self, key):
        if self.planes:
            # Independent canvas groups all have depth one. The first object's
            # session UID disambiguates them without adding a frame dimension.
            mode, group = key[1][0]
            return group[0][0]
        return len(key[1])

    def put(self, key, slot):
        # A changed input replaces its own pass, including the final pass.
        # Never accumulate a playable history of finished frames or poses.
        index = self._pass(key)
        old = self.saved.pop(self.prefix.get(index), None)
        if old is not None:
            self.slots.remove(old)
        if len(self.saved) >= self.capacity:
            gone, old = self.saved.popitem(last=False)
            self.prefix.pop(self._pass(gone), None)
            self.slots.remove(old)
        self.prefix[index] = key
        self.slots.add(slot)
        self.saved[key] = slot
