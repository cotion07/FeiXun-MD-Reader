from __future__ import annotations

import csv
import io
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from charset_normalizer import from_bytes as cn_from_bytes
from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from markdownify import markdownify as html_to_md
import openpyxl
from pypdf import PdfReader


SUPPORTED_EXTENSIONS = {".txt", ".docx", ".html", ".htm", ".pdf", ".xlsx", ".csv"}


def read_text_auto(file_path: str) -> tuple[str, str]:
    """Read text file with automatic encoding detection (UTF-8, UTF-16 BOM, GB18030, charset-normalizer)."""
    with open(file_path, "rb") as f:
        raw = f.read()
    if not raw:
        return "", "utf-8"

    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw[:512]:
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass

    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass

    best = cn_from_bytes(raw).best()
    if best and best.encoding:
        try:
            return raw.decode(best.encoding), best.encoding
        except (UnicodeDecodeError, LookupError):
            pass

    for enc in ("gbk", "big5", "shift_jis", "latin-1"):
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            pass
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


def _resolve_output_path(output_dir: str, stem: str, overwrite: bool = False) -> str:
    safe_stem = re.sub(r'[<>:"/\\|?*]+', "_", stem).strip() or "converted"
    candidate = os.path.join(output_dir, f"{safe_stem}.md")
    if overwrite or not os.path.exists(candidate):
        return candidate
    idx = 1
    while True:
        candidate = os.path.join(output_dir, f"{safe_stem}_{idx}.md")
        if not os.path.exists(candidate):
            return candidate
        idx += 1


def _escape_md_cell(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    cleaned = cleaned.replace("|", "\\|")
    cleaned = re.sub(r"\n+", "<br>", cleaned)
    return cleaned


def _rows_to_markdown_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    max_cols = max((len(r) for r in rows), default=0)
    if max_cols == 0:
        return ""

    norm_rows = []
    for r in rows:
        padded = [_escape_md_cell(str(c) if c is not None else "") for c in r]
        while len(padded) < max_cols:
            padded.append("")
        norm_rows.append(padded)

    header = "| " + " | ".join(norm_rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * max_cols) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm_rows[1:]]
    return "\n".join([header, sep, *body])


