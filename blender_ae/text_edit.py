# SPDX-License-Identifier: GPL-3.0-or-later
"""Use Blender's text caret, selection, line breaks and IME in the composition."""

import sys

import bpy
from bpy.props import BoolProperty, FloatVectorProperty, StringProperty

from . import canvas, engine, inline, model, workspace

_OVERLAYS = (
    "show_overlays", "show_outline_selected", "show_cursor", "show_object_origins",
    "show_relationship_lines", "show_ortho_grid", "show_floor", "show_extras",
    "show_text", "show_axis_x", "show_axis_y", "show_axis_z", "show_bones",
)
_STYLES = ("use_bold", "use_italic", "use_underline", "use_small_caps", "material_index", "kerning")


def editable(row):
    return bool(row and row.obj and row.obj.type == "FONT" and row.obj.data.is_editable and not row.locked)


def panel(c, row, y):
    from . import animation, fonts
    from .timeline import color_field, value_field

    w, data, uid = c.width, row.obj.data, row.name
    c.btn(7, y + 1, w - 75, 18, "", "font_menu", uid, bg=canvas.FIELD)
    c.label(11, y + 10, fonts.label(data), canvas.TEXT, 10.5, w - 98)
    c.arrow(w - 76, y + 10, True, canvas.DIM)
    c.iconbtn(w - 66, y, 21, 20, "FILE_FOLDER", "load_font", uid, size=14)
    c.btn(w - 45, y, 39, 20, "改字", "type_text", uid, col=canvas.BLUE, bg=None)
    y += 23
    channels = animation.channels(row)

    def number(x, cy, width, key, label):
        ch = channels[key]
        c.stopwatch(x + 7, cy, bool(ch.fcurves()), canvas.PANEL)
        c.hit(x, cy - 8, 15, 16, "clock", uid, key)
        c.label(x + 17, cy, label, canvas.DIM, 10, 31)
        value_field(c, x + 41, cy, width - 44, row, key, ch, 0, ch.values()[0], canvas.PANEL)

    half = (w - 16) / 2
    for left, right in ((("text:size", "字号"), ("text:leading", "行距")), (("L", "字距"), ("text:word", "词距"))):
        number(7, y + 9, half, *left)
        number(9 + half, y + 9, half, *right)
        y += 19
    if "text:width" in channels:
        number(7, y + 9, half, "text:width", "栏宽")
    c.label(11 + half, y + 9, "填充", canvas.DIM, 10)
    color_field(c, 38 + half, y + 9, half - 31, row, "motion_fill", animation.resolve(row, "motion_fill"))
    y += 20
    for i, (key, label) in enumerate((("LEFT", "左对齐"), ("CENTER", "居中"), ("RIGHT", "右对齐"))):
        width = (w - 18) / 3
        active = data.align_x == key
        c.btn(7 + (width + 2) * i, y, width, 18, label, "type_align", uid, key,
              col=canvas.BLUE if active else canvas.TEXT, bg=canvas.FIELD if active else canvas.CARD, size=10)
    return y + 22


def sync(row, *, ensure=True):
    from . import lettering, text_motion

    obj = row.obj
    if ensure:
        engine.ensure_text_font(obj.data)
        if not row.label and obj.get("bae_text_name") == obj.name:
            obj.name = obj.data.body.partition("\n")[0].strip()[:64] or "文字"
            obj["bae_text_name"] = obj.name
    text_motion.sync(obj)
    lettering.sync_text(obj)
    obj.data.update_tag()
    obj.update_tag()


def header(c):
    c.rect(0, 0, c.width, 26, canvas.PANEL)
    shortcut = "⌘ + Return" if sys.platform == "darwin" else "Ctrl + Enter"
    c.label(10, 13, "编辑文字", canvas.BLUE, 11, c.width - 125)
    c.label(73, 13, "回车换行    " + shortcut + " 确认    Esc 取消", canvas.DIM, 10.5, c.width - 196)
    c.btn(c.width - 114, 3, 50, 20, "取消", "type_cancel", bg=None)
    c.btn(c.width - 61, 3, 51, 20, "完成", "type_done", bg="205a91", col="ffffff")


def over_view(area, event):
    region = workspace.region(area)
    x, y = event.mouse_x - region.x, event.mouse_y - region.y
    return 0 <= x < region.width and 0 <= y < region.height


