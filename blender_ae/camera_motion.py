# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera gestures edit the actual shot, never the viewport zoom or a parent rig."""
from math import exp

from mathutils import Matrix, Vector

from . import animation, canvas, model, timeline
from .timing import timeline_bounds

TOOLS = (("DOLLY", "推拉"), ("TRUCK", "平移"), ("PAN_TILT", "摇摄"))
TIPS = {
    "DOLLY": "向上拖动推进，向下拉远",
    "TRUCK": "拖动画面调整构图",
    "PAN_TILT": "拖动画面转动相机",
}


def buttons(c, p, left, right):
    if right - left < 120:
        return
    w = min(50, (right - left) / 3)
    for mode, label in TOOLS:
        selected = p.pointer == mode
        c.btn(left, 26, w, 19, label, "camera_move", mode,
              bg=canvas.ACCENT if selected else canvas.FIELD,
              col=canvas.SELECT_TEXT if selected else canvas.TEXT, size=10.5)
        left += w
    if p.pointer in TIPS and right - left > 90:
        c.label(left+6, 36, "拖动画面自动打帧 · V 退出", canvas.BLUE, 10.2, right-left-6)


def resolve(scene):
    p = scene.bae
    camera = scene.camera
    if not camera:
        raise ValueError("当前没有活动相机")
    row = p.layers.get(camera.get("bae_id", ""))
    if not row or row.obj != camera:
        row = next((item for item in p.layers if item.obj == camera and item.kind == "CAMERA"), None)
    if not row or row.kind != "CAMERA" or row.locked:
        raise ValueError("请检查活动相机是否已加入时间轴并解锁")
    owner = p.layers.get(row.folder)
    if owner and owner.kind in {"SHOT", "GROUP"}:
        if owner.locked or not owner.enabled or not owner.first <= scene.frame_current < owner.end:
            raise ValueError("请将播放头放在未锁定的镜头内")
    return row, owner


def focus(ctx):
    scene = ctx.scene
    p = scene.bae
    camera = scene.camera
    if not p.scope and camera and camera.get("bae_main_view"):
        # Expose the neutral view as an editable layer only on explicit request.
        from . import engine

        camera.hide_select = False
        del camera["bae_helper"]
        del camera["bae_main_view"]
        engine.add_row(scene, camera, "CAMERA", select=False)
        engine.refresh(scene)
    row, owner = resolve(scene)
    if row.folder != p.scope:
        if not p.scope and owner and owner.shot_camera == row.obj:
            row = owner
        elif not p.scope and owner and owner.kind == "GROUP":
            from . import sequences

            sequences.navigate(scene, owner)
        else:
            raise ValueError("请返回相机所在的时间轴")
    p.layer_filter = p.motion_focus = p.motion_shy = ""
    model.select(scene, row)
    row.hidden_props = ""
    row.expanded = "PRT"
    canvas.key_selection.clear()
    timeline.reveal(ctx, row.name, top=True)
    canvas.status["text"] = ("正交相机 · T 正交比例，双击相机名可改透视"
                             if scene.camera.data.type == "ORTHO" else "透视相机 · P 位置　R 旋转　T 焦距")
    return row


class Gesture:
    """Keep a snapshot until release, so cancelling never touches the Action."""

    def __init__(self, ctx, mode):
        from . import preview

        scene = ctx.scene
        row, owner = resolve(scene)
        box = preview.frame(ctx, canvas.current(ctx))
        if not box:
            raise ValueError("请切回摄像机视图")
        self.mode = mode
        self.width = max(1, (box[2] - box[0]) * canvas.current(ctx).scale)
        self.obj = obj = row.obj
        self.time = scene.frame_current_final
        self.start = max(row.first, owner.first if owner else timeline_bounds(scene)[0])
        self.ortho = obj.data.type == "ORTHO"
        tag = "R" if mode == "PAN_TILT" else "T" if mode == "DOLLY" and self.ortho else "P"
        self.channel = animation.channels(row).get(tag)
        if not self.channel or self.channel.drivers():
            raise ValueError("请检查相机旋转模式或此通道的驱动器")
        if tag in {"P", "R"} and (obj.constraints or any(obj.lock_location if tag == "P" else obj.lock_rotation)):
            raise ValueError("当前相机有约束或锁定轴，请先在物体属性中检查")
        self.original = self.channel.values()
        self.basis = obj.matrix_world.to_quaternion().to_matrix()
        self.inverse = Matrix.Identity(3)
        if obj.parent:
            self.inverse = (obj.parent.matrix_world @ obj.matrix_parent_inverse).to_3x3().inverted_safe()
        self.rotation = obj.rotation_euler.copy()
        self.units = obj.data.ortho_scale if self.ortho else scene.bae.width

    def set(self, values):
        for i, value in zip(self.channel.indices, values):
            self.channel.set(i, value)
        self.channel.owner.update_tag()

    def move(self, delta):
        dx, dy = delta / self.width
        if self.mode == "DOLLY" and self.ortho:
            self.set([self.original[0] * exp(max(-6, min(6, -dy*2)))])
        elif self.mode == "PAN_TILT":
            turn = Matrix.Rotation(dx * 1.5, 3, "Y") @ Matrix.Rotation(-dy * 1.5, 3, "X")
            self.obj.rotation_euler = (self.rotation.to_matrix() @ turn).to_euler(self.rotation.order, self.rotation)
            self.obj.update_tag()
        else:
            direction = Vector((0, 0, -dy*1.5)) if self.mode == "DOLLY" else Vector((-dx, -dy, 0))
            self.set(Vector(self.original) + self.inverse @ self.basis @ (direction * self.units))

    def complete(self, ctx, cancel):
        result = self.channel.values()
        if cancel or self.time != ctx.scene.frame_current_final or self.obj != ctx.scene.camera:
            self.set(self.original)
            return False
        if all(abs(a - b) < 1e-6 for a, b in zip(result, self.original)):
            return False
        # A first gesture at the end of the shot establishes both poses.
        # Respect existing authored animation and never overwrite its first key.
        if self.time > self.start and not self.channel.fcurves():
            self.set(self.original)
            self.channel.insert(self.start)
            self.set(result)
        self.channel.insert(self.time)
        focus(ctx)
        canvas.status["text"] = "已记录相机关键帧 · Shift 微调 · V 退出运镜"
        return True
