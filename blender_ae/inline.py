# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit the search boxes in their own canvas, without opening a second window."""

import bpy
from bpy.props import StringProperty

from . import canvas, workspace

FIELDS = {
    "search": ("query", "library_scroll", "RIGHT"),
    "layer_search": ("layer_filter", "scroll", "TIME"),
    "project_search": ("project_filter", "inspector_scroll", "LEFT"),
    "font_search": ("font_filter", "font_scroll", "RIGHT"),
}


def primary(event):
    return event.ctrl or event.oskey


class Line:
    """Indices refer to Unicode characters, not bytes or display pixels."""

    def __init__(self, text):
        self.text = text
        self.anchor, self.pos, self.first = 0, len(text), 0
        self.undo, self.redo = [], []

    @property
    def selection(self):
        return sorted((self.anchor, self.pos))

    def snapshot(self):
        return self.text, self.anchor, self.pos

    def replace(self, value):
        a, b = self.selection
        value = value[: max(0, 512 - len(self.text) + b - a)]
        self.undo.append(self.snapshot())
        del self.undo[:-80]
        self.redo.clear()
        self.text = self.text[:a] + value + self.text[b:]
        self.pos = self.anchor = a + len(value)

    def move(self, pos, extend):
        self.pos = min(len(self.text), max(0, pos))
        if not extend:
            self.anchor = self.pos

    def step(self, direction, word):
        p = self.pos
        if not word:
            return p + direction
        while 0 <= p + min(0, direction) < len(self.text) and self.text[p + min(0, direction)].isspace():
            p += direction
        while 0 <= p + min(0, direction) < len(self.text) and not self.text[p + min(0, direction)].isspace():
            p += direction
        return p

    def key(self, event, wm):
        key, ctrl, shift = event.type, primary(event), event.shift
        a, b = self.selection
        if ctrl and key in {"A", "F"}:
            self.anchor, self.pos = 0, len(self.text)
        elif ctrl and key in {"C", "X"}:
            if a < b:
                wm.clipboard = self.text[a:b]
                if key == "X":
                    self.replace("")
        elif ctrl and key == "V":
            self.replace(" ".join(wm.clipboard.splitlines()).replace("\t", " "))
        elif ctrl and key in {"Z", "Y"}:
            src, dst = (self.redo, self.undo) if shift or key == "Y" else (self.undo, self.redo)
            if src:
                dst.append(self.snapshot())
                self.text, self.anchor, self.pos = src.pop()
        elif key in {"HOME", "END"} or event.oskey and key in {"LEFT_ARROW", "RIGHT_ARROW"}:
            self.move(0 if key in {"HOME", "LEFT_ARROW"} else len(self.text), shift)
        elif key in {"LEFT_ARROW", "RIGHT_ARROW"}:
            left = key == "LEFT_ARROW"
            pos = a if left else b
            if shift or a == b:
                pos = self.step(-1 if left else 1, ctrl or event.alt)
            self.move(pos, shift)
        elif key in {"BACK_SPACE", "DEL"}:
            if a == b:
                self.move(self.step(-1 if key == "BACK_SPACE" else 1, ctrl or event.alt), True)
            self.replace("")
        elif not ctrl or (event.alt and not event.oskey):
            token = event.unicode or (" " if key == "SPACE" else "")
            if token and token.isprintable():
                self.replace(token)

    def draw(self, c, x, y, width):
        # Keep the insertion point visible, even for long, mixed-width strings.
        text = self.text
        px = max(9, round(10.5 * c.scale))

        def measure(i, j):
            return canvas.text_width(text[i:j], px) / c.scale

        self.first = min(self.first, self.pos)
        while self.first < self.pos and measure(self.first, self.pos) > width:
            self.first += 1
        while self.first > 0 and measure(self.first - 1, len(text)) <= width:
            self.first -= 1
        end = self.first
        while end < len(text) and measure(self.first, end + 1) <= width:
            end += 1
        self.xs = [x + measure(self.first, j) for j in range(self.first, end + 1)]
        a, b = self.selection
        if a != b:
            lo, hi = max(a, self.first), min(b, end)
            if lo < hi:
                start = self.xs[lo - self.first]
                c.rect(start, y - 7, self.xs[hi - self.first] - start, 14, "275784")
        c.label(x, y, text[self.first:end], "eeeeee", 10.5)
        c.rect(self.xs[self.pos - self.first], y - 6.5, 1, 13, "ffffff")

    def click(self, x, extend):
        if hasattr(self, "xs"):
            i = min(range(len(self.xs)), key=lambda j: abs(self.xs[j] - x))
            self.move(self.first + i, extend)