def edit_key(event):
    # Route keyboard edits through the same modal operator in both panels.
    # Passing individual keystrokes to the viewport would put native edit-mode
    # steps on the main undo stack and reopen edit mode after confirmation.
    k, ctrl = event.type, inline.primary(event)
    if k == "RET":
        bpy.ops.font.line_break()
    elif ctrl and k in {"A", "X", "C", "V"}:
        {"A": bpy.ops.font.select_all, "X": bpy.ops.font.text_cut,
         "C": bpy.ops.font.text_copy, "V": bpy.ops.font.text_paste}[k]()
    elif k in {"BACK_SPACE", "DEL"}:
        action = "PREVIOUS" if k == "BACK_SPACE" else "NEXT"
        bpy.ops.font.delete(type=action + ("_WORD" if ctrl else "_OR_SELECTION"))
    elif k in {"LEFT_ARROW", "RIGHT_ARROW", "UP_ARROW", "DOWN_ARROW", "HOME", "END"}:
        cmd = bpy.ops.font.move_select if event.shift else bpy.ops.font.move
        horizontal = "WORD" if ctrl or event.alt else "CHARACTER"
        cmd(type={
            "LEFT_ARROW": "LINE_BEGIN" if event.oskey else "PREVIOUS_" + horizontal,
            "RIGHT_ARROW": "LINE_END" if event.oskey else "NEXT_" + horizontal,
            "UP_ARROW": "PREVIOUS_LINE",
            "DOWN_ARROW": "NEXT_LINE",
            "HOME": "TEXT_BEGIN" if ctrl else "LINE_BEGIN",
            "END": "TEXT_END" if ctrl else "LINE_END",
        }[k])
    elif not ctrl or event.alt:
        token = event.unicode or (" " if k == "SPACE" else "")
        if token and token.isprintable():
            bpy.ops.font.text_insert(text=token)


