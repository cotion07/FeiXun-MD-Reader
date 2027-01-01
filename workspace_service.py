from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any

from config_store import normalize_path
from converter import read_text_auto


ALLOWED_MD_EXTS = {".md", ".markdown", ".mdown", ".mkd"}
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


def _natural_key(name: str) -> list[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def validate_path_in_workspace(
    target_path: str,
    workspace_dir: str,
    extra_allowed: set[str] | None = None,
) -> str:
    """Resolve real path and ensure it stays inside workspace_dir (or extra_allowed)."""
    if not target_path:
        raise ValueError("路径不能为空")
    real_target = normalize_path(os.path.realpath(target_path))
    real_ws = normalize_path(os.path.realpath(workspace_dir))

    if extra_allowed and real_target in {normalize_path(os.path.realpath(p)) for p in extra_allowed}:
        return real_target

    try:
        common = os.path.commonpath([real_ws, real_target])
    except ValueError as exc:
        raise PermissionError("非法跨驱动器访问路径") from exc

    if common != real_ws:
        raise PermissionError("路径超出当前文档库目录范围")
    return real_target


def scan_workspace(
    root_dir: str,
    favorites: set[str] | None = None,
    allowed_exts: set[str] | None = None,
    recursive: bool = False,
) -> dict[str, Any]:
    """Scan workspace directory for allowed document files (non-recursive by default)."""
    fav_set = {normalize_path(p) for p in (favorites or set())}
    active_exts = {e.lower() for e in allowed_exts} if allowed_exts is not None else {".md"}
    abs_root = normalize_path(root_dir)
    docs: list[dict[str, Any]] = []

    def walk_dir(current_dir: str, rel_prefix: str) -> dict[str, Any]:
        folder_entries: list[dict[str, Any]] = []
        file_entries: list[dict[str, Any]] = []

        try:
            entries = list(os.scandir(current_dir))
        except OSError:
            entries = []

        dirs = (
            [
                e
                for e in entries
                if e.is_dir(follow_symlinks=False)
                and not e.name.startswith(".")
                and e.name not in IGNORED_DIRS
                and not e.name.endswith("_assets")
            ]
            if recursive
            else []
        )
        files = [
            e
            for e in entries
            if e.is_file(follow_symlinks=False)
            and os.path.splitext(e.name)[1].lower() in active_exts
        ]

        dirs.sort(key=lambda e: _natural_key(e.name))
        files.sort(key=lambda e: _natural_key(e.name))

        for d in dirs:
            sub_rel = f"{rel_prefix}/{d.name}" if rel_prefix else d.name
            sub_node = walk_dir(d.path, sub_rel)
            if sub_node["children"]:
                folder_entries.append(sub_node)

        for f in files:
            norm_f = normalize_path(f.path)
            rel_f = f"{rel_prefix}/{f.name}" if rel_prefix else f.name
            try:
                stat = f.stat()
                mtime = stat.st_mtime
                size = stat.st_size
            except OSError:
                mtime = 0.0
                size = 0
            mtime_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else ""
            stem = os.path.splitext(f.name)[0]
            doc_item = {
                "type": "file",
                "path": norm_f,
                "rel_path": rel_f,
                "name": f.name,
                "stem": stem,
                "folder": rel_prefix or "文档库",
                "mtime": mtime,
                "mtime_str": mtime_str,
                "size": size,
                "is_favorite": norm_f in fav_set,
            }
            file_entries.append(doc_item)
            docs.append(doc_item)

        return {
            "type": "folder",
            "name": os.path.basename(current_dir) or current_dir,
            "path": normalize_path(current_dir),
            "rel_path": rel_prefix,
            "children": folder_entries + file_entries,
        }

    tree = walk_dir(abs_root, "")
    return {"tree": tree, "docs": docs}


def read_doc(path: str) -> tuple[str, str]:
    """Read Markdown file content and return (content, mtime_str)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"文档不存在: {path}")
    content, _ = read_text_auto(path)
    mtime = os.path.getmtime(path)
    mtime_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
    return content, mtime_str


def save_doc(path: str, content: str) -> str:
    """Save Markdown content as UTF-8 and return updated mtime_str."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    mtime = os.path.getmtime(path)
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")


def create_doc(
    workspace_dir: str,
    folder_rel: str,
    filename: str,
    initial_content: str | None = None,
) -> str:
    """Create a new .md document inside workspace_dir and return its path."""
    clean_name = re.sub(r'[<>:"/\\|?*]+', "_", (filename or "").strip())
    if not clean_name:
        raise ValueError("文件名不能为空")
    if not os.path.splitext(clean_name)[1].lower() in ALLOWED_MD_EXTS:
        clean_name += ".md"

    target_dir = workspace_dir
    if folder_rel:
        clean_rel = folder_rel.strip("/\\")
        target_dir = os.path.join(workspace_dir, clean_rel)
    target_dir = validate_path_in_workspace(target_dir, workspace_dir)
    os.makedirs(target_dir, exist_ok=True)

    target_path = normalize_path(os.path.join(target_dir, clean_name))
    validate_path_in_workspace(target_path, workspace_dir)

    if os.path.exists(target_path):
        raise FileExistsError(f"同名文档已存在: {clean_name}")

    stem = os.path.splitext(clean_name)[0]
    body = initial_content if initial_content is not None else f"# {stem}\n\n在这里开始编写正文内容...\n"
    save_doc(target_path, body)
    return target_path


def rename_doc(path: str, new_name: str, workspace_dir: str) -> str:
    """Rename a Markdown file within its directory."""
    src = validate_path_in_workspace(path, workspace_dir)
    if not os.path.isfile(src):
        raise FileNotFoundError("原文档不存在")
    clean_name = re.sub(r'[<>:"/\\|?*]+', "_", (new_name or "").strip())
    if not clean_name:
        raise ValueError("新文件名不能为空")
    if os.path.splitext(clean_name)[1].lower() not in ALLOWED_MD_EXTS:
        clean_name += ".md"

    dst = normalize_path(os.path.join(os.path.dirname(src), clean_name))
    validate_path_in_workspace(dst, workspace_dir)
    if dst == src:
        return dst
    if os.path.exists(dst):
        raise FileExistsError(f"目标文件名已存在: {clean_name}")
    os.rename(src, dst)
    return dst


def delete_doc(path: str, workspace_dir: str) -> None:
    """Delete a Markdown file safely within workspace_dir."""
    target = validate_path_in_workspace(path, workspace_dir)
    if not os.path.isfile(target):
        raise FileNotFoundError("文档不存在")
    os.remove(target)


def search_workspace(
    workspace_dir: str,
    query: str,
    limit: int = 50,
    allowed_exts: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Case-insensitive full-text and title search across allowed docs in current folder."""
    q = (query or "").strip()
    if not q:
        return []
    q_lower = q.lower()
    scan = scan_workspace(workspace_dir, allowed_exts=allowed_exts, recursive=False)
    results: list[dict[str, Any]] = []

    for doc in scan["docs"]:
        path = doc["path"]
        matches: list[dict[str, Any]] = []
        title_hit = q_lower in doc["name"].lower()

        try:
            content, _ = read_text_auto(path)
        except OSError:
            continue

        for line_idx, line in enumerate(content.splitlines(), start=1):
            pos = line.lower().find(q_lower)
            if pos != -1:
                start = max(0, pos - 24)
                end = min(len(line), pos + len(q) + 46)
                snippet = line[start:end].strip()
                if start > 0:
                    snippet = "…" + snippet
                if end < len(line):
                    snippet = snippet + "…"
                matches.append({"line": line_idx, "snippet": snippet, "match_text": q})
                if len(matches) >= 5:
                    break

        if title_hit or matches:
            results.append(
                {
                    "path": path,
                    "name": doc["name"],
                    "rel_path": doc["rel_path"],
                    "title_hit": title_hit,
                    "matches": matches,
                }
            )
            if len(results) >= limit:
                break

    return results
