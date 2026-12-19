from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


APP_NAME = "飞迅 MD 阅读器"
APP_ID = "FeiXunMDReader"

DEFAULT_UI: dict[str, Any] = {
    "theme": "light",
    "width_mode": "wide",
    "font_size": "md",
    "sidebar_open": True,
    "outline_open": True,
}

DEFAULT_SHORTCUTS: dict[str, str] = {
    "new_doc": "Ctrl+N",
    "open_doc": "Ctrl+O",
    "save": "Ctrl+S",
    "save_as": "Ctrl+Shift+S",
    "undo": "Ctrl+Z",
    "redo": "Ctrl+Y",
    "bold": "Ctrl+B",
    "italic": "Ctrl+I",
    "find_in_doc": "Ctrl+F",
    "replace": "Ctrl+H",
    "global_search": "Ctrl+K",
    "export_html": "Ctrl+E",
    "open_convert": "Ctrl+Shift+I",
    "shortcuts_settings": "Ctrl+,",
    "toggle_sidebar": "Ctrl+\\",
}


def get_resource_path(rel_path: str) -> str:
    """Resolve resource path for both source execution and PyInstaller bundles."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.abspath(os.path.join(base, rel_path))
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path))


def get_app_base_dir() -> str:
    """Return directory containing executable (when frozen) or script."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_config_path() -> str:
    """Return writable config.json path under %APPDATA% with local fallback."""
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    if appdata:
        cfg_dir = os.path.join(appdata, APP_ID)
        try:
            os.makedirs(cfg_dir, exist_ok=True)
            test_path = os.path.join(cfg_dir, ".write_test")
            with open(test_path, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(test_path)
            return os.path.join(cfg_dir, "config.json")
        except OSError:
            pass
    return os.path.join(get_app_base_dir(), ".config.json")


def normalize_path(path: str) -> str:
    """Return normalized absolute path."""
    return os.path.normpath(os.path.abspath(path))


def _ensure_default_workspace() -> str:
    """Ensure a writable default docs folder exists, seeding bundled docs if frozen."""
    base_dir = get_app_base_dir()
    default_docs = normalize_path(os.path.join(base_dir, "docs"))
    os.makedirs(default_docs, exist_ok=True)

    bundled_docs = get_resource_path("docs")
    if os.path.isdir(bundled_docs) and normalize_path(bundled_docs) != default_docs:
        has_any_md = any(Path(default_docs).rglob("*.md"))
        if not has_any_md:
            for root, _, files in os.walk(bundled_docs):
                rel_root = os.path.relpath(root, bundled_docs)
                target_root = default_docs if rel_root == "." else os.path.join(default_docs, rel_root)
                os.makedirs(target_root, exist_ok=True)
                for fname in files:
                    src = os.path.join(root, fname)
                    dst = os.path.join(target_root, fname)
                    if not os.path.exists(dst):
                        shutil.copy2(src, dst)
    return default_docs


class ConfigStore:
    """Thread-safe JSON config store for workspace, recents, favorites, and UI settings."""

    def __init__(self, config_path: str | None = None, initial_workspace: str | None = None):
        self._lock = threading.RLock()
        self.config_path = config_path or get_config_path()
        self._data: dict[str, Any] = self._load_or_init(initial_workspace)

    def _load_or_init(self, initial_workspace: str | None) -> dict[str, Any]:
        raw: dict[str, Any] = {}
        if os.path.isfile(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    raw = loaded
            except (OSError, json.JSONDecodeError):
                raw = {}

        workspace = raw.get("workspace_dir")
        if initial_workspace and os.path.isdir(initial_workspace):
            workspace = normalize_path(initial_workspace)
        elif not workspace or not os.path.isdir(workspace):
            workspace = _ensure_default_workspace()
        else:
            workspace = normalize_path(workspace)

        recent_workspaces = [
            normalize_path(p)
            for p in raw.get("recent_workspaces", [])
            if isinstance(p, str) and os.path.isdir(p)
        ]
        if workspace not in recent_workspaces:
            recent_workspaces.insert(0, workspace)
        recent_workspaces = recent_workspaces[:8]

        recent_docs = []
        seen_docs = set()
        for item in raw.get("recent_docs", []):
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                norm = normalize_path(item["path"])
                if norm not in seen_docs and os.path.isfile(norm):
                    seen_docs.add(norm)
                    recent_docs.append(
                        {
                            "path": norm,
                            "name": item.get("name") or os.path.basename(norm),
                            "opened_at": item.get("opened_at") or "",
                        }
                    )
        recent_docs = recent_docs[:20]

        favorites = []
        seen_fav = set()
        for p in raw.get("favorites", []):
            if isinstance(p, str):
                norm = normalize_path(p)
                if norm not in seen_fav and os.path.isfile(norm):
                    seen_fav.add(norm)
                    favorites.append(norm)

        ui = dict(DEFAULT_UI)
        if isinstance(raw.get("ui"), dict):
            for k, v in raw["ui"].items():
                if k in ui:
                    ui[k] = v

        shortcuts = dict(DEFAULT_SHORTCUTS)
        if isinstance(raw.get("shortcuts"), dict):
            for k, v in raw["shortcuts"].items():
                if k in shortcuts and isinstance(v, str) and v.strip():
                    shortcuts[k] = v.strip()

        data = {
            "workspace_dir": workspace,
            "recent_workspaces": recent_workspaces,
            "recent_docs": recent_docs,
            "favorites": favorites,
            "ui": ui,
            "shortcuts": shortcuts,
        }
        self._data = data
        self._save_locked()
        return data

    def _save_locked(self) -> None:
        parent = os.path.dirname(self.config_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = f"{self.config_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.config_path)

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    def get_workspace_dir(self) -> str:
        with self._lock:
            ws = self._data["workspace_dir"]
            if not os.path.isdir(ws):
                ws = _ensure_default_workspace()
                self._data["workspace_dir"] = ws
                self._save_locked()
            return ws

    def set_workspace_dir(self, path: str) -> str:
        norm = normalize_path(path)
        if not os.path.isdir(norm):
            raise ValueError(f"文件夹不存在: {path}")
        with self._lock:
            self._data["workspace_dir"] = norm
            recents = [p for p in self._data["recent_workspaces"] if p != norm]
            recents.insert(0, norm)
            self._data["recent_workspaces"] = recents[:8]
            self._save_locked()
        return norm

    def record_recent_doc(self, path: str) -> list[dict[str, str]]:
        norm = normalize_path(path)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._lock:
            items = [item for item in self._data["recent_docs"] if item["path"] != norm]
            items.insert(0, {"path": norm, "name": os.path.basename(norm), "opened_at": now_str})
            self._data["recent_docs"] = items[:20]
            self._save_locked()
            return list(self._data["recent_docs"])

    def get_favorites_set(self) -> set[str]:
        with self._lock:
            return set(self._data["favorites"])

    def toggle_favorite(self, path: str) -> bool:
        norm = normalize_path(path)
        with self._lock:
            favs = self._data["favorites"]
            if norm in favs:
                favs.remove(norm)
                state = False
            else:
                favs.append(norm)
                state = True
            self._save_locked()
            return state

    def update_path_references(self, old_path: str, new_path: str | None) -> None:
        """Update or remove path references in favorites and recent_docs after rename/delete."""
        old_norm = normalize_path(old_path)
        new_norm = normalize_path(new_path) if new_path else None
        with self._lock:
            new_favs = []
            for p in self._data["favorites"]:
                if p == old_norm:
                    if new_norm and new_norm not in new_favs:
                        new_favs.append(new_norm)
                else:
                    if p not in new_favs:
                        new_favs.append(p)
            self._data["favorites"] = new_favs

            new_recents = []
            seen = set()
            for item in self._data["recent_docs"]:
                p = item["path"]
                if p == old_norm:
                    if new_norm and new_norm not in seen:
                        seen.add(new_norm)
                        new_recents.append(
                            {
                                "path": new_norm,
                                "name": os.path.basename(new_norm),
                                "opened_at": item.get("opened_at", ""),
                            }
                        )
                elif p not in seen:
                    seen.add(p)
                    new_recents.append(item)
            self._data["recent_docs"] = new_recents
            self._save_locked()

    def update_ui(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ui = self._data["ui"]
            for k, v in patch.items():
                if k in DEFAULT_UI:
                    ui[k] = v
            self._save_locked()
            return dict(ui)

    def get_shortcuts(self) -> dict[str, str]:
        with self._lock:
            return dict(self._data.get("shortcuts", DEFAULT_SHORTCUTS))

    def update_shortcuts(self, patch: dict[str, str]) -> dict[str, str]:
        with self._lock:
            shortcuts = self._data.setdefault("shortcuts", dict(DEFAULT_SHORTCUTS))
            for k, v in patch.items():
                if k in DEFAULT_SHORTCUTS and isinstance(v, str):
                    shortcuts[k] = v.strip() or DEFAULT_SHORTCUTS[k]
            self._save_locked()
            return dict(shortcuts)

    def reset_shortcuts(self) -> dict[str, str]:
        with self._lock:
            self._data["shortcuts"] = dict(DEFAULT_SHORTCUTS)
            self._save_locked()
            return dict(self._data["shortcuts"])