def _clean_markdown(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def _convert_txt(input_path: str, stem: str, options: dict[str, Any]) -> tuple[str, list[str]]:
    content, _ = read_text_auto(input_path)
    smart_headings = options.get("smart_headings", True)
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    if not smart_headings:
        body = "\n".join(lines)
        return _clean_markdown(f"# {stem}\n\n{body}"), []

    out_lines: list[str] = [f"# {stem}", ""]
    re_chapter = re.compile(r"^第[一二三四五六七八九十百千万0-9]+[章节篇部回卷].{0,40}$")
    re_cn_num = re.compile(r"^[一二三四五六七八九十]+、.{1,45}$")
    re_sub_num = re.compile(r"^[0-9]+(?:\.[0-9]+)+\s+\S.{0,50}$")

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            out_lines.append("")
            continue
        prev_blank = i == 0 or not lines[i - 1].strip()
        next_blank = i == len(lines) - 1 or not lines[i + 1].strip()
        if len(stripped) <= 55 and not stripped.endswith(("。", "！", "？", ".", "!", "?", "；", ";")):
            if re_chapter.match(stripped) or (prev_blank and re_cn_num.match(stripped)):
                out_lines.append(f"## {stripped}")
                if not next_blank:
                    out_lines.append("")
                continue
            if prev_blank and re_sub_num.match(stripped):
                out_lines.append(f"### {stripped}")
                if not next_blank:
                    out_lines.append("")
                continue
        out_lines.append(line.rstrip())

    return _clean_markdown("\n".join(out_lines)), []


def _extract_paragraph_markdown(
    para: Paragraph,
    doc: Document,
    assets_dir: str,
    assets_rel: str,
    image_counter: list[int],
) -> list[str]:
    """Convert a single python-docx Paragraph into inline Markdown including embedded images."""
    parts: list[str] = []
    # Walk XML children to capture hyperlinks, runs, and embedded drawings in order
    for child in para._p:
        tag_local = child.tag.rsplit("}", 1)[-1]
        if tag_local == "hyperlink":
            r_id = child.get(qn("r:id"))
            url = doc.part.rels[r_id].target_ref if (r_id and r_id in doc.part.rels) else ""
            link_text = "".join(t.text or "" for t in child.findall(f".//{qn('w:t')}"))
            if link_text:
                parts.append(f"[{link_text}]({url})" if url else link_text)
        elif tag_local == "r":
            # Check for embedded images inside drawing/blip
            blips = child.findall(f".//{qn('a:blip')}")
            for blip in blips:
                embed_id = blip.get(qn("r:embed"))
                if embed_id and embed_id in doc.part.related_parts:
                    img_part = doc.part.related_parts[embed_id]
                    ext = os.path.splitext(img_part.partname)[1] or ".png"
                    image_counter[0] += 1
                    os.makedirs(assets_dir, exist_ok=True)
                    img_name = f"img_{image_counter[0]}{ext}"
                    with open(os.path.join(assets_dir, img_name), "wb") as img_f:
                        img_f.write(img_part.blob)
                    parts.append(f"\n![image]({assets_rel}/{img_name})\n")

            run_texts = []
            for t in child.findall(f".//{qn('w:t')}"):
                if t.text:
                    run_texts.append(t.text)
            if child.findall(f".//{qn('w:br')}"):
                run_texts.append("  \n")
            txt = "".join(run_texts)
            if not txt:
                continue

            rpr = child.find(qn("w:rPr"))
            is_bold = False
            is_italic = False
            is_strike = False
            if rpr is not None:
                b_el = rpr.find(qn("w:b"))
                i_el = rpr.find(qn("w:i"))
                s_el = rpr.find(qn("w:strike"))
                if b_el is not None and b_el.get(qn("w:val")) not in ("0", "false"):
                    is_bold = True
                if i_el is not None and i_el.get(qn("w:val")) not in ("0", "false"):
                    is_italic = True
                if s_el is not None and s_el.get(qn("w:val")) not in ("0", "false"):
                    is_strike = True

            lead_ws = txt[: len(txt) - len(txt.lstrip())]
            trail_ws = txt[len(txt.rstrip()) :]
            core = txt.strip()
            if core:
                if is_bold and is_italic:
                    core = f"***{core}***"
                elif is_bold:
                    core = f"**{core}**"
                elif is_italic:
                    core = f"*{core}*"
                if is_strike:
                    core = f"~~{core}~~"
                parts.append(f"{lead_ws}{core}{trail_ws}")
            else:
                parts.append(txt)

    text_line = "".join(parts).strip()
    if not text_line:
        return []

    style_name = (para.style.name if para.style else "") or ""
    lower_style = style_name.lower()

    heading_level = 0
    if lower_style == "title" or style_name == "标题":
        heading_level = 1
    elif lower_style == "subtitle" or style_name == "副标题":
        heading_level = 2
    else:
        m = re.search(r"(?:heading|标题)\s*(\d)", lower_style)
        if m:
            heading_level = min(6, max(1, int(m.group(1))))

    if heading_level:
        return [f"{'#' * heading_level} {text_line}", ""]

    # List detection (via style name or XML numPr)
    ppr = para._p.pPr
    has_num = ppr is not None and ppr.find(qn("w:numPr")) is not None
    if "list bullet" in lower_style or "项目符号" in style_name:
        return [f"- {text_line}"]
    if "list number" in lower_style or "编号" in style_name or has_num:
        # Inspect numFmt if accessible; fallback to '-' if bullet-like
        return [f"1. {text_line}" if "number" in lower_style or "编号" in style_name else f"- {text_line}"]

    if "quote" in lower_style or "引文" in style_name:
        return [f"> {text_line}", ""]

    return [text_line, ""]


def _convert_docx(input_path: str, output_dir: str, out_stem: str) -> tuple[str, list[str]]:
    doc = Document(input_path)
    assets_rel = f"{out_stem}_assets"
    assets_dir = os.path.join(output_dir, assets_rel)
    image_counter = [0]
    md_lines: list[str] = []

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            md_lines.extend(
                _extract_paragraph_markdown(para, doc, assets_dir, assets_rel, image_counter)
            )
        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            rows_data: list[list[str]] = []
            for row in table.rows:
                row_cells: list[str] = []
                for cell in row.cells:
                    cell_parts = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
                    row_cells.append("\n".join(cell_parts))
                rows_data.append(row_cells)
            tbl_md = _rows_to_markdown_table(rows_data)
            if tbl_md:
                md_lines.append("")
                md_lines.append(tbl_md)
                md_lines.append("")

    if not md_lines:
        md_lines.append(f"# {out_stem}")
    return _clean_markdown("\n".join(md_lines)), []


def _convert_html(input_path: str, stem: str) -> tuple[str, list[str]]:
    raw_html, _ = read_text_auto(input_path)
    soup = BeautifulSoup(raw_html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for bad in soup(["script", "style", "noscript"]):
        bad.decompose()

    has_h1 = soup.find("h1") is not None
    body = soup.body if soup.body else soup
    converted = html_to_md(str(body), heading_style="ATX", bullets="-")
    if not has_h1 and title:
        converted = f"# {title}\n\n{converted}"
    elif not converted.strip():
        converted = f"# {stem}\n"
    return _clean_markdown(converted), []


def _convert_pdf(input_path: str, stem: str) -> tuple[str, list[str]]:
    warnings: list[str] = []
    reader = PdfReader(input_path)
    parts: list[str] = [f"# {stem}", ""]
    total_pages = len(reader.pages)

    all_pages_spans: list[list[tuple[float, float, float, str]]] = []
    font_sizes: list[float] = []

    for page in reader.pages:
        spans: list[tuple[float, float, float, str]] = []

        def _visitor(text: str, cm: list[float], tm: list[float], font_dict: Any, font_size: float) -> None:
            if not text or not text.strip():
                return
            x = float(tm[4]) if tm and len(tm) >= 6 else 0.0
            y = float(tm[5]) if tm and len(tm) >= 6 else 0.0
            scale_y = abs(float(tm[3])) if tm and len(tm) >= 4 and tm[3] else 1.0
            eff_size = round(float(font_size or 11.0) * (scale_y if 0.2 <= scale_y <= 20 else 1.0), 1)
            spans.append((y, x, eff_size, text.strip()))
            font_sizes.append(eff_size)

        try:
            page.extract_text(visitor_text=_visitor)
        except Exception:
            spans = []

        if not spans:
            plain = (page.extract_text() or "").strip()
            if plain:
                for idx, line in enumerate(plain.splitlines()):
                    if line.strip():
                        spans.append((float(1000 - idx * 14), 0.0, 11.0, line.strip()))
                        font_sizes.append(11.0)

        all_pages_spans.append(spans)

    body_size = 11.0
    if font_sizes:
        sorted_sizes = sorted(font_sizes)
        body_size = sorted_sizes[len(sorted_sizes) // 2]

    for page_idx, spans in enumerate(all_pages_spans):
        if total_pages > 1:
            parts.append(f"<!-- Page {page_idx + 1} -->")
        if not spans:
            continue

        # Sort top-to-bottom (descending PDF y), then left-to-right (ascending x)
        spans.sort(key=lambda item: (-round(item[0] / 3.0), item[1]))
        lines: list[tuple[float, str]] = []
        cur_y: float | None = None
        cur_texts: list[str] = []
        cur_max_size = body_size

        for y, _x, sz, txt in spans:
            if cur_y is None or abs(y - cur_y) <= 3.5:
                cur_y = y if cur_y is None else cur_y
                cur_texts.append(txt)
                cur_max_size = max(cur_max_size, sz)
            else:
                lines.append((cur_max_size, " ".join(cur_texts)))
                cur_y = y
                cur_texts = [txt]
                cur_max_size = sz
        if cur_texts:
            lines.append((cur_max_size, " ".join(cur_texts)))

        para_buf: list[str] = []
        for sz, line_txt in lines:
            cleaned = re.sub(r"\s{2,}", " ", line_txt).strip()
            if not cleaned:
                continue
            if sz >= body_size * 1.45 and len(cleaned) <= 80:
                if para_buf:
                    parts.append(" ".join(para_buf) + "\n")
                    para_buf.clear()
                parts.append(f"## {cleaned}\n")
            elif sz >= body_size * 1.22 and len(cleaned) <= 80:
                if para_buf:
                    parts.append(" ".join(para_buf) + "\n")
                    para_buf.clear()
                parts.append(f"### {cleaned}\n")
            else:
                para_buf.append(cleaned)
        if para_buf:
            parts.append(" ".join(para_buf) + "\n")

    if len(parts) <= 2:
        warnings.append("PDF 未提取到可识别文本（可能是纯扫描图片型 PDF）")

    return _clean_markdown("\n".join(parts)), warnings


def _convert_xlsx(input_path: str, stem: str) -> tuple[str, list[str]]:
    wb = openpyxl.load_workbook(input_path, data_only=True, read_only=True)
    parts: list[str] = [f"# {stem}", ""]
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None and str(cell).strip() != "" for cell in row):
                    rows.append(["" if cell is None else str(cell) for cell in row])
            if not rows:
                continue
            parts.append(f"## {sheet_name}")
            parts.append("")
            parts.append(_rows_to_markdown_table(rows))
            parts.append("")
    finally:
        wb.close()

    if len(parts) <= 2:
        return _clean_markdown(f"# {stem}\n\n（空工作簿）"), ["工作簿中未检测到有效数据"]
    return _clean_markdown("\n".join(parts)), []


def _convert_csv(input_path: str, stem: str) -> tuple[str, list[str]]:
    text, _ = read_text_auto(input_path)
    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        return _clean_markdown(f"# {stem}\n\n（空表格）"), ["CSV 文件为空"]

    tbl_md = _rows_to_markdown_table(rows)
    return _clean_markdown(f"# {stem}\n\n{tbl_md}"), []


def convert_file_to_md(
    input_path: str,
    output_dir: str,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert a supported document (.txt/.docx/.html/.pdf/.xlsx/.csv) into Markdown."""
    opts = options or {}
    abs_in = os.path.abspath(input_path)
    if not os.path.isfile(abs_in):
        return {
            "ok": False,
            "source_path": abs_in,
            "output_path": None,
            "filename": os.path.basename(abs_in),
            "warnings": [],
            "error": "源文件不存在",
        }

    ext = os.path.splitext(abs_in)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return {
            "ok": False,
            "source_path": abs_in,
            "output_path": None,
            "filename": os.path.basename(abs_in),
            "warnings": [],
            "error": f"不支持的文件格式: {ext}",
        }

    os.makedirs(output_dir, exist_ok=True)
    stem = opts.get("override_stem") or Path(abs_in).stem
    overwrite = bool(opts.get("overwrite", False))
    out_path = _resolve_output_path(output_dir, stem, overwrite=overwrite)
    out_stem = Path(out_path).stem

    try:
        if ext == ".txt":
            md_text, warnings = _convert_txt(abs_in, out_stem, opts)
        elif ext == ".docx":
            md_text, warnings = _convert_docx(abs_in, output_dir, out_stem)
        elif ext in {".html", ".htm"}:
            md_text, warnings = _convert_html(abs_in, out_stem)
        elif ext == ".pdf":
            md_text, warnings = _convert_pdf(abs_in, out_stem)
        elif ext == ".xlsx":
            md_text, warnings = _convert_xlsx(abs_in, out_stem)
        elif ext == ".csv":
            md_text, warnings = _convert_csv(abs_in, out_stem)
        else:
            raise ValueError(f"Unsupported extension: {ext}")

        with open(out_path, "w", encoding="utf-8") as f:
            f.write(md_text)

        return {
            "ok": True,
            "source_path": abs_in,
            "output_path": os.path.abspath(out_path),
            "filename": os.path.basename(out_path),
            "warnings": warnings,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "source_path": abs_in,
            "output_path": None,
            "filename": os.path.basename(abs_in),
            "warnings": [],
            "error": f"转换失败: {exc}",
        }


def convert_bytes_to_md(
    filename: str,
    data: bytes,
    output_dir: str,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert raw uploaded file bytes by staging to a temp file and delegating."""
    safe_name = os.path.basename(filename) or "upload.txt"
    stem = Path(safe_name).stem
    tmp_dir = tempfile.mkdtemp(prefix="mdconv_")
    tmp_file = os.path.join(tmp_dir, safe_name)
    try:
        with open(tmp_file, "wb") as f:
            f.write(data)
        opts = dict(options or {})
        opts["override_stem"] = stem
        res = convert_file_to_md(tmp_file, output_dir, opts)
        res["source_path"] = safe_name
        return res
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
