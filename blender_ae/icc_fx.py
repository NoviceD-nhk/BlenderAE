# SPDX-License-Identifier: GPL-3.0-or-later
"""Profile controls shared by material and compositor variants."""

from base64 import b64decode, b64encode
from pathlib import Path

import bpy
from bpy.props import StringProperty

from . import color_tables as tables
from . import icc, materials

DEFAULT = {
    "src": "linear",
    "dst": "srgb",
    "intent": "relative",
    "lin_src": False,
    "lin_dst": False,
    "compensate": False,
    "scene_ref": "project",
}
SIDES = ("src", "dst")
SCENE = {"project": "使用项目设置", "on": "开启", "off": "关闭"}
CHOICES = {"intent": icc.INTENTS, "scene_ref": SCENE}
TAG = "bae_icc_"


def compositor_cube(g, components):
    image = materials.node(g.t, "CompositorNodeImage", 0)
    image["bae_table_tap"] = True
    image.label = "嵌入的 ICC 颜色表"
    size = tables.SIZE
    x, y, b = [g.mul(size - 1, f) for f in components]
    lo = g.op("FLOOR", b)
    hi = g.minimum(size - 1, g.add(lo, 1))

    def plane(i):
        uv = g.combine(tables.texel(g, g.add(x, g.mul(i, size)), size**2), tables.texel(g, y, size), 1.0)
        n = materials.node(g.t, "CompositorNodeMapUV", 0)
        n.inputs["Interpolation"].default_value = "Bilinear"
        for label in ("Extension X", "Extension Y"):
            n.inputs[label].default_value = "Extend"
        g.wire(image.outputs[0], n.inputs["Image"])
        g.wire(uv, n.inputs["UV"])
        return n.outputs[0]

    return tables.mix3(g, g.minus(b, lo), plane(lo), plane(hi))


def build(g):
    g.t["bae_icc"] = True
    raw = g.parts(g.color)
    original = g.combine(*(tables.encode(g, x) for x in raw))
    components = [g.op("SQRT", g.clip(x)) for x in raw]
    function = tables.cube if g.t.bl_idname == "ShaderNodeTree" else compositor_cube
    custom = function(g, components)
    toggle = g.make("Value")
    toggle.name = "BA.UseTable"
    toggle.label = "使用嵌入颜色表"
    toggle.outputs[0].default_value = 0.0
    color = tables.mix3(g, toggle.outputs[0], original, custom)
    return tables.mix3(g, g.parameter("混合", 1), g.color, color)


def settings(tree):
    return {k: tree.get(TAG + k, v) for k, v in DEFAULT.items()}


def profile(tree, side, options, data):
    name = options[side]
    if name != "icc":
        return icc.builtin(name)
    if side not in data:
        blob = tree.get(TAG + "data_" + side, "")
        if not blob or len(blob) > icc.MAX_FILE * 4 // 3 + 8:
            raise ValueError("请重新选择配置文件")
        return icc.read(b64decode(blob, validate=True))
    return icc.read(data[side][1])


def project_compensation():
    from . import project

    return all(s.bae.scene_profiles for s in project.scenes())


def set_compensation(enabled):
    """The switch belongs to this .blend, including nested compositions."""
    from . import project

    if project_compensation() == enabled:
        return
    targets = {}
    for scene in project.scenes():
        for row in scene.bae.layers:
            if row.obj:
                for fx in materials.effects(row.obj):
                    t = fx.node_tree
                    if t and t.get("bae_icc") and settings(t)["scene_ref"] == "project":
                        targets[t] = fx
    # Check all embedded profiles and nodes before committing the switch.
    tables_to_set = []
    for t, fx in targets.items():
        opts = settings(t)
        src, dst = [profile(t, side, opts, {}) for side in SIDES]
        if src.scene == dst.scene:
            continue
        if not tables.taps_for(t, "") or not t.nodes.get("BA.UseTable"):
            raise ValueError("转换节点已被修改，无法更新项目颜色设置")
        tables_to_set.append((fx, bake(src, dst, opts, enabled)))
    for fx, pixels in tables_to_set:
        tables.apply(fx, "ICC · 颜色转换", pixels)
    for scene in project.scenes():
        scene.bae.scene_profiles = enabled


def bake(src, dst, opts, enabled):
    return icc.bake(
        tables.SIZE,
        src,
        dst,
        scene_compensation=enabled,
        **{k: v for k, v in opts.items() if k not in (*SIDES, "scene_ref")},
    )


def update(fx, options=None, data=None):
    t = fx.node_tree
    opts = {**settings(t), **(options or {})}
    data = data or {}
    for side in data:
        opts[side] = "icc"
    if not t.get("bae_icc") or not t.nodes.get("BA.UseTable"):
        raise ValueError("转换节点已被修改，无法替换颜色表")
    if opts["src"] == "linear" and opts["dst"] == "srgb" and not opts["lin_dst"]:
        clear_table(fx)
    else:
        src, dst = [profile(t, key, opts, data) for key in SIDES]
        mode = opts["scene_ref"]
        if mode not in SCENE:
            raise ValueError("请选择场景参照补偿模式")
        output = bake(src, dst, opts, project_compensation() if mode == "project" else mode == "on")
        tables.apply(fx, "ICC · 颜色转换", output)
    for key in DEFAULT:
        t[TAG + key] = opts[key]
    for side, (name, blob) in data.items():
        t[TAG + "file_" + side] = name
        t[TAG + "data_" + side] = b64encode(blob).decode("ascii")
    t.update_tag()


