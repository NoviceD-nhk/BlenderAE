# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in per-window local requests. All RNA work runs on Blender's main thread."""

import re
import sys
import time
import traceback
import uuid
from pathlib import Path

import bpy
from bpy.props import BoolProperty

from . import agent, canvas, workspace
from . import agent_mcp as api

_folder = None
_window = 0
_heartbeat = 0
_pending = None
_preview = None


def active():
    return _folder is not None


def stop(*_):
    global _folder, _window, _preview
    _preview = None
    if bpy.app.timers.is_registered(poll_requests):
        bpy.app.timers.unregister(poll_requests)
    folder, _folder, _window = _folder, None, 0
    if folder:
        try:
            (folder / "ready").unlink(missing_ok=True)
            for f in folder.iterdir():
                if re.fullmatch(r"[0-9a-f]{32}\.(request|response|tmp)", f.name):
                    f.unlink(missing_ok=True)
            folder.rmdir()
        except OSError:
            pass


def start(ctx):
    global _folder, _window, _heartbeat
    if not workspace.here(ctx) or not ctx.window:
        raise ValueError("请先打开 Blender AE 合成")
    folder = api.ROOT / uuid.uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    _folder, _window, _heartbeat = folder, ctx.window.as_pointer(), time.monotonic()
    try:
        (folder / "ready").touch()
        bpy.app.timers.register(poll_requests, first_interval=0.1)
    except Exception:
        stop()
        raise


class BAE_OT_agent_edit(bpy.types.Operator):
    bl_idname = "bae.agent_edit"
    bl_label = "AI 编辑 Blender AE 工程"
    bl_options = {"INTERNAL", "UNDO"}

    def execute(self, ctx):
        if not _pending or not active():
            return {"CANCELLED"}
        try:
            _pending["result"] = agent.run(ctx, _pending["name"], _pending["arguments"], _folder.name)
        except Exception as exc:
            _pending["error"] = exc
            return {"CANCELLED"}
        return {"FINISHED"}


def thumbnail(ctx, texture):
    """Read only the composition poster inside the existing viewport draw, never the desktop."""
    if (
        not _preview
        or _preview["window"] != ctx.window.as_pointer()
        or _preview["scene"] != ctx.scene.session_uid
    ):
        return
    import base64
    import struct
    import zlib

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    w, h = texture.width, texture.height
    rgba = memoryview(texture.read()).cast("B")
    rows = b"".join(b"\0" + rgba[i * w * 4 : (i + 1) * w * 4] for i in reversed(range(h)))
    header = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
    _preview["png"] = base64.b64encode(png).decode("ascii")


def dispatch(ctx, request):
    global _pending, _preview
    if not isinstance(request, dict) or type(request.get("deadline")) not in (int, float):
        raise ValueError("无效的请求")
    if not time.time() < request["deadline"] <= time.time() + 30:
        raise ValueError("请求已过期")
    if not workspace.here(ctx):
        raise ValueError("请返回已开启 AI 接口的 Blender AE 工作区")
    name, args = request.get("name"), request.get("arguments")
    api.check(name, args)
    if name == "bae_preview":
        from . import preview

        uid = ctx.scene.session_uid
        if args["composition"] != f"{_folder.name}:{uid}":
            raise ValueError("当前合成已改变，请重新读取 bae_project")
        if ctx.screen.is_animation_playing or workspace.node_area(ctx):
            raise ValueError("请暂停播放并返回合成")
        _preview = {"window": _window, "scene": uid, "until": time.monotonic() + 5}
        preview.thumbs[uid] = None
        workspace.redraw(ctx)
        return
    if api.TOOLS[name]["annotations"]["readOnlyHint"] or args.get("validate_only"):
        return agent.run(ctx, name, args, _folder.name)
    if (
        ctx.mode != "OBJECT"
        or canvas.drag
        or canvas.typing
        or ctx.screen.is_animation_playing
        or workspace.node_area(ctx)
    ):
        raise ValueError("请暂停播放、结束当前编辑并返回合成，再进行 AI 修改")
    _pending = {"name": name, "arguments": args}
    try:
        # Timer invocations need an explicit undo step, unlike mouse events.
        status = bpy.ops.bae.agent_edit("EXEC_DEFAULT", True)
        if "error" in _pending:
            raise _pending["error"]
        if status != {"FINISHED"}:
            raise ValueError("编辑未完成，请检查当前工作区")
        canvas.status["text"] = "AI 已编辑 · 可按 Ctrl + Z 撤销"
        workspace.redraw(ctx)
        return _pending["result"]
    finally:
        _pending = None


