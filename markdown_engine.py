from __future__ import annotations

import html as html_lib
import os
import re
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag
from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound


DANGEROUS_TAGS = {"script", "iframe", "object", "embed", "style", "form", "meta", "link", "base"}
CALLOUT_MAP = {
    "NOTE": ("note", "说明"),
    "TIP": ("tip", "提示"),
    "IMPORTANT": ("important", "重要"),
    "WARNING": ("warning", "注意"),
    "CAUTION": ("caution", "警告"),
}

_MD_ENGINE = MarkdownIt("commonmark", {"html": True, "breaks": False, "linkify": False}).enable(
    ["table", "strikethrough"]
)
_PYGMENTS_FORMATTER = HtmlFormatter(nowrap=True, cssclass="highlight")


def _build_md_tokens(text: str) -> tuple[str, dict[int, int]]:
    """Parse and render Markdown while recording top-level source lines."""
    tokens = _MD_ENGINE.parse(text)
    for tok in tokens:
        if tok.map and tok.type in {
            "heading_open",
            "paragraph_open",
            "table_open",
            "blockquote_open",
            "bullet_list_open",
            "ordered_list_open",
        }:
            tok.attrSet("data-line", str(tok.map[0] + 1))
    rendered = _MD_ENGINE.renderer.render(tokens, _MD_ENGINE.options, {})

    fence_lines: dict[int, int] = {}
    fence_idx = 0
    for tok in tokens:
        if tok.type in {"fence", "code_block"}:
            fence_lines[fence_idx] = (tok.map[0] + 1) if tok.map else 0
            fence_idx += 1
    return rendered, fence_lines


def _is_unsafe_url(url: str) -> bool:
    cleaned = re.sub(r"[\x00-\x20\s]+", "", url).lower()
    return cleaned.startswith(("javascript:", "vbscript:", "data:text/html"))


def _sanitize_soup(soup: BeautifulSoup) -> None:
    """Remove unsafe HTML tags, event handlers, and dangerous URLs."""
    for tag in list(soup.find_all(DANGEROUS_TAGS)):
        tag.decompose()

    for tag in list(soup.find_all(True)):
        attrs = dict(tag.attrs)
        for attr_name, attr_val in attrs.items():
            lower_attr = attr_name.lower()
            if lower_attr.startswith("on") or lower_attr == "srcdoc":
                del tag.attrs[attr_name]
                continue
            if lower_attr in {"href", "src", "xlink:href", "action"}:
                val_str = " ".join(attr_val) if isinstance(attr_val, list) else str(attr_val)
                if _is_unsafe_url(val_str):
                    del tag.attrs[attr_name]


def _highlight_code(code_text: str, lang: str) -> str:
    if lang:
        try:
            lexer = get_lexer_by_name(lang, stripall=False)
        except ClassNotFound:
            lexer = TextLexer()
    else:
        lexer = TextLexer()
    return highlight(code_text, lexer, _PYGMENTS_FORMATTER)


def _transform_callouts(soup: BeautifulSoup) -> None:
    """Convert GitHub-style blockquotes (> [!NOTE] ...) into styled callout boxes."""
    for bq in list(soup.find_all("blockquote")):
        first_p = bq.find("p", recursive=False)
        if not first_p:
            continue
        raw_text = first_p.get_text()
        m = re.match(r"^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(?:\r?\n)?", raw_text, re.IGNORECASE)
        if not m:
            continue
        key = m.group(1).upper()
        cls_name, label = CALLOUT_MAP[key]

        # Strip [!TYPE] marker from first text node inside first_p
        for child in list(first_p.contents):
            if isinstance(child, str):
                replaced = re.sub(
                    r"^\s*\[!(?:NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(?:\r?\n)?",
                    "",
                    str(child),
                    count=1,
                    flags=re.IGNORECASE,
                )
                child.replace_with(replaced)
                break
        if not first_p.get_text(strip=True) and not first_p.find(True):
            first_p.decompose()

        bq["class"] = ["callout", f"callout-{cls_name}"]
        title_div = soup.new_tag("div", attrs={"class": "callout-title"})
        title_div.string = label
        bq.insert(0, title_div)