def clear_table(fx):
    t = fx.node_tree
    toggle = t.nodes.get("BA.UseTable")
    if not toggle:
        raise ValueError("找不到颜色表开关")
    toggle.outputs[0].default_value = 0
    images = set()
    for n in t.nodes:
        if n.get("bae_table_tap") and n.image:
            images.add(n.image)
            n.image = None
    for image in images:
        if not image.users and image.get("bae_table"):
            bpy.data.images.remove(image)
    if "bae_filename" in fx:
        del fx["bae_filename"]


def reset(fx):
    clear_table(fx)
    tree = fx.node_tree
    for key in list(tree.keys()):
        if key.startswith(TAG):
            del tree[key]
    tree.update_tag()


def find(row, key):
    if row and row.obj and not row.locked:
        for n in materials.effects(row.obj):
            if n.get("bae_fx") == key and n.node_tree.get("bae_icc"):
                return n
    raise ValueError("请选择含颜色配置文件转换的可编辑图层")


class BAE_OT_profile(bpy.types.Operator):
    bl_idname = "bae.profile"
    bl_label = "选择 RGB 或灰度配置文件"
    bl_options = {"UNDO"}
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(default="*.icc;*.icm", options={"HIDDEN", "SKIP_SAVE"})
    uid: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    fx: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    side: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, ctx, event):
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        from .dialogs import finish

        try:
            if self.side not in SIDES:
                raise ValueError("请选择输入或输出配置文件")
            n = find(ctx.scene.bae.layers.get(self.uid), self.fx)
            path = Path(bpy.path.abspath(self.filepath))
            if (
                path.suffix.lower() not in {".icc", ".icm"}
                or not path.is_file()
                or path.stat().st_size > icc.MAX_FILE
            ):
                raise ValueError("请选择不超过 16 MB 的 .icc 或 .icm 文件")
            update(n, data={self.side: (path.name, path.read_bytes())})
        except (ValueError, OSError, RuntimeError) as exc:
            self.report({"WARNING"}, str(exc) if isinstance(exc, ValueError) else "读取配置文件失败")
            return {"CANCELLED"}
        finish(ctx)
        return {"FINISHED"}


def title(tree, side, key):
    if key == "icc":
        return tree.get(TAG + "file_" + side, "嵌入配置文件")
    return SCENE.get(key, icc.PRESETS.get(key, icc.INTENTS.get(key, "未选择")))


def action(ctx, row, uid, choice):
    n = find(row, uid)
    t = n.node_tree
    current = settings(t)
    name, _, value = choice.partition("|")
    if name not in DEFAULT:
        raise ValueError("未知的颜色设置")
    if name in SIDES or name in CHOICES:
        names = dict(CHOICES.get(name, icc.PRESETS))
        if name in SIDES and t.get(TAG + "file_" + name):
            names["icc"] = "已嵌入 · " + title(t, name, "icc")
        if value:
            if value not in names:
                raise ValueError("请选择有效的配置文件")
            update(n, {name: value})
            return True

        def draw(self, context):
            for k, label in names.items():
                op = self.layout.operator(
                    "bae.action", text=label, icon="CHECKMARK" if current[name] == k else "NONE"
                )
                op.action, op.uid, op.option = "icc", uid, name + "|" + k
            if name in SIDES:
                self.layout.separator()
                op = self.layout.operator("bae.profile", text="载入 ICC 配置文件…", icon="FILE_FOLDER")
                op.uid, op.fx, op.side = row.name, uid, name

        ctx.window_manager.popup_menu(
            draw,
            title={
                "src": "输入配置文件",
                "dst": "输出配置文件",
                "intent": "意图",
                "scene_ref": "场景参照补偿",
            }[name],
        )
        return False
    update(n, {name: not current[name]})
    return True


def panel(c, y, n):
    from . import canvas as ui

    t = n.node_tree
    opts = settings(t)
    fields = (
        ("src", "输入配置文件"),
        ("lin_src", "线性化输入配置文件"),
        ("dst", "输出配置文件"),
        ("lin_dst", "线性化输出配置文件"),
        ("intent", "意图"),
        ("compensate", "使用黑场补偿"),
        ("scene_ref", "场景参照补偿"),
    )
    w = c.width
    for key, label in fields:
        value = opts[key]
        if c.top - 3 <= y < c.bottom - 8:
            if key in SIDES or key in CHOICES:
                x = min(118, w * 0.445)
                c.label(29, y + 10, label, ui.TEXT, 9.9, x - 32)
                c.rect(x, y + 2, w - x - 14, 16, "171717")
                c.label(x + 5, y + 10, title(t, key, value), ui.BLUE, 9.6, w - x - 38)
                c.arrow(w - 22, y + 10, True)
                c.hit(x, y, w - x - 10, 20, "icc", n["bae_fx"], key)
            else:
                disabled = key == "compensate" and opts["intent"] == "absolute"
                c.checkbox(29, y + 10, value, not disabled)
                c.label(47, y + 10, label, ui.QUIET if disabled else ui.TEXT, 9.9, w - 55)
                if not disabled:
                    c.hit(24, y, w - 38, 20, "icc", n["bae_fx"], key)
        y += 20
    return y
