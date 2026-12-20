# SPDX-License-Identifier: GPL-3.0-or-later
"""Sequential, local video pixels for analysis, using Blender's bundled FFmpeg.

The normal preview and render still use ImageUser. Keep decoder state out of
the scene and never construct a filter string or command from a user's path.
"""

import ctypes as C
import math
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock

import bpy
import numpy as np

from .timing import rate

P = C.c_void_p
S = C.c_char_p
I = C.c_int
PP = C.POINTER(P)
LOCK = RLock()
STREAMS = {}
# Analysis often visits overlapping pairs or short windows. A bounded cache
# avoids reopening a long film from frame zero on each adjacent sample.
RECENT = {}
LIMIT = 48 * 1024 * 1024


class Frame(C.Structure):
    """AVFrame prefix in libavutil 60. No private or trailing fields."""

    _fields_ = [
        ("data", P * 8),
        ("linesize", I * 8),
        ("extended", PP),
        ("width", I),
        ("height", I),
        ("samples", I),
        ("format", I),
    ]


def local_library(name, major):
    root = Path(bpy.app.binary_path).parent
    if os.name == "nt":
        files = [root / "blender.shared" / f"{name}-{major}.dll"]
    else:
        files = [
            root / "lib" / f"lib{name}.so.{major}",
            root.parent / "Resources" / "lib" / f"lib{name}.{major}.dylib",
        ]
    for path in files:
        if path.is_file():
            return C.CDLL(str(path))
    raise ValueError("此版本未随 Blender 提供独立的视频解码库")


@lru_cache(maxsize=1)
def api():
    if not bpy.app.ffmpeg.supported or bpy.app.ffmpeg.avutil_version[0] != 60:
        raise ValueError("视频像素分析需要 Blender 5.3 随附的 FFmpeg 8")
    f = local_library("avfilter", 11)
    u = local_library("avutil", 60)

    def sig(lib, fn, ret, *args):
        func = getattr(lib, fn)
        func.argtypes = args
        func.restype = ret

    sig(f, "avfilter_graph_alloc", P)
    sig(f, "avfilter_graph_free", None, PP)
    sig(f, "avfilter_get_by_name", P, S)
    sig(f, "avfilter_graph_alloc_filter", P, P, P, S)
    sig(f, "avfilter_init_str", I, P, S)
    sig(f, "avfilter_link", I, P, I, P, I)
    sig(f, "avfilter_graph_config", I, P, P)
    for fn in ("format", "w", "h"):
        sig(f, "av_buffersink_get_" + fn, I, P)
    sig(f, "av_buffersink_get_frame", I, P, P)
    sig(u, "av_frame_alloc", P)
    sig(u, "av_frame_free", None, PP)
    sig(u, "av_frame_unref", None, P)
    sig(u, "av_opt_set", I, P, S, S, I)
    sig(u, "av_get_pix_fmt", I, S)
    sig(u, "av_image_copy_to_buffer", I, P, I, PP, C.POINTER(I), I, I, I, I)
    sig(u, "av_strerror", I, I, S, C.c_size_t)
    return f, u


def require(code, where):
    if code < 0:
        buf = C.create_string_buffer(200)
        api()[1].av_strerror(code, buf, 200)
        raise ValueError(f"视频{where}失败（{buf.value.decode('utf8', 'replace')}）")


