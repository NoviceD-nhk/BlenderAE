# SPDX-License-Identifier: GPL-3.0-or-later
"""Project list and source metadata in the left dock."""

from . import canvas as ui
from . import icons, model, preview, project
from .canvas import BLUE, BORDER, DIM, QUIET, TEXT
from .timeline import num
from .timing import clock

HEIGHT = 17


def solid_color(rgba):
    def channel(x):
        x = min(1, max(0, x))
        return round(255 * (x * 12.92 if x < 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055))

    return "".join(f"{channel(v):02x}" for v in rgba[:3])


def info(c, scene, entry, records, selected):
    w = c.width
    top = 33
    thumb = min(108, w * 0.406)
    h = min(75, thumb * 9 / 16)
    x = thumb + 13
    c.rect(6, top, thumb, h, "050505")
    a = entry.asset
    data = []
    if entry.width and entry.height:
        scale = min(thumb / entry.width, h / entry.height)
        mw, mh = entry.width * scale, entry.height * scale
        mx, my = 6 + (thumb - mw) / 2, top + (h - mh) / 2
        if entry.scene:
            preview.thumbnail(c, entry.scene, mx, my, mw, mh)
        elif entry.kind == "SOLID":
            c.rect(mx, my, mw, mh, solid_color(a.color))
        elif a.image:
            preview.asset_thumbnail(c, scene, a.image, mx, my, mw, mh)
        else:
            c.icon(6 + thumb / 2, top + h / 2, "FILE_IMAGE", DIM, 21)
        data.append(f"{entry.width} × {entry.height}  (1.00)")
        if entry.seconds:
            data.append(clock(entry.seconds * entry.fps, entry.fps))
            data.append(f"{num(entry.fps, 3)} 帧/秒")
    elif entry.kind == "FOLDER":
        c.icon(6 + thumb / 2, top + h / 2, "FILE_FOLDER", DIM, 24)
        data.append(f"文件夹   {sum(q.parent == entry.uid for q in records.values())} 项")
    else:
        c.icon(6 + thumb / 2, top + h / 2, "UI_SPEAKER", DIM, 24)
        if a.sound:
            channels = {"MONO": "单声道", "STEREO": "立体声"}.get(a.sound.channels, "多声道")
            data.append(f"{a.sound.samplerate} Hz   {channels}")
        data.append(f"{num(a.seconds, 3)} 秒")
    if len(data) < 3 and entry.kind != "FOLDER":
        data.append(f"已使用 {sum(1 for _ in project.uses(entry))} 次")
        if a and a.image and a.image.packed_file and len(data) < 3:
            data.append("已打包")
    text = entry.title if len(selected) < 2 else f"已选中 {len(selected)} 项"
    c.label(x, top + 6, text, TEXT, 11.3, w - x - 7)
    for j, line in enumerate(data):
        c.label(x, top + 20 + j * 13.5, line, DIM, 9.9, w - x - 6)
    if entry.scene == scene:
        c.hit(4, top, w - 9, max(h, 55), "settings")
    else:
        c.hit(4, top, w - 9, max(h, 55), "source_open", entry.uid)
    return max(top + h + 10, min(128, c.height * 0.274))


