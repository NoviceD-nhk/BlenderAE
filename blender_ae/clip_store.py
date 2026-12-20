# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep layer and effect clipboards independent of Blender's undo stack.

Fast path: unlinked, editable Blender data in RAM. On the first undo or
project save, pack just the clipboard roots into a private in-memory archive.
No extra undo step, hidden scene, persistent sidecar or project dependency.
"""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from bpy.app.handlers import persistent

LINKS = ".bae_restore_links"
retired = set()


def local_data():
    # Only IDs created by snapshot capture/restore are candidates for disposal.
    for collection in (
        bpy.data.objects,
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.cameras,
        bpy.data.lights,
        bpy.data.armatures,
        bpy.data.lattices,
        bpy.data.metaballs,
        bpy.data.materials,
        bpy.data.node_groups,
        bpy.data.images,
        bpy.data.actions,
        bpy.data.shape_keys,
        bpy.data.pointclouds,
        bpy.data.volumes,
        bpy.data.hair_curves,
        bpy.data.grease_pencils,
        bpy.data.speakers,
        bpy.data.sounds,
        bpy.data.fonts,
        bpy.data.movieclips,
        bpy.data.textures,
    ):
        yield from collection


def ids():
    return {item.session_uid for item in local_data()}


def discard(uids):
    # Preserve anything already adopted by a user or a pasted graph and its
    # dependencies. Never touch the user's other orphans.
    if not uids:
        return
    owned = {item for item in local_data() if item.session_uid in uids and not item.library}
    if not owned:
        return
    users = bpy.data.user_map(subset=owned)
    while outside := {item for item in owned if users.get(item, set()) - owned}:
        owned -= outside
    if owned:
        bpy.data.batch_remove(ids=owned)


@dataclass
class Archive:
    owned: set
    roots: set
    data: bytes = b""
    names: tuple = ()

    def retire(self):
        retired.update(self.owned)
        discard(self.owned)

    def pack(self):
        if self.data:
            return
        owned = {item for item in local_data() if item.session_uid in self.owned}
        roots = {item for item in owned if item.session_uid in self.roots}
        if not roots or len(roots) != len(self.roots):
            return
        root = next(iter(roots))
        # ID properties keep the mapping through name clashes on append.
        # In particular PSD textures and audio must rejoin the project assets.
        external = {
            str(k.session_uid): k
            for k, users in bpy.data.user_map().items()
            if k not in owned and users & owned and not k.is_embedded_data
        }
        self.names = (
            [o.name for o in roots if isinstance(o, bpy.types.Object)],
            [g.name for g in roots if isinstance(g, bpy.types.NodeTree)],
        )
        try:
            root[LINKS] = external
            with TemporaryDirectory(prefix="bae-clip-", dir=bpy.app.tempdir) as directory:
                path = Path(directory) / "selection.blend"
                bpy.data.libraries.write(str(path), roots, path_remap="ABSOLUTE", compress=True)
                self.data = path.read_bytes()
        finally:
            if LINKS in root:
                del root[LINKS]

    def ensure(self):
        if not self.data or self.roots <= ids():
            return
        self.retire()
        existing = {item.session_uid: item for item in local_data()}
        try:
            with TemporaryDirectory(prefix="bae-clip-", dir=bpy.app.tempdir) as directory:
                path = Path(directory) / "selection.blend"
                path.write_bytes(self.data)
                with bpy.data.libraries.load(str(path)) as (_, dst):
                    dst.objects, dst.node_groups = (list(group) for group in self.names)
            roots = [*dst.objects, *dst.node_groups]
            if not all(roots):
                raise ValueError("无法恢复剪贴板中的数据，请重新复制")
            for root in roots:
                if LINKS not in root:
                    continue
                shared = list(root[LINKS].items())
                del root[LINKS]
                for uid, loaded in shared:
                    original = existing.get(int(uid))
                    if (
                        original
                        and loaded
                        and loaded.session_uid not in existing
                        and loaded.id_type == original.id_type
                        and not loaded.library
                    ):
                        loaded.user_remap(original)
            self.roots = {item.session_uid for item in roots}
            self.owned = ids() - existing.keys()
        except Exception:
            discard(ids() - existing.keys())
            raise


def current():
    from . import fx_clip, layer_clip

    return layer_clip.clipboard.archive if layer_clip.clipboard else fx_clip.archive


@persistent
def preserve(*_):
    value = current()
    if value and not value.data:
        try:
            value.pack()
        except (OSError, TypeError, RuntimeError, ValueError) as exc:
            print("无法备份剪贴板", exc)


@persistent
def before_save(*_):
    preserve()
    value = current()
    if value and value.data:
        discard(value.owned)


@persistent
def restored(*_):
    # Global undo can resurrect the clipboard preceding the current one.
    discard(retired)
