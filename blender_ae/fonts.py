# SPDX-License-Identifier: GPL-3.0-or-later
"""Local font names only. Load a VectorFont into the project on selection."""

import os
import struct
import sys
import time
from functools import lru_cache
from pathlib import Path

import bpy
from bpy.props import StringProperty

from . import canvas as ui
from . import text_edit, workspace

SUFFIXES = {".ttf", ".ttc", ".otf", ".otc"}
_names = {}
_items = {}
_reading = None
_ready = False
HEIGHT = 20


def folders():
    if sys.platform == "win32":
        yield Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        if os.environ.get("LOCALAPPDATA"):
            yield Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts"
    elif sys.platform == "darwin":
        yield Path("/System/Library/Fonts")
        yield Path("/Library/Fonts")
        yield Path.home() / "Library/Fonts"
    else:
        yield Path("/usr/share/fonts")
        yield Path.home() / ".local/share/fonts"


def names(path):
    """Read only the OpenType 'name' table, preferring a Chinese full name.

    Blender opens the first face of a font collection. Keep its English
    family and the file stem searchable as well.
    """
    with path.open("rb") as f:
        if f.read(4) == b"ttcf":
            f.seek(12)
            offset, = struct.unpack(">I", f.read(4))
            f.seek(offset + 4)
        count, = struct.unpack(">H", f.read(2))
        f.seek(6, 1)
        for _ in range(min(count, 256)):
            tag, _, pos, size = struct.unpack(">4sIII", f.read(16))
            if tag == b"name" and 6 <= size <= 1024 * 1024:
                break
        else:
            return ()
        f.seek(pos)
        _, count, base = struct.unpack(">HHH", f.read(6))
        records = f.read(min(count, 4096) * 12)
        result = {}
        for platform, enc, lang, ident, length, off in struct.iter_unpack(">6H", records):
            if platform not in (0, 3) or ident not in (1, 4) or not 0 < length <= 512:
                continue
            if base + off + length > size:
                continue
            language = 0 if lang == 0x804 else 1 if lang & 1023 == 4 else 2 if lang == 0x409 else 3
            key = (ident != 4, language)
            if key not in result:
                f.seek(pos + base + off)
                name = f.read(length).decode("utf-16-be", errors="ignore").strip()
                if name and name.isprintable():
                    result[key] = name
        return tuple(dict.fromkeys(result[k] for k in sorted(result)))


def paths():
    for directory in folders():
        for folder, _, files in os.walk(directory):
            for filename in files:
                if filename.startswith(".") or Path(filename).suffix.lower() not in SUFFIXES:
                    continue
                yield Path(folder, filename)


def catalog():
    _items.clear()
    seen = set()
    for key, aliases in sorted(_names.items(), key=lambda pair: pair[1][0].casefold()):
        # The same face can be installed for all users and for this user.
        # Keep distinct weights, alternate filenames and collections.
        face = (Path(key).name.casefold(), aliases)
        if face in seen:
            continue
        seen.add(face)
        _items[key] = aliases
    for f in bpy.data.fonts:
        path = bpy.path.abspath(f.filepath, library=f.library)
        if f.packed_file or path not in _names:
            _items["id:" + f.name] = (f.name,)
    matches.cache_clear()


def read_batch():
    global _reading, _ready
    deadline = time.perf_counter() + 0.007
    for path in _reading:
        try:
            aliases = names(path)
        except (OSError, ValueError, struct.error, OverflowError):
            aliases = ()
        _names[str(path)] = tuple(dict.fromkeys((*aliases, path.stem)))
        if time.perf_counter() >= deadline:
            return 0.02
    _reading = None
    _ready = True
    catalog()
    workspace.redraw()


def warm(refresh=False):
    global _reading, _ready
    if refresh or (not _ready and _reading is None):
        _ready = False
        _reading = paths()
        if refresh:
            _names.clear()
    if _reading is not None and not bpy.app.timers.is_registered(read_batch):
        bpy.app.timers.register(read_batch)


def reset():
    global _reading, _ready
    if bpy.app.timers.is_registered(read_batch):
        bpy.app.timers.unregister(read_batch)
    _reading = None
    _ready = False
    _names.clear()
    _items.clear()
    matches.cache_clear()