def poll_requests():
    global _heartbeat, _preview
    folder = _folder
    if not folder:
        return
    ctx = bpy.context
    window = next((w for w in ctx.window_manager.windows if w.as_pointer() == _window), None)
    if not window:
        stop()
        return
    try:
        if time.monotonic() - _heartbeat >= 2:
            (folder / "ready").touch()
            _heartbeat = time.monotonic()
        if _preview:
            if "png" in _preview:
                reply = {"result": {"png": _preview["png"]}}
            elif time.monotonic() < _preview["until"]:
                return 0.08
            else:
                reply = {"error": "未能取得合成预览，请确认有画面图层并切回摄像机视图"}
            api.send_file(_preview["path"], reply)
            _preview = None
            return 0.05
        file = next((p for p in folder.glob("*.request") if re.fullmatch("[0-9a-f]{32}", p.stem)), None)
        if not file:
            return 0.16
        try:
            request = api.receive_file(file)
            file.unlink()
            with ctx.temp_override(window=window):
                result = dispatch(ctx, request)
            if _preview:
                _preview["path"] = file.with_suffix(".response")
                return 0.08
            reply = {"result": result}
            if len(api.encode(reply).encode()) > api.MAX_BYTES:
                raise ValueError("结果过大，请缩小检查范围")
        except Exception as exc:
            if not isinstance(exc, (ValueError, FileNotFoundError)):
                traceback.print_exc()
            file.unlink(missing_ok=True)
            reply = {"error": str(exc)[:1000] or "操作未完成"}
        if folder == _folder:
            api.send_file(file.with_suffix(".response"), reply)
    except OSError as exc:
        stop()
        canvas.status["text"] = "AI 接口已关闭，无法访问本地会话目录"
        print("Blender AE", exc)
        return
    return 0.05


class BAE_OT_agent_toggle(bpy.types.Operator):
    bl_idname = "bae.agent_toggle"
    bl_label = "Blender AE · 开启或关闭 AI 接口"
    bl_description = "允许本机同账户工具读取当前合成并通过限定操作编辑。打开其他工程或退出后自动关闭"

    def execute(self, ctx):
        if active():
            stop()
        else:
            try:
                start(ctx)
            except (ValueError, OSError) as exc:
                self.report({"WARNING"}, str(exc))
                return {"CANCELLED"}
        canvas.status["text"] = "本机 AI 接口已开启 · 可在帮助中关闭" if active() else "AI 接口已关闭"
        workspace.redraw(ctx)
        return {"FINISHED"}


def config(codex):
    python = Path(sys.prefix) / "bin" / ("python.exe" if sys.platform == "win32" else "python3")
    command = str(python) if python.is_file() else "python"
    args = ["-B", str(Path(api.__file__).resolve())]
    if codex:
        return f"[mcp_servers.blender_ae]\ncommand = {api.encode(command)}\nargs = {api.encode(args)}\n"
    return api.encode({"mcpServers": {"blender_ae": {"command": command, "args": args}}})


class BAE_OT_agent_config(bpy.types.Operator):
    bl_idname = "bae.agent_config"
    bl_label = "复制 Blender AE 的 AI 接口配置"
    codex: BoolProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        ctx.window_manager.clipboard = config(self.codex)
        self.report({"INFO"}, "已复制 Codex 配置" if self.codex else "已复制 MCP 配置")
        return {"FINISHED"}


def draw(layout):
    box = layout.box()
    box.label(text="AI 接口 · 允许本机同账户工具读取和编辑当前合成")
    row = box.row(align=True)
    row.operator("bae.agent_toggle", text="关闭 AI 接口" if active() else "开启 AI 接口", depress=active())
    row.operator("bae.agent_config", text="复制 MCP 配置").codex = False
    row.operator("bae.agent_config", text="复制 Codex 配置").codex = True
    if active():
        box.label(text="当前会话 " + _folder.name)


CLASSES = [BAE_OT_agent_edit, BAE_OT_agent_toggle, BAE_OT_agent_config]