def _transform_task_lists(soup: BeautifulSoup) -> None:
    """Convert Markdown [ ] / [x] list items into interactive styled checkboxes."""
    task_idx = 0
    for li in soup.find_all("li"):
        # Check leading text node (directly in li or inside first p)
        target_container: Tag = li
        first_child = next((c for c in li.contents if not (isinstance(c, str) and not c)), None)
        if isinstance(first_child, Tag) and first_child.name == "p":
            target_container = first_child

        if not target_container.contents:
            continue
        first_node = target_container.contents[0]
        if not isinstance(first_node, str):
            continue
        m = re.match(r"^\s*\[([ xX])\]\s+(.*)$", str(first_node), re.DOTALL)
        if not m:
            continue
        checked = m.group(1).lower() == "x"
        rest = m.group(2)

        li_classes = list(li.get("class", []))
        if "task-list-item" not in li_classes:
            li_classes.append("task-list-item")
        li["class"] = li_classes

        parent_ul = li.parent
        if isinstance(parent_ul, Tag):
            ul_classes = list(parent_ul.get("class", []))
            if "task-list" not in ul_classes:
                ul_classes.append("task-list")
            parent_ul["class"] = ul_classes

        checkbox = soup.new_tag(
            "input",
            attrs={
                "type": "checkbox",
                "class": "task-checkbox",
                "data-task-index": str(task_idx),
            },
        )
        task_idx += 1
        if checked:
            checkbox["checked"] = "checked"

        first_node.replace_with(rest)
        target_container.insert(0, " ")
        target_container.insert(0, checkbox)


def _rewrite_links_and_images(soup: BeautifulSoup, doc_path: str | None) -> None:
    doc_dir = os.path.dirname(os.path.abspath(doc_path)) if doc_path else None

    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if not src:
            continue
        if not re.match(r"^(https?:|data:|/api/asset)", src, re.IGNORECASE) and doc_dir:
            abs_img = os.path.normpath(os.path.join(doc_dir, src))
            img["src"] = f"/api/asset?path={quote(abs_img, safe='')}"
        img["loading"] = "lazy"

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href:
            continue
        if href.startswith("#"):
            continue
        if re.match(r"^https?://", href, re.IGNORECASE):
            a["target"] = "_blank"
            a["rel"] = "noopener noreferrer"
            continue
        if doc_dir:
            pure_href = href.split("#", 1)[0]
            if pure_href.lower().endswith((".md", ".markdown", ".mdown", ".mkd")):
                abs_target = os.path.normpath(os.path.join(doc_dir, pure_href))
                a["data-md-link"] = abs_target
                a["class"] = list(a.get("class", [])) + ["internal-md-link"]


def _make_preview(text: str, max_len: int = 86) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def _block_type_and_preview(tag: Tag) -> tuple[str, str]:
    name = tag.name.lower()
    if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        return f"H{name[1]}", _make_preview(tag.get_text(" ", strip=True))
    if name == "table" or (name == "div" and "table-wrap" in tag.get("class", [])):
        tbl = tag if name == "table" else tag.find("table")
        rows = tbl.find_all("tr") if tbl else []
        headers = [th.get_text(" ", strip=True) for th in rows[0].find_all(["th", "td"])] if rows else []
        header_str = " | ".join(h for h in headers[:4] if h)
        summary = f"表格 ({len(rows)}行): {header_str}" if header_str else f"表格 ({len(rows)}行)"
        return "table", _make_preview(summary)
    if name == "blockquote" or (name == "div" and "callout" in tag.get("class", [])):
        return "quote", _make_preview(tag.get_text(" ", strip=True))
    if name == "pre" or (name == "div" and "code-block" in tag.get("class", [])):
        code_el = tag.find("code")
        code_text = code_el.get_text(" ", strip=True) if code_el else tag.get_text(" ", strip=True)
        return "code", _make_preview(f"代码: {code_text}")
    if name in {"ul", "ol"}:
        items = tag.find_all("li", recursive=False)
        first_txt = items[0].get_text(" ", strip=True) if items else ""
        return "list", _make_preview(f"列表({len(items)}项): {first_txt}")
    return "paragraph", _make_preview(tag.get_text(" ", strip=True))