@lru_cache(maxsize=24)
def matches(query):
    words = query.casefold().split()
    if not words:
        return tuple(_items)
    result = []
    for key, aliases in _items.items():
        search = " ".join(aliases).casefold()
        if all(word in search for word in words):
            result.append(key)
    return tuple(result)


def choose(ctx, uid, key):
    row = ctx.scene.bae.layers.get(uid)
    if not text_edit.editable(row):
        raise ValueError("请先选择未锁定的文字层")
    if key.startswith("id:"):
        font = bpy.data.fonts.get(key[3:])
    else:
        path = Path(key)
        if path.suffix.lower() not in SUFFIXES or not path.is_file():
            raise ValueError("请选择可用的 TTF、OTF、TTC 或 OTC 字体文件")
        try:
            font = bpy.data.fonts.load(str(path), check_existing=True)
        except RuntimeError as exc:
            raise ValueError("Blender 无法读取此字体，请选择其他文件") from exc
    if not font:
        raise ValueError("字体已移除，请重新选择")
    row.obj.data.font = font
    text_edit.sync(row, ensure=False)
    ctx.scene.bae.font_picker = ""
    from .dialogs import finish

    finish(ctx, sync=False)


def label(data):
    font = data.font
    if not font:
        return "选择字体"
    path = bpy.path.abspath(font.filepath, library=font.library)
    return _names[path][0] if path in _names else font.name


def show(ctx, row, refresh=False):
    if not text_edit.editable(row):
        return
    p = ctx.scene.bae
    warm(refresh)
    catalog()
    p.font_picker = row.name
    p.font_scroll = p.font_index = 0
    p.font_filter = ""
    workspace.redraw(ctx)
    bpy.ops.bae.search_inline("INVOKE_DEFAULT", scope="font_search")


def draw(c, p, row):
    c.fonts = True
    w, h = c.width, c.height
    c.label(9, 12, "字体", ui.TEXT, 11)
    c.label(44, 12, label(row.obj.data), ui.DIM, 10.4, w - 117)
    c.iconbtn(w - 70, 2, 20, 20, "FILE_FOLDER", "load_font", row.name, size=14)
    c.iconbtn(w - 48, 2, 20, 20, "FILE_REFRESH", "font_refresh", row.name, size=14)
    c.iconbtn(w - 26, 2, 21, 20, "X", "font_close", size=12)
    c.search(7, 28, w - 14, p.font_filter, "font_search")
    items = matches(p.font_filter)
    c.top, c.bottom = 51, h - 22
    maximum = max(0, len(items) * HEIGHT - (c.bottom - c.top))
    scroll = min(p.font_scroll, maximum)
    first = int(scroll // HEIGHT)
    for i in range(first, min(len(items), first + int(h // HEIGHT) + 1)):
        key = items[i]
        cmd = ("font_choice", row.name, key)
        y = c.top + HEIGHT * i - scroll
        if c.hover == cmd or i == p.font_index:
            c.rect(5, y, w - 16, HEIGHT, ui.HOVER if c.hover == cmd else "21446a")
        c.label(10, y + 10, _items[key][0], ui.TEXT, 11.2, w - 24)
        c.hit(5, y, w - 16, HEIGHT, *cmd)
    c.top, c.bottom = 0, h
    c.scrollbar(w - 7, 51, h - 73, scroll, maximum)
    msg = "正在读取本机字体…" if _reading is not None else f"{len(items)} 款字体    ↑↓ 选择    回车应用"
    c.label(9, h - 11, msg, ui.DIM, 10, w - 16)


class BAE_OT_load_font(bpy.types.Operator):
    bl_idname = "bae.load_font"
    bl_label = "从文件选择字体"
    bl_options = {"UNDO"}

    uid: StringProperty(options={"SKIP_SAVE"})
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(default="*.ttf;*.otf;*.ttc;*.otc", options={"HIDDEN"})

    def invoke(self, ctx, event):
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        try:
            choose(ctx, self.uid, bpy.path.abspath(self.filepath))
        except (OSError, ValueError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}