class BAE_OT_type(bpy.types.Operator):
    bl_idname = "bae.type_text"
    bl_label = "编辑文字"
    bl_options = {"UNDO"}

    uid: StringProperty(options={"SKIP_SAVE"})
    place_at: BoolProperty(options={"SKIP_SAVE"})
    cursor: FloatVectorProperty(size=3, options={"SKIP_SAVE"})
    view_angles: FloatVectorProperty(size=3, options={"SKIP_SAVE"})
    at_mouse: BoolProperty(options={"SKIP_SAVE"})
    body: StringProperty(name="源文本", options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        if canvas.typing or ctx.mode != "OBJECT" or not workspace.here(ctx):
            return {"CANCELLED"}
        s = ctx.scene
        p = s.bae
        area = next((a for a in ctx.screen.areas if a.type == "VIEW_3D"), None)
        self.created = not self.uid
        self.previous = (p.focus, [r.name for r in model.selection(s)], p.scroll)
        if self.created:
            if not area:
                self.report({"INFO"}, "请先返回合成预览")
                return {"CANCELLED"}
            row = engine.create(s, "TEXT", "文字", text="文字", color=(1, 1, 1, 1))
            self.uid = row.name
            obj = row.obj
            obj.data.body = ""
            obj.data.size = p.width * 0.06
            if self.place_at:
                obj.location = self.cursor
                obj.rotation_euler = self.view_angles
                obj.data.align_x = "LEFT"
                obj.data.align_y = "BOTTOM_BASELINE"
            p.scroll = 0
            ctx.view_layer.update()
        else:
            row = p.layers.get(self.uid)
            if not editable(row):
                return {"CANCELLED"}
            obj = row.obj
            if (not area or obj.name not in ctx.view_layer.objects or obj.hide_select
                    or not obj.visible_get(view_layer=ctx.view_layer)):
                self.body = obj.data.body
                return ctx.window_manager.invoke_props_dialog(self, width=390, title="编辑文字", confirm_text="完成")
        if ctx.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        if p.tool:
            from . import point_tools

            point_tools.stop(s)
        canvas.key_selection.clear()
        model.select(s, row)
        from . import fonts

        fonts.warm()
        self.scene_id, self.area_id = s.session_uid, area.as_pointer()
        self.original = obj.data.body
        self.alignment = obj.data.align_x
        self.styles = [tuple(getattr(f, k) for k in _STYLES) for f in obj.data.body_format]
        overlay = area.spaces.active.overlay
        self.overlay = {k: getattr(overlay, k) for k in _OVERLAYS}
        with ctx.temp_override(area=area, region=workspace.region(area)):
            if ctx.active_object != obj or not bpy.ops.object.mode_set.poll():
                return self.end(ctx, area, cancel=True)
            bpy.ops.object.mode_set(mode="EDIT")
            if ctx.mode != "EDIT_TEXT":
                return self.end(ctx, area, cancel=True)
            for key in _OVERLAYS:
                setattr(overlay, key, key == "show_overlays")
            if self.at_mouse:
                bpy.ops.font.selection_set("INVOKE_DEFAULT")
            elif self.original:
                bpy.ops.font.select_all()
        canvas.typing.update(cmd=("type_text", self.uid), area=self.area_id)
        ctx.window_manager.modal_handler_add(self)
        workspace.redraw(ctx)
        return {"RUNNING_MODAL"}

    def draw(self, ctx):
        self.layout.activate_init = True
        self.layout.textbox(self, "body", text="", initial_visible_lines=5)

    def execute(self, ctx):
        row = ctx.scene.bae.layers.get(self.uid)
        if not editable(row):
            return {"CANCELLED"}
        row.obj.data.body = self.body
        sync(row)
        workspace.redraw(ctx)
        return {"FINISHED"}

    def end(self, ctx, area, *, cancel=False):
        from .dialogs import finish

        canvas.typing.clear()
        if area and area.type == "VIEW_3D":
            overlay = area.spaces.active.overlay
            for key, value in self.overlay.items():
                setattr(overlay, key, value)
        s = ctx.scene
        if not s or s.session_uid != self.scene_id:
            return {"CANCELLED"}
        row = s.bae.layers.get(self.uid)
        if not row or not row.obj:
            return {"CANCELLED"}
        if ctx.mode == "EDIT_TEXT" and ctx.edit_object == row.obj:
            bpy.ops.object.mode_set(mode="OBJECT")
        data = row.obj.data
        if self.created and (cancel or not data.body):
            engine.delete(s, row)
            focus, selected, s.bae.scroll = self.previous
            model.select_ids(s, selected, focus=focus)
            cancel = True
        else:
            if cancel:
                data.body = self.original
                data.align_x = self.alignment
                for f, values in zip(data.body_format, self.styles):
                    for key, value in zip(_STYLES, values):
                        setattr(f, key, value)
            elif self.created:
                row.obj["bae_text_name"] = row.obj.name
            sync(row, ensure=not cancel)
        s.bae.pointer = "SELECT"
        finish(ctx)
        return {"CANCELLED"} if cancel else {"FINISHED"}

    def cancel(self, ctx):
        if hasattr(self, "area_id"):
            self.end(ctx, self.area(ctx), cancel=True)

    def area(self, ctx):
        return next((a for a in ctx.screen.areas if a.as_pointer() == self.area_id), None)

    def modal(self, ctx, event):
        area = self.area(ctx)
        k = event.type
        if not area or ctx.mode != "EDIT_TEXT" or not workspace.here(ctx):
            return self.end(ctx, area)
        if k in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self.end(ctx, area, cancel=True)
        if k == "WINDOW_DEACTIVATE":
            return self.end(ctx, area)
        if event.value == "PRESS" and inline.primary(event) and event.shift and k in {"L", "C", "R"}:
            ctx.edit_object.data.align_x = {"L": "LEFT", "C": "CENTER", "R": "RIGHT"}[k]
            workspace.redraw(ctx)
            return {"RUNNING_MODAL"}
        if event.value == "PRESS" and (
            k in {"NUMPAD_ENTER", "TAB"} or k == "RET" and inline.primary(event)
        ):
            return self.end(ctx, area)
        inside = over_view(area, event)
        if k == "LEFTMOUSE" and event.value == "PRESS":
            if not inside:
                return self.end(ctx, area) | {"PASS_THROUGH"}
            c, reg = canvas.views.get(self.area_id), workspace.region(area)
            if c:
                cmd = c.find(*c.coords(event.mouse_x - reg.x, event.mouse_y - reg.y))
                if cmd in {("type_done",), ("type_cancel",)}:
                    return self.end(ctx, area, cancel=cmd == ("type_cancel",))
        if k.startswith("TIMER") or k in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            return {"PASS_THROUGH"}
        if event.value == "PRESS" or k == "TEXTINPUT":
            if inside and not (
                event.unicode or k in {"SPACE", "RET", "BACK_SPACE", "DEL", "HOME", "END"}
                or k.endswith("_ARROW") or inline.primary(event) and k in {"A", "X", "C", "V", "Z", "Y"}
            ):
                return {"PASS_THROUGH"}
            with ctx.temp_override(area=area, region=workspace.region(area)):
                edit_key(event)
            return {"RUNNING_MODAL"}
        return {"PASS_THROUGH"} if inside else {"RUNNING_MODAL"}