def render_markdown(text: str, doc_path: str | None = None) -> dict[str, Any]:
    """Render Markdown to sanitized HTML along with headings, clickable blocks, and stats."""
    source = text or ""
    raw_html, fence_lines = _build_md_tokens(source)

    soup = BeautifulSoup(f"<div id='__md_root'>{raw_html}</div>", "html.parser")
    root = soup.find("div", id="__md_root")
    assert root is not None

    _sanitize_soup(soup)
    _transform_callouts(soup)
    _transform_task_lists(soup)
    _rewrite_links_and_images(soup, doc_path)

    # Syntax highlight code blocks and wrap with header bar
    fence_idx = 0
    for pre in list(root.find_all("pre")):
        code_tag = pre.find("code")
        lang = ""
        code_str = code_tag.get_text() if code_tag else pre.get_text()
        if code_tag:
            for cls in code_tag.get("class", []):
                if cls.startswith("language-"):
                    lang = cls[len("language-") :]
                    break

        highlighted_inner = _highlight_code(code_str, lang)
        line_num = fence_lines.get(fence_idx, 0)
        fence_idx += 1

        wrapper = soup.new_tag("div", attrs={"class": "code-block"})
        if line_num:
            wrapper["data-line"] = str(line_num)

        header = soup.new_tag("div", attrs={"class": "code-header"})
        lang_span = soup.new_tag("span", attrs={"class": "code-lang"})
        lang_span.string = lang.upper() if lang else "纯文本"
        copy_btn = soup.new_tag(
            "button",
            attrs={"type": "button", "class": "code-copy-btn", "title": "复制代码"},
        )
        copy_btn.string = "复制"
        header.append(lang_span)
        header.append(copy_btn)

        new_pre = soup.new_tag("pre", attrs={"class": "code-pre"})
        new_code = soup.new_tag("code", attrs={"class": f"highlight language-{lang or 'text'}"})
        frag = BeautifulSoup(highlighted_inner, "html.parser")
        new_code.append(frag)
        new_pre.append(new_code)

        wrapper.append(header)
        wrapper.append(new_pre)
        pre.replace_with(wrapper)

    # Wrap tables in scrollable container preserving data-line
    for tbl in list(root.find_all("table")):
        if isinstance(tbl.parent, Tag) and "table-wrap" in tbl.parent.get("class", []):
            continue
        wrap = soup.new_tag("div", attrs={"class": "table-wrap"})
        if tbl.get("data-line"):
            wrap["data-line"] = tbl["data-line"]
        tbl.wrap(wrap)

    # Extract headings & top-level blocks for exact click-to-jump
    headings: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    heading_counter = 0
    block_counter = 0
    current_heading_id: str | None = None

    block_tags = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote", "ul", "ol", "table", "pre"}

    for child in list(root.children):
        if not isinstance(child, Tag):
            continue
        tag_name = child.name.lower()
        classes = child.get("class", [])
        is_wrapped_block = tag_name == "div" and (
            "table-wrap" in classes or "code-block" in classes or "callout" in classes
        )
        if tag_name not in block_tags and not is_wrapped_block:
            continue

        line_val = 0
        if child.get("data-line"):
            try:
                line_val = int(child["data-line"])
            except (TypeError, ValueError):
                line_val = 0

        if tag_name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            h_id = f"h-{heading_counter}"
            heading_counter += 1
            child["id"] = h_id
            h_text = child.get_text(" ", strip=True)
            headings.append(
                {
                    "id": h_id,
                    "level": int(tag_name[1]),
                    "text": h_text,
                    "line": line_val,
                }
            )
            current_heading_id = h_id

        blk_type, preview = _block_type_and_preview(child)
        if not preview and blk_type == "paragraph":
            # Skip empty spacer paragraphs (e.g. image-only p gets alt or placeholder)
            if child.find("img"):
                preview = "[图片]"
            else:
                continue

        blk_id = f"blk-{block_counter}"
        block_counter += 1
        child["data-block-id"] = blk_id
        if not child.get("id"):
            child["id"] = blk_id

        blocks.append(
            {
                "id": blk_id,
                "type": blk_type,
                "preview": preview,
                "line": line_val,
                "heading_id": current_heading_id,
            }
        )

    inner_html = "".join(str(c) for c in root.children)

    # Stats
    plain_chars = len(re.sub(r"\s+", "", source))
    words = len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+", source))
    lines_count = len(source.splitlines()) if source else 0
    reading_minutes = max(1, round(words / 320)) if words > 0 else 1

    return {
        "html": inner_html,
        "headings": headings,
        "blocks": blocks,
        "stats": {
            "chars": plain_chars,
            "words": words,
            "lines": lines_count,
            "reading_minutes": reading_minutes,
        },
    }


