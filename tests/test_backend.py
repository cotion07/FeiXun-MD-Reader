from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request

from docx import Document
import openpyxl

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import AppContext, start_server
from config_store import ConfigStore
from converter import convert_bytes_to_md, convert_file_to_md
import file_assoc
from markdown_engine import html_to_markdown, render_markdown
import workspace_service


def _build_minimal_pdf_bytes(title: str, body: str) -> bytes:
    """Create a minimal valid single-page PDF with Helvetica text (no external PDF writer needed)."""
    stream_text = (
        f"BT /F1 18 Tf 72 720 Td ({title}) Tj ET\n"
        f"BT /F1 11 Tf 72 680 Td ({body}) Tj ET\n"
    ).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_text)} >> stream\n".encode("latin-1") + stream_text + b"endstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(buf)


class TestMarkdownEngine(unittest.TestCase):
    def test_render_blocks_headings_tables_and_sanitization(self) -> None:
        md = """# 文档标题

这是一段普通正文，用于测试段落定位。

> [!TIP]
> 这是一个提示框。

## 二、表格与任务

- [x] 已完成事项
- [ ] 待办事项

| 列A | 列B |
| --- | --- |
| 值1 | 值2 |

```python
print("hello")
```

![图](images/demo.png)

<script>alert(1)</script>
<img src="x" onerror="alert(2)" />
"""
        res = render_markdown(md, doc_path=os.path.join(ROOT_DIR, "docs", "sample.md"))
        self.assertGreaterEqual(len(res["headings"]), 2)
        self.assertEqual(res["headings"][0]["id"], "h-0")
        self.assertEqual(res["headings"][0]["text"], "文档标题")

        block_types = [b["type"] for b in res["blocks"]]
        self.assertIn("H1", block_types)
        self.assertIn("paragraph", block_types)
        self.assertIn("table", block_types)
        self.assertIn("code", block_types)
        self.assertIn("list", block_types)

        html = res["html"]
        self.assertIn('class="table-wrap"', html)
        self.assertIn('class="callout callout-tip"', html)
        self.assertIn('class="task-checkbox"', html)
        self.assertIn('class="code-copy-btn"', html)
        self.assertIn("/api/asset?path=", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("onerror=", html)

    def test_html_to_markdown_roundtrip(self) -> None:
        sample_md = """# 一级标题

普通文本包含 **粗体**、*斜体*、~~删除~~、<u>下划线</u> 和 <mark>高亮</mark>。

> [!TIP]
> 提示卡片内容。

- [x] 已完成
- [ ] 未完成

| 列1 | 列2 |
| --- | --- |
| A | 第一行<br>第二行 |

```python
print("ok")
```
"""
        doc_path = os.path.join(ROOT_DIR, "docs", "demo.md")
        rendered = render_markdown(sample_md, doc_path=doc_path)
        # Simulate UI decorations injected by frontend table enhancer
        decorated_html = rendered["html"].replace(
            '<div class="table-wrap">',
            '<div class="table-wrap"><div class="table-mini-bar">重置</div>',
        )
        roundtrip_md = html_to_markdown(decorated_html, doc_path=doc_path)
        self.assertIn("# 一级标题", roundtrip_md)
        self.assertIn("**粗体**", roundtrip_md)
        self.assertIn("<u>下划线</u>", roundtrip_md)
        self.assertIn("<mark>高亮</mark>", roundtrip_md)
        self.assertIn("> [!TIP]", roundtrip_md)
        self.assertIn("- [x] 已完成", roundtrip_md)
        self.assertIn("- [ ] 未完成", roundtrip_md)
        self.assertIn("| 列1 | 列2 |", roundtrip_md)
        self.assertIn("第一行<br>第二行", roundtrip_md)
        self.assertIn("```python", roundtrip_md)
        self.assertNotIn("重置", roundtrip_md)


class TestConverters(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp(prefix="md_conv_test_")
        self.out_dir = os.path.join(self.tmp_dir, "out")
        os.makedirs(self.out_dir, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_convert_txt_gbk_and_utf8(self) -> None:
        txt_path = os.path.join(self.tmp_dir, "novel_gbk.txt")
        with open(txt_path, "w", encoding="gb18030") as f:
            f.write("第一章 初入山谷\n\n晨雾弥漫在子午谷之间。\n\n一、侦察路线\n\n斥候快速前进。\n")

        res = convert_file_to_md(txt_path, self.out_dir, {"smart_headings": True})
        self.assertTrue(res["ok"], res)
        with open(res["output_path"], "r", encoding="utf-8") as f:
            md = f.read()
        self.assertIn("## 第一章 初入山谷", md)
        self.assertIn("## 一、侦察路线", md)
        self.assertIn("晨雾弥漫在子午谷之间。", md)

        # Collision auto-suffix
        res2 = convert_file_to_md(txt_path, self.out_dir, {"smart_headings": True})
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["filename"].endswith("_1.md"))

    def test_convert_docx_with_interleaved_table(self) -> None:
        docx_path = os.path.join(self.tmp_dir, "report.docx")
        doc = Document()
        doc.add_heading("项目周报", level=1)
        p = doc.add_paragraph("本周完成 ")
        run_b = p.add_run("核心模块")
        run_b.bold = True
        p.add_run(" 开发。")
        doc.add_paragraph("支持格式转换", style="List Bullet")

        tbl = doc.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "模块"
        tbl.cell(0, 1).text = "状态"
        tbl.cell(1, 0).text = "渲染器"
        tbl.cell(1, 1).text = "第一行\n第二行"
        doc.add_paragraph("尾段说明。")
        doc.save(docx_path)

        res = convert_file_to_md(docx_path, self.out_dir)
        self.assertTrue(res["ok"], res)
        with open(res["output_path"], "r", encoding="utf-8") as f:
            md = f.read()
        self.assertIn("# 项目周报", md)
        self.assertIn("**核心模块**", md)
        self.assertIn("- 支持格式转换", md)
        self.assertIn("| 模块 | 状态 |", md)
        self.assertIn("第一行<br>第二行", md)
        # Ensure table appears before trailing paragraph (document order preserved)
        self.assertLess(md.index("| 模块 | 状态 |"), md.index("尾段说明。"))

    def test_convert_html_pdf_xlsx_csv(self) -> None:
        html_path = os.path.join(self.tmp_dir, "page.html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write("<html><head><title>网页标题</title></head><body><script>bad()</script><h2>小节</h2><p>正文内容</p></body></html>")
        res_html = convert_file_to_md(html_path, self.out_dir)
        self.assertTrue(res_html["ok"], res_html)
        with open(res_html["output_path"], "r", encoding="utf-8") as f:
            md_html = f.read()
        self.assertIn("# 网页标题", md_html)
        self.assertIn("## 小节", md_html)
        self.assertNotIn("bad()", md_html)

        pdf_path = os.path.join(self.tmp_dir, "sample.pdf")
        with open(pdf_path, "wb") as f:
            f.write(_build_minimal_pdf_bytes("PDF Section Title", "This is a body paragraph inside PDF."))
        res_pdf = convert_file_to_md(pdf_path, self.out_dir)
        self.assertTrue(res_pdf["ok"], res_pdf)
        with open(res_pdf["output_path"], "r", encoding="utf-8") as f:
            md_pdf = f.read()
        self.assertIn("PDF Section Title", md_pdf)
        self.assertIn("This is a body paragraph inside PDF.", md_pdf)

        xlsx_path = os.path.join(self.tmp_dir, "sheet.xlsx")
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "人员"
        ws1.append(["姓名", "角色"])
        ws1.append(["张三", "研发"])
        ws2 = wb.create_sheet("进度")
        ws2.append(["阶段", "百分比"])
        ws2.append(["测试", "100%"])
        wb.save(xlsx_path)
        res_xlsx = convert_file_to_md(xlsx_path, self.out_dir)
        self.assertTrue(res_xlsx["ok"], res_xlsx)
        with open(res_xlsx["output_path"], "r", encoding="utf-8") as f:
            md_xlsx = f.read()
        self.assertIn("## 人员", md_xlsx)
        self.assertIn("| 张三 | 研发 |", md_xlsx)
        self.assertIn("## 进度", md_xlsx)
        self.assertIn("| 测试 | 100% |", md_xlsx)

        csv_path = os.path.join(self.tmp_dir, "data_gbk.csv")
        with open(csv_path, "w", encoding="gb18030", newline="") as f:
            f.write("编号,名称,备注\n1,飞书风格,支持中文\n")
        res_csv = convert_file_to_md(csv_path, self.out_dir)
        self.assertTrue(res_csv["ok"], res_csv)
        with open(res_csv["output_path"], "r", encoding="utf-8") as f:
            md_csv = f.read()
        self.assertIn("| 编号 | 名称 | 备注 |", md_csv)
        self.assertIn("| 1 | 飞书风格 | 支持中文 |", md_csv)

        # Bytes upload helper
        res_bytes = convert_bytes_to_md("bytes_demo.txt", "第一回 开篇\n\n内容测试".encode("utf-8"), self.out_dir)
        self.assertTrue(res_bytes["ok"], res_bytes)


class TestWorkspaceAndHttpApi(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp(prefix="md_api_test_")
        self.ws_dir = os.path.join(self.tmp_dir, "ws")
        os.makedirs(self.ws_dir, exist_ok=True)
        with open(os.path.join(self.ws_dir, "hello.md"), "w", encoding="utf-8") as f:
            f.write("# Hello\n\nInitial paragraph with keyword alpha.\n")

        self.cfg_path = os.path.join(self.tmp_dir, "config.json")
        self.store = ConfigStore(config_path=self.cfg_path, initial_workspace=self.ws_dir)
        self.ctx = AppContext(store=self.store, is_desktop=False)
        self.server, self.port, _ = start_server(self.ctx, port=0)
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _req(self, path: str, method: str = "GET", payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_workspace_security(self) -> None:
        outside = os.path.join(self.tmp_dir, "secret.md")
        with self.assertRaises(PermissionError):
            workspace_service.validate_path_in_workspace(outside, self.ws_dir)

    def test_api_lifecycle(self) -> None:
        st = self._req("/api/state")
        self.assertTrue(st["ok"])
        self.assertEqual(len(st["docs"]), 1)
        doc_path = st["docs"][0]["path"]

        doc = self._req(f"/api/doc?path={urllib.parse.quote(doc_path)}")
        self.assertIn("Hello", doc["html"])

        # Create
        created = self._req("/api/doc/create", "POST", {"filename": "note2", "folder_rel": ""})
        self.assertTrue(created["ok"])
        new_path = created["created_path"]

        # Save with task list and inline <mark>/<u>
        saved = self._req(
            "/api/doc/save",
            "POST",
            {"path": new_path, "content": "# Note2\n\nSearchable beta token with <mark>highlight</mark> and <u>underline</u>.\n\n- [ ] Task item one\n"},
        )
        self.assertIn("Searchable beta token", saved["html"])
        self.assertIn("<mark>highlight</mark>", saved["html"])
        self.assertIn("<u>underline</u>", saved["html"])
        self.assertIn('data-task-index="0"', saved["html"])

        # Toggle task checkbox
        toggled = self._req("/api/doc/toggle_task", "POST", {"path": new_path, "task_index": 0, "checked": True})
        self.assertIn("- [x] Task item one", toggled["content"])

        # Upload image into doc _assets
        png_1x1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        img_res = self._req(
            "/api/doc/upload_image",
            "POST",
            {"doc_path": new_path, "filename": "pixel.png", "content_base64": png_1x1},
        )
        self.assertTrue(img_res["ok"])
        self.assertIn("_assets/pixel.png", img_res["rel_path"])

        # Search
        sr = self._req("/api/search?q=beta")
        self.assertEqual(len(sr["results"]), 1)

        # Favorite
        fav = self._req("/api/favorite", "POST", {"path": new_path})
        self.assertTrue(fav["is_favorite"])

        # Rename
        ren = self._req("/api/doc/rename", "POST", {"path": new_path, "new_name": "note2_renamed.md"})
        renamed_path = ren["new_path"]
        self.assertTrue(os.path.isfile(renamed_path))

        # Upload convert
        b64 = base64.b64encode("第一条\n\n测试转换内容".encode("utf-8")).decode("ascii")
        conv = self._req(
            "/api/convert/upload",
            "POST",
            {"files": [{"name": "sample_up.txt", "content_base64": b64}]},
        )
        self.assertTrue(conv["results"][0]["ok"])

        # Export HTML
        exp = self._req("/api/export/html", "POST", {"title": "Test", "content": "# Exported"})
        self.assertIn("Exported</h1>", exp["html"])

        # Save from WYSIWYG HTML + Save As + Shortcuts
        saved_wy = self._req(
            "/api/doc/save",
            "POST",
            {"path": renamed_path, "html": "<h1>所见即所得</h1><p>直接编辑段落</p>"},
        )
        self.assertIn("# 所见即所得", saved_wy["content"])
        self.assertIn("直接编辑段落", saved_wy["content"])

        html_conv = self._req("/api/html_to_md", "POST", {"html": "<h2>标题二</h2><p>正文</p>"})
        self.assertIn("## 标题二", html_conv["markdown"])

        save_as = self._req(
            "/api/doc/save_as",
            "POST",
            {"filename": "copy_note.md", "html": "<h1>副本</h1><p>内容</p>"},
        )
        self.assertTrue(save_as["ok"])
        self.assertTrue(os.path.isfile(save_as["saved_path"]))
        self._req("/api/doc/delete", "POST", {"path": save_as["saved_path"]})

        sc_upd = self._req("/api/shortcuts", "POST", {"shortcuts": {"export_html": "Alt+E"}})
        self.assertEqual(sc_upd["shortcuts"]["export_html"], "Alt+E")
        sc_rst = self._req("/api/shortcuts", "POST", {"reset": True})
        self.assertEqual(sc_rst["shortcuts"]["export_html"], "Ctrl+E")

        # File associations GET endpoint
        assoc_get = self._req("/api/associations")
        self.assertTrue(assoc_get["ok"])
        exts = [item["ext"] for item in assoc_get["formats"]]
        self.assertEqual(exts, [".md", ".markdown", ".mdown", ".mkd", ".txt"])

        # Open external file via CLI forwarding endpoint
        ext_md = os.path.join(self.tmp_dir, "double_click_open.md")
        with open(ext_md, "w", encoding="utf-8") as f:
            f.write("# CLI Opened\n\nDirect open works.\n")
        cli_res = self._req("/api/open_from_cli", "POST", {"path": ext_md})
        self.assertTrue(cli_res["ok"])
        st_after = self._req("/api/state")
        self.assertEqual(os.path.normpath(st_after["initial_file"]), os.path.normpath(ext_md))

        # Restore workspace dir before deleting
        self._req("/api/workspace", "POST", {"workspace_dir": self.ws_dir})

        # Delete
        deleted = self._req("/api/doc/delete", "POST", {"path": renamed_path})
        self.assertTrue(deleted["ok"])
        self.assertFalse(os.path.exists(renamed_path))


class TestFileAssociations(unittest.TestCase):
    def setUp(self) -> None:
        self.base_key = r"Software\FeiXunMDReader_UnitTest"
        self.classes_root = f"{self.base_key}\\Classes"
        self.cap_root = f"{self.base_key}\\App"
        self.reg_apps_key = f"{self.base_key}\\RegisteredApplications"

    def tearDown(self) -> None:
        if sys.platform == "win32":
            import winreg

            file_assoc._delete_tree(winreg.HKEY_CURRENT_USER, self.base_key)

    def test_apply_and_clear_associations_isolated_key(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        res = file_assoc.apply_associations(
            [".md", ".markdown"],
            classes_root=self.classes_root,
            capabilities_root=self.cap_root,
            registered_apps_key=self.reg_apps_key,
            notify=False,
            check_user_choice=False,
        )
        by_ext = {item["ext"]: item for item in res["formats"]}
        self.assertTrue(by_ext[".md"]["associated"])
        self.assertTrue(by_ext[".markdown"]["associated"])
        self.assertFalse(by_ext[".txt"]["associated"])

        res2 = file_assoc.apply_associations(
            [".md"],
            classes_root=self.classes_root,
            capabilities_root=self.cap_root,
            registered_apps_key=self.reg_apps_key,
            notify=False,
            check_user_choice=False,
        )
        by_ext2 = {item["ext"]: item for item in res2["formats"]}
        self.assertTrue(by_ext2[".md"]["associated"])
        self.assertFalse(by_ext2[".markdown"]["associated"])

        res3 = file_assoc.apply_associations(
            [],
            classes_root=self.classes_root,
            capabilities_root=self.cap_root,
            registered_apps_key=self.reg_apps_key,
            notify=False,
            check_user_choice=False,
        )
        self.assertFalse(any(item["associated"] for item in res3["formats"]))
        self.assertEqual(file_assoc.get_active_allowed_exts(classes_root=self.classes_root), {".md"})

        file_assoc.apply_associations(
            [".md", ".txt"],
            classes_root=self.classes_root,
            capabilities_root=self.cap_root,
            registered_apps_key=self.reg_apps_key,
            notify=False,
            check_user_choice=False,
        )
        self.assertEqual(
            file_assoc.get_active_allowed_exts(classes_root=self.classes_root),
            {".md", ".txt"},
        )

    def test_scan_workspace_strict_non_recursive_and_ext_filter(self) -> None:
        tmp = tempfile.mkdtemp(prefix="md_strict_scan_")
        try:
            for name in ("a.md", "b.markdown", "c.txt", "photo.png", "doc.docx"):
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write("test")
            os.makedirs(os.path.join(tmp, "empty_dir"), exist_ok=True)
            sub_dir = os.path.join(tmp, "sub_with_md")
            os.makedirs(sub_dir, exist_ok=True)
            with open(os.path.join(sub_dir, "nested.md"), "w", encoding="utf-8") as f:
                f.write("# nested")

            # Only .md, no folders, no nested files
            scan_md = workspace_service.scan_workspace(tmp, allowed_exts={".md"}, recursive=False)
            self.assertEqual([d["name"] for d in scan_md["docs"]], ["a.md"])
            self.assertEqual([c["name"] for c in scan_md["tree"]["children"]], ["a.md"])

            # .md + .txt, still no folders and no unrelated formats
            scan_md_txt = workspace_service.scan_workspace(tmp, allowed_exts={".md", ".txt"}, recursive=False)
            self.assertEqual(sorted(d["name"] for d in scan_md_txt["docs"]), ["a.md", "c.txt"])
            self.assertTrue(all(c["type"] == "file" for c in scan_md_txt["tree"]["children"]))

            # Even if recursive=True, empty/unrelated folders are pruned
            scan_rec = workspace_service.scan_workspace(tmp, allowed_exts={".md"}, recursive=True)
            folder_names = [c["name"] for c in scan_rec["tree"]["children"] if c["type"] == "folder"]
            self.assertEqual(folder_names, ["sub_with_md"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
