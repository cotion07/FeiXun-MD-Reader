from __future__ import annotations

import argparse
import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from config_store import APP_ID, APP_NAME, DEFAULT_SHORTCUTS, ConfigStore, get_resource_path, normalize_path
from converter import SUPPORTED_EXTENSIONS, convert_bytes_to_md, convert_file_to_md
import file_assoc
from markdown_engine import build_standalone_html, html_to_markdown, render_markdown
import workspace_service


IMAGE_ASSET_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico"}


def _get_instance_file() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, APP_ID, "instance.json")


def _write_instance_file(port: int) -> None:
    inst_path = _get_instance_file()
    try:
        os.makedirs(os.path.dirname(inst_path), exist_ok=True)
        with open(inst_path, "w", encoding="utf-8") as f:
            json.dump({"port": port, "pid": os.getpid()}, f)
    except OSError:
        pass


def _remove_instance_file() -> None:
    inst_path = _get_instance_file()
    try:
        if os.path.isfile(inst_path):
            with open(inst_path, "r", encoding="utf-8") as f:
                info = json.load(f)
            if info.get("pid") == os.getpid():
                os.remove(inst_path)
    except (OSError, json.JSONDecodeError):
        pass


def _try_forward_to_existing_instance(file_path: str) -> bool:
    inst_path = _get_instance_file()
    if not os.path.isfile(inst_path):
        return False
    try:
        with open(inst_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        port = int(info.get("port", 0))
        if port <= 0:
            return False
        payload = json.dumps({"path": file_path}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/open_from_cli",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            if resp.status == 200:
                body = json.loads(resp.read().decode("utf-8"))
                return bool(body.get("ok"))
    except Exception:
        return False
    return False


class AppContext:
    """Shared application state passed into HTTP request handlers and pywebview JsApi."""

    def __init__(self, store: ConfigStore, is_desktop: bool, initial_file: str | None = None):
        self.store = store
        self.is_desktop = is_desktop
        self.extra_allowed_files: set[str] = set()
        self._lock = threading.RLock()
        self.window: Any = None
        self.initial_file: str | None = None
        if initial_file and os.path.isfile(initial_file):
            self.initial_file = self.allow_external_file(initial_file)

    def allow_external_file(self, path: str) -> str:
        norm = normalize_path(os.path.realpath(path))
        with self._lock:
            self.extra_allowed_files.add(norm)
        return norm

    def get_extra_allowed(self) -> set[str]:
        with self._lock:
            return set(self.extra_allowed_files)

    def focus_and_open_file(self, file_path: str) -> str:
        norm = self.allow_external_file(file_path)
        if not os.path.isfile(norm):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        self.initial_file = norm
        parent_dir = os.path.dirname(norm)
        if os.path.isdir(parent_dir):
            self.store.set_workspace_dir(parent_dir)
        if self.window:
            try:
                self.window.restore()
            except Exception:
                pass
            try:
                self.window.evaluate_js(
                    f"window.__openCliFile && window.__openCliFile({json.dumps(norm)});"
                )
            except Exception:
                pass
            if sys.platform == "win32":
                try:
                    import ctypes

                    hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
                    if hwnd:
                        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        ctypes.windll.user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
        return norm

    def build_state_payload(self) -> dict[str, Any]:
        snap = self.store.get_snapshot()
        ws = self.store.get_workspace_dir()
        favs = set(snap["favorites"])
        allowed_exts = file_assoc.get_active_allowed_exts()
        scan = workspace_service.scan_workspace(ws, favs, allowed_exts=allowed_exts, recursive=False)
        return {
            "app_name": APP_NAME,
            "is_desktop": self.is_desktop,
            "workspace_dir": ws,
            "workspace_name": os.path.basename(ws) or ws,
            "initial_file": self.initial_file,
            "recent_workspaces": snap["recent_workspaces"],
            "recent_docs": snap["recent_docs"],
            "favorites": snap["favorites"],
            "ui": snap["ui"],
            "shortcuts": snap.get("shortcuts", dict(DEFAULT_SHORTCUTS)),
            "default_shortcuts": dict(DEFAULT_SHORTCUTS),
            "tree": scan["tree"],
            "docs": scan["docs"],
            "supported_convert_exts": sorted(SUPPORTED_EXTENSIONS),
        }


class JsApi:
    """Native desktop bridge exposed to frontend as window.pywebview.api."""

    def __init__(self, ctx: AppContext):
        self._ctx = ctx

    def pick_folder(self) -> str | None:
        if not self._ctx.window:
            return None
        import webview

        result = self._ctx.window.create_file_dialog(
            webview.FOLDER_DIALOG,
            directory=self._ctx.store.get_workspace_dir(),
        )
        if result and len(result) > 0:
            return str(result[0])
        return None

    def pick_files_to_convert(self) -> list[str]:
        if not self._ctx.window:
            return []
        import webview

        exts = ";".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS))
        file_types = (
            f"支持转换的文档 ({exts})",
            "所有文件 (*.*)",
        )
        result = self._ctx.window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=file_types,
        )
        if not result:
            return []
        return [str(p) for p in result]

    def pick_md_file(self) -> str | None:
        if not self._ctx.window:
            return None
        import webview

        file_types = ("Markdown 文档 (*.md;*.markdown;*.mdown;*.mkd)", "所有文件 (*.*)")
        result = self._ctx.window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=file_types,
        )
        if result and len(result) > 0:
            path = str(result[0])
            self._ctx.allow_external_file(path)
            return path
        return None

    def save_file_dialog(self, default_name: str = "未命名文档.md", default_dir: str | None = None) -> str | None:
        if not self._ctx.window:
            return None
        import webview

        file_types = ("Markdown 文档 (*.md)", "所有文件 (*.*)")
        start_dir = default_dir if (default_dir and os.path.isdir(default_dir)) else self._ctx.store.get_workspace_dir()
        result = self._ctx.window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory=start_dir,
            save_filename=default_name,
            file_types=file_types,
        )
        if result:
            picked = str(result[0] if isinstance(result, (list, tuple)) else result)
            if not os.path.splitext(picked)[1]:
                picked += ".md"
            self._ctx.allow_external_file(picked)
            return picked
        return None

    def reveal_in_explorer(self, path: str) -> bool:
        norm = normalize_path(path)
        if os.path.exists(norm):
            subprocess.Popen(["explorer", "/select,", norm])
            return True
        ws = self._ctx.store.get_workspace_dir()
        if os.path.isdir(ws):
            subprocess.Popen(["explorer", ws])
            return True
        return False

    def open_external_url(self, url: str) -> bool:
        if url.startswith(("http://", "https://")):
            webbrowser.open(url)
            return True
        return False


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    static_root = get_resource_path("static")

    class ApiHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, data: Any) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, status: int, content_type: str, data: bytes, cache: str = "no-cache") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return {}
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {}

        def _serve_static(self, rel_path: str) -> None:
            clean_rel = rel_path.lstrip("/") or "index.html"
            target = os.path.normpath(os.path.join(static_root, clean_rel))
            if not target.startswith(os.path.normpath(static_root)):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "禁止访问"})
                return
            if not os.path.isfile(target):
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "未找到资源"})
                return
            mime, _ = mimetypes.guess_type(target)
            if target.endswith(".js"):
                mime = "application/javascript; charset=utf-8"
            elif target.endswith(".css"):
                mime = "text/css; charset=utf-8"
            elif target.endswith(".html"):
                mime = "text/html; charset=utf-8"
            elif not mime:
                mime = "application/octet-stream"
            with open(target, "rb") as f:
                data = f.read()
            self._send_bytes(HTTPStatus.OK, mime, data, cache="no-cache")

        def _doc_response(self, path: str, record_recent: bool = True) -> dict[str, Any]:
            ws = ctx.store.get_workspace_dir()
            extra = ctx.get_extra_allowed()
            real_path = workspace_service.validate_path_in_workspace(path, ws, extra)
            content, mtime_str = workspace_service.read_doc(real_path)
            rendered = render_markdown(content, doc_path=real_path)
            if record_recent:
                ctx.store.record_recent_doc(real_path)
            favs = ctx.store.get_favorites_set()

            try:
                rel_path = os.path.relpath(real_path, ws).replace("\\", "/")
                if rel_path.startswith(".."):
                    rel_path = os.path.basename(real_path)
            except ValueError:
                rel_path = os.path.basename(real_path)

            folder = os.path.dirname(rel_path).replace("\\", "/") or os.path.basename(ws)
            return {
                "ok": True,
                "path": real_path,
                "name": os.path.basename(real_path),
                "stem": os.path.splitext(os.path.basename(real_path))[0],
                "rel_path": rel_path,
                "folder": folder,
                "mtime_str": mtime_str,
                "content": content,
                "html": rendered["html"],
                "headings": rendered["headings"],
                "blocks": rendered["blocks"],
                "stats": rendered["stats"],
                "is_favorite": normalize_path(real_path) in favs,
            }

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            try:
                if route == "/" or route == "/index.html":
                    self._serve_static("index.html")
                    return
                if route.startswith("/static/"):
                    self._serve_static(route[len("/static/") :])
                    return
                if route == "/api/state":
                    payload = ctx.build_state_payload()
                    payload["ok"] = True
                    self._send_json(HTTPStatus.OK, payload)
                    return
                if route == "/api/doc":
                    path = qs.get("path", [""])[0]
                    self._send_json(HTTPStatus.OK, self._doc_response(path, record_recent=True))
                    return
                if route == "/api/search":
                    q = qs.get("q", [""])[0]
                    ws = ctx.store.get_workspace_dir()
                    allowed_exts = file_assoc.get_active_allowed_exts()
                    results = workspace_service.search_workspace(ws, q, allowed_exts=allowed_exts)
                    self._send_json(HTTPStatus.OK, {"ok": True, "results": results})
                    return
                if route == "/api/associations":
                    status = file_assoc.get_associations_status()
                    status["ok"] = True
                    self._send_json(HTTPStatus.OK, status)
                    return
                if route == "/api/asset":
                    raw_path = qs.get("path", [""])[0]
                    if not raw_path:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "缺少文件路径"})
                        return
                    norm = normalize_path(os.path.realpath(raw_path))
                    ext = os.path.splitext(norm)[1].lower()
                    if ext not in IMAGE_ASSET_EXTS or not os.path.isfile(norm):
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "图片资源不存在"})
                        return
                    mime, _ = mimetypes.guess_type(norm)
                    with open(norm, "rb") as f:
                        data = f.read()
                    self._send_bytes(HTTPStatus.OK, mime or "application/octet-stream", data, cache="max-age=60")
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "未知接口"})
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path
            body = self._read_json_body()

            try:
                if route == "/api/workspace":
                    new_dir = body.get("workspace_dir", "")
                    ws = ctx.store.set_workspace_dir(new_dir)
                    payload = ctx.build_state_payload()
                    payload["ok"] = True
                    payload["workspace_dir"] = ws
                    self._send_json(HTTPStatus.OK, payload)
                    return

                if route == "/api/doc/save":
                    path = body.get("path", "")
                    ws = ctx.store.get_workspace_dir()
                    real_path = workspace_service.validate_path_in_workspace(path, ws, ctx.get_extra_allowed())
                    if "html" in body and body.get("content") is None:
                        content = html_to_markdown(body.get("html") or "", doc_path=real_path)
                    else:
                        content = body.get("content", "")
                    workspace_service.save_doc(real_path, content)
                    resp = self._doc_response(real_path, record_recent=False)
                    self._send_json(HTTPStatus.OK, resp)
                    return

                if route == "/api/doc/save_as":
                    ws = ctx.store.get_workspace_dir()
                    target_path = (body.get("target_path") or "").strip()
                    filename = (body.get("filename") or "").strip()
                    folder_rel = body.get("folder_rel", "")
                    source_doc_path = body.get("source_doc_path") or target_path

                    if "html" in body and body.get("content") is None:
                        content = html_to_markdown(body.get("html") or "", doc_path=source_doc_path)
                    else:
                        content = body.get("content", "")

                    if target_path:
                        real_target = workspace_service.validate_path_in_workspace(
                            target_path, ws, ctx.get_extra_allowed()
                        )
                        workspace_service.save_doc(real_target, content)
                        ctx.allow_external_file(real_target)
                    else:
                        if not filename:
                            raise ValueError("文件名不能为空")
                        clean_name = re.sub(r'[<>:"/\\|?*]+', "_", filename)
                        if os.path.splitext(clean_name)[1].lower() not in workspace_service.ALLOWED_MD_EXTS:
                            clean_name += ".md"
                        target_dir = ws if not folder_rel else os.path.join(ws, folder_rel.strip("/\\"))
                        target_dir = workspace_service.validate_path_in_workspace(target_dir, ws)
                        real_target = normalize_path(os.path.join(target_dir, clean_name))
                        workspace_service.save_doc(real_target, content)

                    state = ctx.build_state_payload()
                    doc_data = self._doc_response(real_target, record_recent=True)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "saved_path": real_target, "doc": doc_data, "state": state},
                    )
                    return

                if route == "/api/html_to_md":
                    html_str = body.get("html", "")
                    doc_path = body.get("doc_path")
                    md_text = html_to_markdown(html_str, doc_path=doc_path)
                    self._send_json(HTTPStatus.OK, {"ok": True, "markdown": md_text})
                    return

                if route == "/api/shortcuts":
                    if body.get("reset"):
                        shortcuts = ctx.store.reset_shortcuts()
                    else:
                        patch = body.get("shortcuts", {})
                        shortcuts = ctx.store.update_shortcuts(patch if isinstance(patch, dict) else {})
                    self._send_json(HTTPStatus.OK, {"ok": True, "shortcuts": shortcuts})
                    return

                if route == "/api/associations":
                    exts = body.get("extensions", [])
                    if not isinstance(exts, list):
                        raise ValueError("extensions 必须是列表")
                    status = file_assoc.apply_associations([str(x) for x in exts])
                    status["ok"] = True
                    status["state"] = ctx.build_state_payload()
                    self._send_json(HTTPStatus.OK, status)
                    return

                if route == "/api/open_default_apps":
                    ok = file_assoc.open_windows_default_apps()
                    self._send_json(HTTPStatus.OK, {"ok": ok})
                    return

                if route == "/api/open_from_cli":
                    target_file = body.get("path", "")
                    if not target_file:
                        raise ValueError("文件路径不能为空")
                    opened = ctx.focus_and_open_file(target_file)
                    self._send_json(HTTPStatus.OK, {"ok": True, "path": opened})
                    return

                if route == "/api/doc/toggle_task":
                    path = body.get("path", "")
                    task_index = int(body.get("task_index", -1))
                    checked = bool(body.get("checked", False))
                    ws = ctx.store.get_workspace_dir()
                    real_path = workspace_service.validate_path_in_workspace(path, ws, ctx.get_extra_allowed())
                    content, _ = workspace_service.read_doc(real_path)
                    lines = content.splitlines(keepends=True)
                    task_re = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\]\s+.*)$")
                    seen_idx = 0
                    updated = False
                    for i, line in enumerate(lines):
                        m = task_re.match(line.rstrip("\r\n"))
                        if m:
                            if seen_idx == task_index:
                                ending = "\n" if line.endswith("\n") else ""
                                mark = "x" if checked else " "
                                lines[i] = f"{m.group(1)}{mark}{m.group(3)}{ending}"
                                updated = True
                                break
                            seen_idx += 1
                    if not updated:
                        raise ValueError("未找到对应的待办任务项")
                    workspace_service.save_doc(real_path, "".join(lines))
                    resp = self._doc_response(real_path, record_recent=False)
                    self._send_json(HTTPStatus.OK, resp)
                    return

                if route == "/api/doc/upload_image":
                    doc_path = body.get("doc_path", "")
                    filename = os.path.basename(body.get("filename", "image.png")) or "image.png"
                    b64 = body.get("content_base64", "")
                    if "," in b64 and b64.startswith("data:"):
                        b64 = b64.split(",", 1)[1]
                    ws = ctx.store.get_workspace_dir()
                    real_doc = workspace_service.validate_path_in_workspace(doc_path, ws, ctx.get_extra_allowed())
                    ext = os.path.splitext(filename)[1].lower()
                    if ext not in IMAGE_ASSET_EXTS:
                        raise ValueError(f"不支持的图片格式: {ext}")
                    raw_img = base64.b64decode(b64)
                    doc_dir = os.path.dirname(real_doc)
                    doc_stem = Path(real_doc).stem
                    assets_rel = f"{doc_stem}_assets"
                    assets_dir = os.path.join(doc_dir, assets_rel)
                    os.makedirs(assets_dir, exist_ok=True)
                    safe_stem = re.sub(r'[<>:"/\\|?*]+', "_", Path(filename).stem).strip() or "img"
                    out_name = f"{safe_stem}{ext}"
                    out_path = os.path.join(assets_dir, out_name)
                    counter = 1
                    while os.path.exists(out_path):
                        out_name = f"{safe_stem}_{counter}{ext}"
                        out_path = os.path.join(assets_dir, out_name)
                        counter += 1
                    with open(out_path, "wb") as f:
                        f.write(raw_img)
                    rel_ref = f"{assets_rel}/{out_name}"
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "rel_path": rel_ref,
                            "markdown": f"![{safe_stem}]({rel_ref})",
                        },
                    )
                    return

                if route == "/api/doc/create":
                    ws = ctx.store.get_workspace_dir()
                    folder_rel = body.get("folder_rel", "")
                    filename = body.get("filename", "")
                    initial_content = body.get("content")
                    created_path = workspace_service.create_doc(ws, folder_rel, filename, initial_content)
                    state = ctx.build_state_payload()
                    doc_data = self._doc_response(created_path, record_recent=True)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "created_path": created_path, "doc": doc_data, "state": state},
                    )
                    return

                if route == "/api/doc/rename":
                    ws = ctx.store.get_workspace_dir()
                    old_path = body.get("path", "")
                    new_name = body.get("new_name", "")
                    new_path = workspace_service.rename_doc(old_path, new_name, ws)
                    ctx.store.update_path_references(old_path, new_path)
                    state = ctx.build_state_payload()
                    doc_data = self._doc_response(new_path, record_recent=False)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "new_path": new_path, "doc": doc_data, "state": state},
                    )
                    return

                if route == "/api/doc/delete":
                    ws = ctx.store.get_workspace_dir()
                    target_path = body.get("path", "")
                    workspace_service.delete_doc(target_path, ws)
                    ctx.store.update_path_references(target_path, None)
                    state = ctx.build_state_payload()
                    self._send_json(HTTPStatus.OK, {"ok": True, "state": state})
                    return

                if route == "/api/render":
                    content = body.get("content", "")
                    doc_path = body.get("doc_path")
                    rendered = render_markdown(content, doc_path=doc_path)
                    rendered["ok"] = True
                    self._send_json(HTTPStatus.OK, rendered)
                    return

                if route == "/api/favorite":
                    path = body.get("path", "")
                    ws = ctx.store.get_workspace_dir()
                    real_path = workspace_service.validate_path_in_workspace(path, ws, ctx.get_extra_allowed())
                    is_fav = ctx.store.toggle_favorite(real_path)
                    state = ctx.build_state_payload()
                    self._send_json(HTTPStatus.OK, {"ok": True, "is_favorite": is_fav, "state": state})
                    return

                if route == "/api/ui":
                    patch = body.get("ui", body)
                    ui = ctx.store.update_ui(patch if isinstance(patch, dict) else {})
                    self._send_json(HTTPStatus.OK, {"ok": True, "ui": ui})
                    return

                if route == "/api/convert/paths":
                    paths = body.get("paths", [])
                    ws = ctx.store.get_workspace_dir()
                    output_dir = body.get("output_dir") or ws
                    if not os.path.isdir(output_dir):
                        os.makedirs(output_dir, exist_ok=True)
                    opts = {
                        "smart_headings": body.get("smart_headings", True),
                        "overwrite": body.get("overwrite", False),
                    }
                    results = [convert_file_to_md(p, output_dir, opts) for p in paths]
                    for r in results:
                        if r.get("ok") and r.get("output_path"):
                            ctx.allow_external_file(r["output_path"])
                    state = ctx.build_state_payload()
                    self._send_json(HTTPStatus.OK, {"ok": True, "results": results, "state": state})
                    return

                if route == "/api/convert/upload":
                    files = body.get("files", [])
                    ws = ctx.store.get_workspace_dir()
                    output_dir = body.get("output_dir") or ws
                    if not os.path.isdir(output_dir):
                        os.makedirs(output_dir, exist_ok=True)
                    opts = {
                        "smart_headings": body.get("smart_headings", True),
                        "overwrite": body.get("overwrite", False),
                    }
                    results = []
                    for item in files:
                        fname = item.get("name", "upload.txt")
                        b64 = item.get("content_base64", "")
                        if "," in b64 and b64.startswith("data:"):
                            b64 = b64.split(",", 1)[1]
                        raw_bytes = base64.b64decode(b64)
                        res = convert_bytes_to_md(fname, raw_bytes, output_dir, opts)
                        if res.get("ok") and res.get("output_path"):
                            ctx.allow_external_file(res["output_path"])
                        results.append(res)
                    state = ctx.build_state_payload()
                    self._send_json(HTTPStatus.OK, {"ok": True, "results": results, "state": state})
                    return

                if route == "/api/export/html":
                    title = body.get("title", "document")
                    content = body.get("content", "")
                    doc_path = body.get("doc_path")
                    rendered = render_markdown(content, doc_path=doc_path)
                    standalone = build_standalone_html(title, rendered["html"])
                    self._send_json(HTTPStatus.OK, {"ok": True, "html": standalone})
                    return

                if route == "/api/open_external":
                    url = body.get("url")
                    path = body.get("path")
                    if url and url.startswith(("http://", "https://")):
                        webbrowser.open(url)
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if path and os.path.exists(path):
                        subprocess.Popen(["explorer", "/select,", normalize_path(path)])
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "无效目标"})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "未知接口"})
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
            except FileExistsError as exc:
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    return ApiHandler