_REVERSE_CALLOUT_MAP = {cls_name: key for key, (cls_name, _) in CALLOUT_MAP.items()}


def _restore_asset_src(src: str, doc_dir: str | None) -> str:
    if not src:
        return ""
    if src.startswith("/api/asset?"):
        qs = parse_qs(urlparse(src).query)
        raw_path = qs.get("path", [""])[0]
        if raw_path:
            abs_p = os.path.normpath(unquote(raw_path))
            if doc_dir:
                try:
                    rel = os.path.relpath(abs_p, doc_dir).replace("\\", "/")
                    if not rel.startswith(".."):
                        return rel
                except ValueError:
                    pass
            return abs_p
    return src


def _inline_html_to_md(node: Any, doc_dir: str | None, in_table: bool = False) -> str:
    if isinstance(node, NavigableString):
        text = str(node)
        if not text:
            return ""
        text = text.replace("\xa0", " ")
        return text

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()
    classes = node.get("class", [])

    if name in {"script", "style"}:
        return ""
    if "table-mini-bar" in classes or "col-resize-handle" in classes or "row-resize-handle" in classes or "code-header" in classes:
        return ""
    if name == "input" and "task-checkbox" in classes:
        return ""
    if name == "br":
        return "<br>" if in_table else "  \n"
    if name == "img":
        src = _restore_asset_src((node.get("src") or "").strip(), doc_dir)
        alt = (node.get("alt") or "").strip()
        return f"![{alt}]({src})"

    inner = "".join(_inline_html_to_md(c, doc_dir, in_table=in_table) for c in node.children)

    if name == "mark" and "doc-find-match" in classes:
        return inner
    if name in {"strong", "b"}:
        s = inner.strip()
        return f"**{s}**" if s else ""
    if name in {"em", "i"}:
        s = inner.strip()
        return f"*{s}*" if s else ""
    if name in {"s", "del", "strike"}:
        s = inner.strip()
        return f"~~{s}~~" if s else ""
    if name == "u":
        return f"<u>{inner}</u>" if inner.strip() else ""
    if name == "mark":
        return f"<mark>{inner}</mark>" if inner.strip() else ""
    if name in {"sub", "sup"}:
        return f"<{name}>{inner}</{name}>" if inner.strip() else ""
    if name == "code":
        code_txt = node.get_text()
        if "`" in code_txt:
            return f"`` {code_txt} ``"
        return f"`{code_txt}`"
    if name == "a":
        href = (node.get("href") or "").strip()
        label = inner.strip() or href
        return f"[{label}]({href})" if href else label
    return inner


def _list_to_md(list_tag: Tag, doc_dir: str | None, indent: int = 0) -> list[str]:
    ordered = list_tag.name.lower() == "ol"
    lines: list[str] = []
    prefix_space = "  " * indent
    idx = 1

    for li in list_tag.find_all("li", recursive=False):
        classes = li.get("class", [])
        cb = li.find("input", attrs={"class": "task-checkbox"})
        is_task = "task-list-item" in classes or cb is not None
        checked = bool(cb and cb.has_attr("checked")) if cb else False

        inline_parts: list[str] = []
        sublists: list[Tag] = []

        for child in li.children:
            if isinstance(child, Tag) and child.name.lower() in {"ul", "ol"}:
                sublists.append(child)
            elif isinstance(child, Tag) and child.name.lower() == "p":
                p_txt = "".join(_inline_html_to_md(c, doc_dir) for c in child.children).strip()
                if p_txt:
                    inline_parts.append(p_txt)
            else:
                inline_parts.append(_inline_html_to_md(child, doc_dir))

        item_text = re.sub(r"[ \t]+", " ", "".join(inline_parts)).strip()
        if is_task:
            bullet = f"- [{'x' if checked else ' '}] "
        elif ordered:
            bullet = f"{idx}. "
            idx += 1
        else:
            bullet = "- "

        lines.append(f"{prefix_space}{bullet}{item_text}".rstrip())
        for sub in sublists:
            lines.extend(_list_to_md(sub, doc_dir, indent + 1))

    return lines