class Decoder:
    def __init__(self, path, gray=False, size=None):
        name = Path(path).resolve(strict=True)
        if not name.is_file() or str(name).startswith("//") or str(name).startswith("\\\\"):
            raise ValueError("视频分析仅支持本地素材")
        self.path = name
        self.gray = gray
        self.size = size
        self.index = -1
        self.pixels = None
        self.lib, self.util = api()
        self.graph = P(self.lib.avfilter_graph_alloc())
        self.frame = P(self.util.av_frame_alloc())
        try:
            if not self.graph or not self.frame:
                raise ValueError("无法分配视频缓冲区")
            self.util.av_opt_set(self.graph, b"threads", b"2", 0)
            src = self.filter(
                b"movie", filename=str(name), dec_threads="2", format_opts="protocol_whitelist=file"
            )
            if size:
                w, h = size
                scale = self.filter(b"scale", w=str(int(w)), h=str(int(h)), flags="area")
                self.link(src, scale)
                src = scale
            fmt = "gray" if gray else "rgba"
            convert = self.filter(b"format", pix_fmts=fmt)
            self.sink = self.filter(b"buffersink")
            self.link(src, convert)
            self.link(convert, self.sink)
            require(self.lib.avfilter_graph_config(self.graph, None), "初始化")
            self.format = self.util.av_get_pix_fmt(fmt.encode())
            if self.lib.av_buffersink_get_format(self.sink) != self.format:
                raise ValueError("解码器不支持此像素格式")
            self.w = self.lib.av_buffersink_get_w(self.sink)
            self.h = self.lib.av_buffersink_get_h(self.sink)
            if self.w <= 0 or self.h <= 0 or self.w * self.h > 268435456:
                raise ValueError("视频帧大小无效")
        except Exception:
            self.close()
            raise

    def filter(self, name, **options):
        item = self.lib.avfilter_get_by_name(name)
        node = self.lib.avfilter_graph_alloc_filter(self.graph, item, name) if item else None
        if not node:
            raise ValueError("Blender 未提供视频解码组件")
        for key, val in options.items():
            require(self.util.av_opt_set(node, key.encode(), val.encode("utf8"), 1), "选项 " + key)
        require(self.lib.avfilter_init_str(node, None), "打开")
        return node

    def link(self, a, b):
        require(self.lib.avfilter_link(a, 0, b, 0), "格式转换")

    def read(self, index):
        if index < 0 or not self.graph:
            raise ValueError("源帧编号无效")
        if self.index > index:
            self.close()
            self.__init__(self.path, self.gray, self.size)
        while self.index < index:
            self.util.av_frame_unref(self.frame)
            require(self.lib.av_buffersink_get_frame(self.sink, self.frame), "解码")
            self.index += 1
            self.pixels = None
        if self.pixels is None:
            frame = C.cast(self.frame, C.POINTER(Frame)).contents
            stride = frame.linesize[0]
            width = self.w * (1 if self.gray else 4)
            if not frame.data[0] or abs(stride) < width:
                raise ValueError("视频行长度无效")
            # The first display row is at the top. Blender's image pixels
            # start at the lower left, regardless of the decoder's stride.
            if (frame.width, frame.height, frame.format) != (self.w, self.h, self.format):
                raise ValueError("不支持中途改变分辨率或像素格式的视频")
            shape = (self.h, self.w) if self.gray else (self.h, self.w, 4)
            data = np.empty(shape, np.uint8)
            require(
                self.util.av_image_copy_to_buffer(
                    data.ctypes.data,
                    data.nbytes,
                    frame.data,
                    frame.linesize,
                    frame.format,
                    frame.width,
                    frame.height,
                    1,
                ),
                "复制",
            )
            self.pixels = data[::-1]
            self.pixels.setflags(write=False)
        return self.pixels

    def close(self):
        if self.frame:
            self.util.av_frame_free(C.byref(self.frame))
        if self.graph:
            self.lib.avfilter_graph_free(C.byref(self.graph))
        self.pixels = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def clear():
    with LOCK:
        for decoder in STREAMS.values():
            decoder.close()
        STREAMS.clear()
        RECENT.clear()


def pixels(image, index, size=None):
    path = bpy.path.abspath(image.filepath, library=image.library)
    with LOCK:
        key = (path, os.stat(path).st_mtime_ns, size)
        sample = (key, index)
        if sample in RECENT:
            result = RECENT[sample] = RECENT.pop(sample)
            return result
        if key not in STREAMS:
            if len(STREAMS) >= 2:
                STREAMS.pop(next(iter(STREAMS))).close()
            STREAMS[key] = Decoder(path, size=size)
        try:
            data = STREAMS[key].read(index)
            if data.nbytes <= LIMIT:
                RECENT[sample] = data
                while len(RECENT) > 24 or sum(a.nbytes for a in RECENT.values()) > LIMIT:
                    RECENT.pop(next(iter(RECENT)))
            return data
        except Exception:
            STREAMS.pop(key).close()
            raise


def clock_at(scene, row, t):
    from . import animation

    if row.remap:
        seconds = animation.Channel(row.obj, "bae_seconds", "", custom=True)
        curves = seconds.fcurves()
        sec = curves[0].evaluate(t) if curves else seconds.values()[0]
    else:
        sec = (t - row.origin) * 100 / row.stretch / rate(scene)
    return sec * row.media_fps


def frame_at(scene, row, t):
    total = max(1, round(row.media_length * row.media_fps / rate(scene)))
    return max(0, min(total - 1, math.floor(clock_at(scene, row, t) + 0.00001)))