def start_server(ctx: AppContext, port: int = 0) -> tuple[ReusableThreadingHTTPServer, int, threading.Thread]:
    handler_cls = make_handler(ctx)
    server = ReusableThreadingHTTPServer(("127.0.0.1", port), handler_cls)
    actual_port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, actual_port, t


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("file", nargs="?", default=None, help="File or directory to open directly")
    parser.add_argument("--web", action="store_true", help="Run HTTP server only without opening desktop window")
    parser.add_argument("--port", type=int, default=0, help="HTTP port (default: auto)")
    parser.add_argument("--dir", type=str, default=None, help="Initial workspace directory")
    args = parser.parse_args(argv)

    initial_workspace = args.dir
    initial_file: str | None = None
    if args.file:
        target = normalize_path(os.path.realpath(args.file))
        if os.path.isdir(target):
            if not initial_workspace:
                initial_workspace = target
        elif os.path.isfile(target):
            if not args.web and _try_forward_to_existing_instance(target):
                return 0
            initial_file = target
            if not initial_workspace:
                initial_workspace = os.path.dirname(target)

    store = ConfigStore(initial_workspace=initial_workspace)
    is_desktop = not args.web
    ctx = AppContext(store=store, is_desktop=is_desktop, initial_file=initial_file)
    server, actual_port, _ = start_server(ctx, port=args.port)
    url = f"http://127.0.0.1:{actual_port}/"

    if args.web:
        print(f"SERVER_URL={url}", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            server.server_close()
        return 0

    _write_instance_file(actual_port)
    import webview

    js_api = JsApi(ctx)
    window = webview.create_window(
        APP_NAME,
        url,
        js_api=js_api,
        width=1360,
        height=860,
        min_size=(960, 620),
    )
    ctx.window = window
    try:
        try:
            webview.start(gui="edgechromium", debug=False)
        except Exception:
            webview.start(debug=False)
    finally:
        _remove_instance_file()
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