def _table_to_md(table_tag: Tag, doc_dir: str | None) -> str:
    rows_out: list[list[str]] = []
    for tr in table_tag.find_all("tr"):
        row_cells: list[str] = []
        for cell in tr.find_all(["th", "td"], recursive=False):
            # Convert paragraphs/divs inside cell cleanly to <br>
            cell_blocks: list[str] = []
            has_block_children = any(
                isinstance(c, Tag) and c.name.lower() in {"p", "div"} for c in cell.children
            )
            if has_block_children:
                buf = []
                for c in cell.children:
                    if isinstance(c, Tag) and c.name.lower() in {"p", "div"}:
                        if buf:
                            t = "".join(buf).strip()
                            if t:
                                cell_blocks.append(t)
                            buf = []
                        pt = "".join(_inline_html_to_md(sub, doc_dir, in_table=True) for sub in c.children).strip()
                        if pt:
                            cell_blocks.append(pt)
                    else:
                        buf.append(_inline_html_to_md(c, doc_dir, in_table=True))
                if buf:
                    t = "".join(buf).strip()
                    if t:
                        cell_blocks.append(t)
                raw_cell = "<br>".join(cell_blocks)
            else:
                raw_cell = "".join(_inline_html_to_md(c, doc_dir, in_table=True) for c in cell.children)

            cleaned = re.sub(r"[ \t]*\n[ \t]*", "<br>", raw_cell).strip()
            cleaned = cleaned.replace("|", "\\|")
            row_cells.append(cleaned)
        if row_cells:
            rows_out.append(row_cells)

    if not rows_out:
        return ""
    max_cols = max(len(r) for r in rows_out)
    norm = [r + [""] * (max_cols - len(r)) for r in rows_out]
    header = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join(["---"] * max_cols) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join([header, sep, *body])


