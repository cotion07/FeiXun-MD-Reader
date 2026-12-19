<div align="center">
  <img src="assets/app_icon.png" alt="飞迅 MD 阅读器" width="112" />
  <h1>飞迅 MD 阅读器</h1>
  <p><strong>仿飞书云文档风格的轻量 Windows Markdown 阅读、直接编辑与多格式转换工具</strong></p>
  <p>
    <a href="https://github.com/cotion07/FeiXun-MD-Reader/releases/latest"><img src="https://img.shields.io/badge/version-v1.2.0-2563EB?style=flat-square" alt="Version" /></a>
    <img src="https://img.shields.io/badge/platform-Windows%2010%2F11-0EA5E9?style=flat-square" alt="Platform" />
    <img src="https://img.shields.io/badge/license-MIT-10B981?style=flat-square" alt="License" />
    <img src="https://img.shields.io/badge/language-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-3370FF?style=flat-square" alt="Language" />
  </p>
</div>

---

## 下载与安装（推荐）

前往本仓库右侧 **[Releases](../../releases/latest)** 页面下载全中文单文件安装程序 **`飞迅MD阅读器_安装程序.exe`**（约 19.8 MB）：

- 双击即可按 **全中文向导** 安装，无需预先配置 Python 环境。
- 安装过程中可自由勾选关联 **`.md`**、`.markdown`、`.mdown`、`.mkd`、`.txt` 等格式。
- 关联后在资源管理器中 **双击 `.md` 文件即可直接打开**（支持单实例复用，不会重复多开窗口）。

---

## 核心特性

- **飞书云文档级三栏阅读体验**：最左侧为本地文档库目录树（支持收藏、最近阅读、搜索、新建/重命名/删除），中左栏提供 **「目录 / 段落」** 双标签，点击任意标题、段落、表格或代码块即可平滑跳转并闪烁高亮。
- **阅读模式直接编辑（无需跳回源码）**：默认「阅读」界面即可直接点击正文修改文字、调整标题、加粗/斜体/删除线/下划线/高亮/行内代码、列表/待办勾选、引用/提示块/分割线、插入链接/本地图片/表格/时间及查找替换，保存后自动转写为规范 Markdown；也可随时切换「分屏」或「源码」模式。
- **表格自动排版 + 手动拖拽调宽高**：鼠标悬停单元格右边线可左右拖拽调列宽，底边线可上下拖拽调行高，尺寸自动记忆，支持一键复制表格或重置列宽行高。
- **常见办公格式一键转 Markdown**：支持单文件或批量将 `.txt`（UTF-8 / GB18030 自动识别与章节标题智能识别）、`.docx`（保留格式、嵌套表格与内嵌图片提取）、`.html`/`.htm`、`.pdf`、`.xlsx`、`.csv` 转换为 `.md`，也支持直接拖入窗口。
- **文件菜单、自定义快捷键与默认格式关联**：顶部「**文件 ▾**」提供新建、打开、保存、另存为、撤销/重做、导出独立 HTML、**快捷键设置**（`Ctrl+,`）及**关联文件格式管理**。
- **轻量离线与深浅色主题**：基于 `pywebview`（Edge WebView2）+ `markdown-it-py` + `Pygments` 打造，完全离线运行，支持宽屏/标准宽度、小/中/大字号与浅色/深色主题。

---

## 常用快捷键（支持在软件内自定义）

| 快捷键 | 功能说明 |
| --- | --- |
| `Ctrl + S` | 保存当前文档 |
| `Ctrl + Shift + S` | 另存为新文档 |
| `Ctrl + Z` / `Ctrl + Y` | 撤销 / 重做 |
| `Ctrl + F` | 当前文档内查找 |
| `Ctrl + H` | 查找与替换 |
| `Ctrl + K` | 全库全文搜索 |
| `Ctrl + B` / `Ctrl + I` | 文字加粗 / 斜体 |
| `Ctrl + E` | 导出为独立 HTML |
| `Ctrl + ,` | 打开快捷键设置 |

---

## 从源码运行与打包

### 环境要求
- Windows 10 / 11（内置 Microsoft Edge WebView2 运行时）
- Python 3.10+

### 安装依赖与启动

```powershell
python -m pip install -r requirements.txt
python app.py
```

也可以直接双击：
- `启动MD阅读器.vbs`：静默启动桌面窗口（无黑框）
- `启动MD阅读器.bat`：批处理启动桌面窗口
- `python app.py --web --port 18765`：启动本地浏览器模式

### 打包便携版 EXE 与全中文安装程序

需要安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php) 后直接运行：

```powershell
.\打包安装程序.bat
```

详细模块职责请参阅 [文件说明与使用指南.md](文件说明与使用指南.md)。

---

## 运行测试

```powershell
python -m unittest discover -s tests -v
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