def draw(c, ctx):
    scene = ctx.scene
    p = scene.bae
    w, h = c.width, c.height
    records = project.items()
    current = project.scene_key(scene)
    chosen = [x for x in project.selection(scene) if x in records]
    selected = set(chosen or (current,))
    entry = records.get(chosen[-1] if chosen else current)
    if not entry:
        return
    y = info(c, scene, entry, records, chosen)
    c.search(5, y, w - 11, p.project_filter, "project_search")
    y += 24
    compact = w < 202
    if compact:
        namecol = max(60, w - 58)
        marker = namecol
        kind = namecol + 4
        size = w
    else:
        # Reserve enough physical pixels for the resolution at this DPI
        # before sharing the remaining space with the name and type.
        digits = 5 if any(max(item.width or 0, item.height or 0) > 9999 for item in records.values()) else 4
        example = "8" * digits
        width = ui.text_width(example + "×" + example, round(9.1 * c.scale)) / c.scale
        size = w - max(56, width + 11)
        tag = 17 if w < 248 else 20
        namecol = min(size - tag - 42, w * 0.565)
        marker = namecol + tag
        kind = marker + 4
    c.rect(0, y, w, 17, ui.RULER)
    for x in (8, namecol, marker, size):
        if x < w:
            c.rect(x, y + 3, 0.7, 11, BORDER)
    if not compact:
        c.icon((namecol + marker) / 2, y + 8.5, "UI_LABEL", DIM, 12.3)
    for key, label, l, r in (
        ("name", "名称", 10, namecol),
        ("kind", "类型", marker, size),
        ("size", "大小", size, w - 5),
    ):
        if r - l < 27:
            continue
        if c.hover == ("source_sort", key):
            c.rect(l, y + 1, r - l, 15, ui.HOVER)
        c.label(l + 4, y + 8.5, label, DIM, 10.7, r - l - 5)
        if p.project_sort.lstrip("-") == key:
            xx = r - 7
            d = 1 if p.project_sort.startswith("-") else -1
            c.polygon(((xx - 4, y + 8 - d), (xx + 4, y + 8 - d), (xx, y + 8 + 3 * d)), BLUE)
        c.hit(l, y, r - l, 17, "source_sort", key)
    c.top, c.bottom = y + 17, h - 20
    visible = list(project.tree(scene, records))
    c.project_order = [row.uid for row, _ in visible]
    maximum = max(0, HEIGHT * len(visible) - (c.bottom - c.top))
    y = c.top - min(p.inspector_scroll, maximum)
    folded = set(p.folded.split("|"))
    for item, level in visible:
        if y >= c.top - 3 and y < c.bottom - 7:
            cmd = ("source", item.uid)
            active = item.uid in selected
            if active or c.hover == cmd:
                c.rect(0, y, w - 4, HEIGHT - 0.5, ui.FOCUS if active else ui.HOVER)
            cy = y + HEIGHT * 0.5
            col = ui.SELECT_TEXT if active else TEXT
            folder = item.kind == "FOLDER"
            tint = "a99b82" if item.scene else (model.LABELS.get(item.kind, ("", "908979"))[1])
            x = 13 + min(level * 11, max(0, namecol - 69))
            if folder:
                c.arrow(x - 4, cy, "bin:" + item.uid not in folded, col)
                x += 10
            glyph = "FILE_FOLDER" if folder else icons.LAYER.get(item.kind, "FILE_IMAGE")
            c.icon(x, cy, glyph, ui.SELECT_TEXT if active else DIM, 12.8)
            if item.scene:
                for k, clr in enumerate(("c46262", "6b965d", "6487ab")):
                    c.rect(x - 4 + k * 2.5, cy - 2.2, 2.4, 4.7, clr)
            c.label(x + 10, cy, item.title, col, 10.6, namecol - x - 12)
            if not compact:
                c.rect((namecol + marker) / 2 - 4.5, y + 4, 9, 9, tint)
                if item.width and item.height:
                    c.label(size + 4, cy, f"{item.width}×{item.height}", ui.SELECT_TEXT if active else QUIET, 9.1, w - size - 8)
            c.label(kind, cy, item.category, ui.SELECT_TEXT if active else DIM, 10.2, size - kind - 2)
            c.hit(0, y, w - 7, HEIGHT, *cmd)
            if folder:
                c.hit(x - 21, y, 13, HEIGHT, "fold", "bin:" + item.uid)
            if ui.drag.get("bin_target") == item.uid:
                c.stroke(1, y, w - 4, HEIGHT, BLUE, 1.0)
        y += HEIGHT
    top = c.top
    if not visible:
        c.label(12, top + 17, "没有匹配的项目", DIM, 10.5, w - 24)
    c.top, c.bottom = 0, h
    c.scrollbar(w - 6, top, h - top - 20, p.inspector_scroll, maximum)
    c.rect(0, h - 20, w, 0.7, BORDER)
    for index, (glyph, action) in enumerate(
        (
            ("IMPORT", "load"),
            ("NEWFOLDER", "source_folder"),
            ("UI_COMP", "new_comp"),
            ("SETTINGS", "settings"),
        )
    ):
        c.iconbtn(3 + index * 20, h - 19, 20, 18, glyph, action, col=DIM, size=13)
    if chosen and not (entry.scene and entry.scene == scene):
        if w > 145:
            c.btn(86, h - 19, 69, 18, "添加到合成", "source_place", col=TEXT, bg=None, size=10)
        if w > 175:
            c.iconbtn(w - 24, h - 19, 20, 18, "TRASH", "source_remove", col=DIM, size=13)
    else:
        if w > 148:
            c.btn(84, h - 19, 58, 18, "新建合成", "new_comp", col=DIM, bg=None, size=10)
        if w > 200:
            c.btn(w - 55, h - 19, 50, 18, "打开示例", "sample", col=DIM, bg=None, size=9.8)