def _blocks_to_md(container: Tag, doc_dir: str | None) -> list[str]:
    out: list[str] = []
    inline_buf: list[str] = []

    def flush_inline() -> None:
        nonlocal inline_buf
        if not inline_buf:
            return
        txt = "".join(inline_buf).strip()
        inline_buf = []
        if txt:
            out.append(txt)

    for child in container.children:
        if isinstance(child, NavigableString):
            s = str(child)
            if s.strip() or inline_buf:
                inline_buf.append(s.replace("\xa0", " "))
            continue
        if not isinstance(child, Tag):
            continue

        name = child.name.lower()
        classes = child.get("class", [])

        if "table-mini-bar" in classes or "col-resize-handle" in classes or "row-resize-handle" in classes:
            continue

        if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            flush_inline()
            level = int(name[1])
            h_txt = "".join(_inline_html_to_md(c, doc_dir) for c in child.children).strip()
            if h_txt:
                out.append(f"{'#' * level} {h_txt}")
            continue

        if "code-block" in classes or name == "pre":
            flush_inline()
            code_el = child.find("code")
            lang = ""
            if code_el:
                for cls in code_el.get("class", []):
                    if cls.startswith("language-"):
                        lang = cls[len("language-") :]
                        break
                if lang == "text":
                    lang = ""
                code_str = code_el.get_text()
            else:
                code_str = child.get_text()
            code_str = code_str.rstrip("\n")
            out.append(f"```{lang}\n{code_str}\n```")
            continue

        if "table-wrap" in classes or name == "table":
            flush_inline()
            tbl = child if name == "table" else child.find("table")
            if tbl:
                tbl_md = _table_to_md(tbl, doc_dir)
                if tbl_md:
                    out.append(tbl_md)
            continue

        if name == "blockquote":
            flush_inline()
            callout_type = None
            for cls in classes:
                if cls.startswith("callout-"):
                    callout_type = _REVERSE_CALLOUT_MAP.get(cls[len("callout-") :])
                    break
            clone = BeautifulSoup(str(child), "html.parser").find("blockquote")
            if clone:
                if callout_type:
                    t_div = clone.find("div", attrs={"class": "callout-title"})
                    if t_div:
                        t_div.decompose()
                inner_blocks = _blocks_to_md(clone, doc_dir)
                bq_lines: list[str] = []
                if callout_type:
                    bq_lines.append(f"> [!{callout_type}]")
                for b_idx, blk_txt in enumerate(inner_blocks):
                    for ln in blk_txt.splitlines():
                        bq_lines.append(f"> {ln}" if ln else ">")
                    if b_idx < len(inner_blocks) - 1:
                        bq_lines.append(">")
                if bq_lines:
                    out.append("\n".join(bq_lines))
            continue

        if name in {"ul", "ol"}:
            flush_inline()
            list_lines = _list_to_md(child, doc_dir, 0)
            if list_lines:
                out.append("\n".join(list_lines))
            continue

        if name == "hr":
            flush_inline()
            out.append("---")
            continue

        if name == "p":
            flush_inline()
            p_txt = "".join(_inline_html_to_md(c, doc_dir) for c in child.children).strip()
            if p_txt:
                out.append(p_txt)
            continue

        if name == "div":
            flush_inline()
            nested = _blocks_to_md(child, doc_dir)
            out.extend(nested)
            continue

        # Inline element at container root
        inline_buf.append(_inline_html_to_md(child, doc_dir))

    flush_inline()
    return out


def html_to_markdown(html: str, doc_path: str | None = None) -> str:
    """Convert WYSIWYG-edited reader HTML back into clean GFM Markdown."""
    doc_dir = os.path.dirname(os.path.abspath(doc_path)) if doc_path else None
    soup = BeautifulSoup(f"<div id='__wy_root'>{html or ''}</div>", "html.parser")
    root = soup.find("div", id="__wy_root")
    if root is None:
        return ""
    blocks = _blocks_to_md(root, doc_dir)
    md = "\n\n".join(b for b in blocks if b.strip())
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return (md + "\n") if md else ""


def build_standalone_html(title: str, rendered_html: str) -> str:
    """Wrap rendered Markdown HTML in a self-contained printable HTML document."""
    safe_title = html_lib.escape(title)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{safe_title}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; color: #1f2329; background: #fff; margin: 0; padding: 36px 24px; line-height: 1.75; }}
  .doc {{ max-width: 960px; margin: 0 auto; }}
  h1,h2,h3,h4 {{ color: #1f2329; margin-top: 1.4em; margin-bottom: 0.6em; font-weight: 600; }}
  table {{ border-collapse: collapse; width: 100%; margin: 16px 0; font-size: 14px; }}
  th, td {{ border: 1px solid #dee0e3; padding: 8px 12px; text-align: left; vertical-align: top; }}
  th {{ background: #f5f6f7; font-weight: 600; }}
  .table-wrap {{ overflow-x: auto; }}
  blockquote {{ margin: 14px 0; padding: 10px 16px; border-left: 3px solid #3370ff; background: #f5f7fb; color: #4e5969; border-radius: 0 6px 6px 0; }}
  pre, code {{ font-family: Consolas, "Courier New", monospace; }}
  .code-block {{ border: 1px solid #e5e6eb; border-radius: 8px; overflow: hidden; margin: 14px 0; background: #f7f8fa; }}
  .code-header {{ display: flex; justify-content: space-between; padding: 6px 12px; background: #eff1f5; font-size: 12px; color: #646a73; }}
  .code-copy-btn {{ display: none; }}
  .code-pre {{ margin: 0; padding: 12px 14px; overflow-x: auto; font-size: 13px; }}
  img {{ max-width: 100%; border-radius: 6px; }}
</style>
</head>
<body>
  <article class="doc">
    {rendered_html}
  </article>
</body>
</html>
"""