class BAE_OT_search(bpy.types.Operator):
    bl_idname = "bae.search_inline"
    bl_label = "在面板中搜索"
    bl_options = {"INTERNAL"}

    scope: StringProperty(options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        self.field, self.scroll, role = FIELDS[self.scope]
        area = next((a for a in ctx.screen.areas if workspace.role(a) == role), None)
        if not area or canvas.typing:
            return {"CANCELLED"}
        p = ctx.scene.bae
        if self.scope == "search" and not workspace.node_area(ctx):
            p.font_picker = ""
            p.folded = "|".join(k for k in p.folded.split("|") if k != "dock:library")
            p.dock_motion = False
        self.area_id = area.as_pointer()
        self.scene_id = ctx.scene.session_uid
        self.initial = getattr(p, self.field)
        self.start_scroll = getattr(p, self.scroll)
        self.line = Line(self.initial)
        self.dragging = False
        canvas.typing.update(cmd=(self.scope,), line=self.line, area=self.area_id)
        canvas.active_panel = self.area_id
        ctx.window_manager.modal_handler_add(self)
        area.tag_redraw()
        return {"RUNNING_MODAL"}

    def finish(self, ctx, *, forward=False):
        if canvas.typing.get("line") is self.line:
            canvas.typing.clear()
            workspace.redraw(ctx)
        return {"CANCELLED", "PASS_THROUGH"} if forward else {"CANCELLED"}

    def cancel(self, ctx):
        self.finish(ctx)

    def modal(self, ctx, event):
        if (canvas.typing.get("line") is not self.line or not workspace.here(ctx)
                or ctx.scene.session_uid != self.scene_id):
            return self.finish(ctx, forward=True)
        p = ctx.scene.bae
        key = event.type
        if key == "WINDOW_DEACTIVATE":
            return self.finish(ctx, forward=True)
        if key.startswith("TIMER"):
            return {"PASS_THROUGH"}
        if key in {"WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}:
            return {"PASS_THROUGH"}
        if key == "MOUSEMOVE" and not self.dragging:
            return {"PASS_THROUGH"}
        if key == "LEFTMOUSE" and event.value == "RELEASE":
            self.dragging = False
            return {"RUNNING_MODAL"}
        if event.value != "PRESS" and key not in {"MOUSEMOVE", "TEXTINPUT"}:
            return {"RUNNING_MODAL"}
        area = next((a for a in ctx.screen.areas if a.as_pointer() == self.area_id), None)
        if not area:
            return self.finish(ctx, forward=True)
        if self.scope == "font_search":
            from . import fonts

            if not p.font_picker or p.focus != p.font_picker:
                return self.finish(ctx, forward=True)
            if key in {"UP_ARROW", "DOWN_ARROW", "NUMPAD_ENTER", "RET"}:
                items = fonts.matches(self.line.text)
                if items:
                    p.font_index = min(p.font_index, len(items) - 1)
                    if key in {"RET", "NUMPAD_ENTER"}:
                        self.finish(ctx)
                        bpy.ops.bae.action(action="font_choice", uid=p.focus, option=items[p.font_index])
                        return {"CANCELLED"}
                    p.font_index = max(0, min(len(items) - 1, p.font_index + (1 if key == "DOWN_ARROW" else -1)))
                    view = canvas.views.get(self.area_id)
                    y = p.font_index * fonts.HEIGHT
                    height = int(view.height - 73) if view else 160
                    p.font_scroll = max(0, min(y, max(p.font_scroll, y + fonts.HEIGHT - height)))
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            if key == "ESC":
                p.font_picker = ""
        if key in {"RET", "NUMPAD_ENTER", "TAB", "ESC"}:
            if key == "ESC":
                setattr(p, self.field, self.initial)
                setattr(p, self.scroll, self.start_scroll)
            return self.finish(ctx)
        if key in {"MIDDLEMOUSE", "RIGHTMOUSE", "LEFTMOUSE", "MOUSEMOVE"}:
            c = canvas.views.get(self.area_id)
            region = workspace.region(area)
            if not c or not region or key in {"MIDDLEMOUSE", "RIGHTMOUSE"}:
                return self.finish(ctx, forward=True)
            x, y = c.coords(event.mouse_x - region.x, event.mouse_y - region.y)
            cmd = c.find(x, y)
            if key == "MOUSEMOVE" or cmd == (self.scope,):
                self.line.click(x, key == "MOUSEMOVE" or event.shift)
                self.dragging = True
            elif cmd == ("clear", self.scope):
                self.line.anchor, self.line.pos = 0, len(self.line.text)
                self.line.replace("")
            else:
                if self.scope == "font_search" and cmd[:1] != ("scroll",):
                    p.font_picker = ""
                return self.finish(ctx, forward=True)
        else:
            self.line.key(event, ctx.window_manager)
        if getattr(p, self.field) != self.line.text:
            setattr(p, self.field, self.line.text)
            setattr(p, self.scroll, 0)
            if self.scope == "font_search":
                p.font_index = 0
        area.tag_redraw()
        return {"RUNNING_MODAL"}
