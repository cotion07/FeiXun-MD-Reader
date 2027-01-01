from __future__ import annotations

import ctypes
import os
import sys
from typing import Any

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]


PROG_ID = "FeiXunMDReader.Document"
PROG_DESC = "Markdown 文档（飞迅 MD 阅读器）"
APP_DISPLAY_NAME = "飞迅 MD 阅读器"
APP_REG_NAME = "FeiXunMDReader"

ASSOCIABLE_FORMATS: list[dict[str, Any]] = [
    {"ext": ".md", "label": "Markdown 文档 (.md)", "default": True},
    {"ext": ".markdown", "label": "Markdown 文档 (.markdown)", "default": True},
    {"ext": ".mdown", "label": "Markdown 文档 (.mdown)", "default": True},
    {"ext": ".mkd", "label": "Markdown 文档 (.mkd)", "default": True},
    {"ext": ".txt", "label": "纯文本文档 (.txt)", "default": False},
]

DEFAULT_CLASSES_ROOT = r"Software\Classes"
DEFAULT_CAPABILITIES_ROOT = rf"Software\{APP_REG_NAME}"
REGISTERED_APPS_KEY = r"Software\RegisteredApplications"


def get_launch_command() -> tuple[str, str]:
    """Return (open_command, icon_location) for registering Windows file associations."""
    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        return f'"{exe_path}" "%1"', f'"{exe_path}",0'

    app_py = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py"))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    pyw = os.path.join(exe_dir, "pythonw.exe")
    runner = pyw if os.path.isfile(pyw) else os.path.abspath(sys.executable)
    icon_ico = os.path.abspath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "app_icon.ico")
    )
    icon_loc = f'"{icon_ico}",0' if os.path.isfile(icon_ico) else f'"{runner}",0'
    return f'"{runner}" "{app_py}" "%1"', icon_loc


def notify_shell_assoc_changed() -> None:
    """Notify Windows Explorer to refresh file icons and default handlers."""
    if sys.platform != "win32":
        return
    try:
        # SHCNE_ASSOCCHANGED = 0x08000000, SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _read_default_value(subkey: str) -> str | None:
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "")
            return str(val) if val is not None else ""
    except OSError:
        return None


def get_user_choice_progid(ext: str) -> str | None:
    """Read Windows FileExts UserChoice ProgId for ext if present."""
    if winreg is None:
        return None
    key_path = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "ProgId")
            return str(val) if val else None
    except OSError:
        return None


def _delete_tree(root_hive: Any, subkey: str) -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(root_hive, subkey, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            while True:
                try:
                    child_name = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(root_hive, f"{subkey}\\{child_name}")
        winreg.DeleteKey(root_hive, subkey)
    except OSError:
        pass


def _set_default_value(subkey: str, value: str) -> None:
    if winreg is None:
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_WRITE) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, value)


def _delete_value_if_exists(subkey: str, name: str) -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def get_associations_status(
    classes_root: str = DEFAULT_CLASSES_ROOT,
    check_user_choice: bool = True,
) -> dict[str, Any]:
    """Return status of all associable extensions under HKCU."""
    open_cmd, icon_loc = get_launch_command()
    formats: list[dict[str, Any]] = []
    has_conflict = False

    for item in ASSOCIABLE_FORMATS:
        ext = item["ext"]
        reg_progid = _read_default_value(f"{classes_root}\\{ext}")
        user_choice = get_user_choice_progid(ext) if check_user_choice else None
        is_registered = reg_progid == PROG_ID
        is_user_choice_us = bool(user_choice and user_choice == PROG_ID)
        conflict = bool(user_choice and user_choice != PROG_ID and is_registered)
        if conflict:
            has_conflict = True
        formats.append(
            {
                "ext": ext,
                "label": item["label"],
                "default": item["default"],
                "associated": is_registered,
                "current_progid": user_choice or reg_progid or "",
                "user_choice_conflict": conflict,
                "is_default_active": is_user_choice_us or (is_registered and not user_choice),
            }
        )

    return {
        "formats": formats,
        "has_user_choice_conflict": has_conflict,
        "launch_command": open_cmd,
        "icon_location": icon_loc,
    }


def get_active_allowed_exts(classes_root: str = DEFAULT_CLASSES_ROOT) -> set[str]:
    """Return lowercase extensions allowed in the sidebar: always .md plus associated formats."""
    allowed = {".md"}
    status = get_associations_status(classes_root=classes_root, check_user_choice=False)
    for item in status.get("formats", []):
        if item.get("associated"):
            allowed.add(item["ext"].lower())
    return allowed


def apply_associations(
    selected_exts: list[str],
    classes_root: str = DEFAULT_CLASSES_ROOT,
    capabilities_root: str = DEFAULT_CAPABILITIES_ROOT,
    registered_apps_key: str = REGISTERED_APPS_KEY,
    notify: bool = True,
    check_user_choice: bool = True,
) -> dict[str, Any]:
    """Register or remove HKCU file-format associations for selected extensions."""
    if winreg is None:
        raise RuntimeError("当前系统不支持 Windows 注册表文件关联")

    valid_exts = {item["ext"] for item in ASSOCIABLE_FORMATS}
    selected_set = {e.lower().strip() for e in selected_exts if e and e.lower().strip() in valid_exts}

    open_cmd, icon_loc = get_launch_command()
    progid_key = f"{classes_root}\\{PROG_ID}"
    cap_key = f"{capabilities_root}\\Capabilities"
    cap_fa_key = f"{cap_key}\\FileAssociations"

    if selected_set:
        _set_default_value(progid_key, PROG_DESC)
        _set_default_value(f"{progid_key}\\DefaultIcon", icon_loc)
        _set_default_value(f"{progid_key}\\shell\\open", "使用飞迅 MD 阅读器打开")
        _set_default_value(f"{progid_key}\\shell\\open\\command", open_cmd)

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, cap_key, 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "ApplicationName", 0, winreg.REG_SZ, APP_DISPLAY_NAME)
            winreg.SetValueEx(
                k,
                "ApplicationDescription",
                0,
                winreg.REG_SZ,
                "仿飞书云文档风格的轻量 Markdown 阅读与编辑工具",
            )
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, registered_apps_key, 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, APP_REG_NAME, 0, winreg.REG_SZ, cap_key)
    else:
        _delete_tree(winreg.HKEY_CURRENT_USER, progid_key)
        _delete_tree(winreg.HKEY_CURRENT_USER, cap_key)
        _delete_value_if_exists(registered_apps_key, APP_REG_NAME)

    for item in ASSOCIABLE_FORMATS:
        ext = item["ext"]
        ext_key = f"{classes_root}\\{ext}"
        open_with_key = f"{ext_key}\\OpenWithProgids"
        if ext in selected_set:
            _set_default_value(ext_key, PROG_ID)
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, open_with_key, 0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, PROG_ID, 0, winreg.REG_NONE, b"")
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, cap_fa_key, 0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, ext, 0, winreg.REG_SZ, PROG_ID)
        else:
            if _read_default_value(ext_key) == PROG_ID:
                _set_default_value(ext_key, "")
            _delete_value_if_exists(open_with_key, PROG_ID)
            _delete_value_if_exists(cap_fa_key, ext)

    if notify:
        notify_shell_assoc_changed()

    return get_associations_status(classes_root=classes_root, check_user_choice=check_user_choice)


def open_windows_default_apps() -> bool:
    """Open Windows Settings > Default apps page so user can resolve UserChoice overrides."""
    if sys.platform != "win32":
        return False
    try:
        os.startfile("ms-settings:defaultapps")  # type: ignore[attr-defined]
        return True
    except OSError:
        return False
