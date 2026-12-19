"""Markdown round-trip helpers for every format WordCraft can open.

WordCraft (0.21.0 web) opens/saves ``.docx``, ``.odt``, ``.rtf``, ``.html``,
``.md``, ``.tex`` and ``.txt`` and opens legacy ``.doc`` (import only). The
chat's ``office_read_docx`` / ``office_update_docx`` tools speak Markdown to
the model, so this module converts between Markdown and each of those formats:

- ``.docx`` — existing :class:`DocxDocConverter` (python-docx)
- ``.odt`` / ``.rtf`` / ``.doc`` read — ``anydoc`` (declared dependency
  ``firecrawl-anydoc``); ``.odt`` write builds a minimal ODF text package
- ``.rtf`` write, ``.html`` read/write, ``.tex`` read/write, ``.md``/``.txt``
  — small self-contained converters below

Legacy ``.doc`` is import-only in WordCraft as well: it can be read by the
tools, but updating it is refused with a hint to save as ``.docx`` first.
"""

from __future__ import annotations

import html as html_lib
import io
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from xml.sax.saxutils import escape as _xml_escape
from xml.sax.saxutils import quoteattr as _xml_quoteattr

from octop.infra.utils.doc_edit import (
    DocxDocConverter,
    append_markdown_to_docx,
)

WORDCRAFT_READ_EXTENSIONS = frozenset(
    {"docx", "doc", "odt", "rtf", "html", "htm", "md", "markdown", "tex", "txt"}
)
WORDCRAFT_WRITE_EXTENSIONS = frozenset(
    {"docx", "odt", "rtf", "html", "htm", "md", "markdown", "tex", "txt"}
)

SUPPORTED_EXTENSIONS_LABEL = (
    ".docx, .odt, .rtf, .html, .md, .tex, .txt (legacy .doc is import-only)"
)


def extension_of(path: str) -> str:
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot + 1 :].lower() if dot >= 0 else ""


def is_wordcraft_document(path: str) -> bool:
    return extension_of(path) in WORDCRAFT_READ_EXTENSIONS


# --- Markdown block / inline parsing -------------------------------------


@dataclass
class _Block:
    kind: str  # heading | paragraph | quote | list | code | rule | table
    level: int = 0
    text: str = ""
    items: list[str] = field(default_factory=list)
    ordered: bool = False
    lang: str = ""
    rows: list[list[str]] = field(default_factory=list)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_HR_RE = re.compile(r"^ {0,3}([-*_]){3,}\s*$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_FENCE_RE = re.compile(r"^\s*```(.*)$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{1,}:?$")

_INLINE_RE = re.compile(
    r"(\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_[^_\n]+_|`[^`\n]+`|\[[^\]\n]+\]\([^)\n]+\))"
)
_LINK_RE = re.compile(r"^\[([^\]]+)\]\(([^)]+)\)$")


def _is_block_start(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _FENCE_RE.match(line) or _HEADING_RE.match(stripped) or _HR_RE.match(line):
        return True
    if stripped.startswith(">"):
        return True
    if _BULLET_RE.match(line) or _ORDERED_RE.match(line):
        return True
    if stripped.startswith("|") and stripped.endswith("|"):
        return True
    return False


def _parse_blocks(markdown: str) -> list[_Block]:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[_Block] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        fence = _FENCE_RE.match(line)
        if fence:
            lang = fence.group(1).strip()
            i += 1
            buf: list[str] = []
            while i < n and not lines[i].lstrip().startswith("```"):
                buf.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append(_Block(kind="code", text="\n".join(buf), lang=lang))
            continue
        if _HR_RE.match(line):
            i += 1
            blocks.append(_Block(kind="rule"))
            continue
        heading = _HEADING_RE.match(stripped)
        if heading:
            blocks.append(
                _Block(
                    kind="heading",
                    level=len(heading.group(1)),
                    text=heading.group(2).strip(),
                )
            )
            i += 1
            continue
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            blocks.append(
                _Block(
                    kind="quote",
                    text=" ".join(part.strip() for part in quote_lines if part.strip()),
                )
            )
            continue
        bullet = _BULLET_RE.match(line)
        ordered = _ORDERED_RE.match(line)
        if bullet or ordered:
            is_ordered = ordered is not None
            items: list[str] = []
            while i < n:
                current = lines[i]
                if not current.strip():
                    break
                match = (
                    _ORDERED_RE.match(current)
                    if is_ordered
                    else _BULLET_RE.match(current)
                )
                if match:
                    items.append(match.group(1).strip())
                    i += 1
                    continue
                if items and current.startswith(("  ", "\t")):
                    items[-1] = f"{items[-1]} {current.strip()}"
                    i += 1
                    continue
                break
            blocks.append(_Block(kind="list", ordered=is_ordered, items=items))
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            rows: list[list[str]] = []
            while i < n and lines[i].strip():
                raw = lines[i].strip()
                if not (raw.startswith("|") and raw.endswith("|")):
                    break
                cells = [cell.strip() for cell in raw.strip("|").split("|")]
                is_separator = bool(cells) and all(
                    _TABLE_SEP_CELL_RE.match(cell.replace(" ", "")) for cell in cells
                )
                if not is_separator:
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(_Block(kind="table", rows=rows))
            continue
        # Paragraph: gather soft-wrapped lines until a blank / block start.
        buf = [stripped]
        i += 1
        while i < n and not _is_block_start(lines[i]):
            if lines[i].strip():
                buf.append(lines[i].strip())
            i += 1
        blocks.append(_Block(kind="paragraph", text=" ".join(buf)))
    return blocks


def _inline_tokens(text: str) -> list[tuple[str, str, str | None]]:
    """Split inline Markdown into ``(kind, text, extra)`` tokens."""
    tokens: list[tuple[str, str, str | None]] = []
    last = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > last:
            tokens.append(("text", text[last : match.start()], None))
        token = match.group(0)
        if token.startswith("**") and token.endswith("**") and len(token) > 4:
            tokens.append(("bold", token[2:-2], None))
        elif token.startswith("__") and token.endswith("__") and len(token) > 4:
            tokens.append(("bold", token[2:-2], None))
        elif token.startswith("`") and token.endswith("`") and len(token) > 2:
            tokens.append(("code", token[1:-1], None))
        elif token.startswith("["):
            link = _LINK_RE.match(token)
            if link:
                tokens.append(("link", link.group(1), link.group(2)))
            else:
                tokens.append(("text", token, None))
        elif (token.startswith("*") and token.endswith("*")) or (
            token.startswith("_") and token.endswith("_")
        ):
            tokens.append(("italic", token[1:-1], None))
        else:
            tokens.append(("text", token, None))
        last = match.end()
    if last < len(text):
        tokens.append(("text", text[last:], None))
    return tokens


def _plain_inline(text: str) -> str:
    parts: list[str] = []
    for kind, value, extra in _inline_tokens(text):
        if kind == "link" and extra:
            parts.append(f"{value} ({extra})")
        else:
            parts.append(value)
    return "".join(parts)


# --- Plain text (.txt) ----------------------------------------------------


def markdown_to_plain(markdown: str) -> str:
    parts: list[str] = []
    for block in _parse_blocks(markdown):
        if block.kind == "heading":
            parts.append(_plain_inline(block.text))
        elif block.kind == "paragraph":
            parts.append(_plain_inline(block.text))
        elif block.kind == "quote":
            parts.append(_plain_inline(block.text))
        elif block.kind == "list":
            lines = []
            for idx, item in enumerate(block.items, 1):
                prefix = f"{idx}. " if block.ordered else "- "
                lines.append(prefix + _plain_inline(item))
            parts.append("\n".join(lines))
        elif block.kind == "code":
            parts.append(block.text)
        elif block.kind == "rule":
            parts.append("-----")
        elif block.kind == "table":
            parts.append("\n".join(" | ".join(cell for cell in row) for row in block.rows))
    return "\n\n".join(part for part in parts if part.strip()).strip() + "\n"


# --- HTML -----------------------------------------------------------------


def markdown_to_html_fragment(markdown: str) -> str:
    def inline(text: str) -> str:
        out: list[str] = []
        for kind, value, extra in _inline_tokens(text):
            if kind == "bold":
                out.append(f"<strong>{html_lib.escape(value)}</strong>")
            elif kind == "italic":
                out.append(f"<em>{html_lib.escape(value)}</em>")
            elif kind == "code":
                out.append(f"<code>{html_lib.escape(value)}</code>")
            elif kind == "link" and extra:
                out.append(
                    f'<a href="{html_lib.escape(extra, quote=True)}">'
                    f"{html_lib.escape(value)}</a>"
                )
            else:
                out.append(html_lib.escape(value))
        return "".join(out)

    html_parts: list[str] = []
    for block in _parse_blocks(markdown):
        if block.kind == "heading":
            level = max(1, min(6, block.level))
            html_parts.append(f"<h{level}>{inline(block.text)}</h{level}>")
        elif block.kind == "paragraph":
            html_parts.append(f"<p>{inline(block.text)}</p>")
        elif block.kind == "quote":
            html_parts.append(f"<blockquote><p>{inline(block.text)}</p></blockquote>")
        elif block.kind == "list":
            tag = "ol" if block.ordered else "ul"
            items = "".join(f"<li>{inline(item)}</li>" for item in block.items)
            html_parts.append(f"<{tag}>{items}</{tag}>")
        elif block.kind == "code":
            cls = (
                f' class="language-{html_lib.escape(block.lang, quote=True)}"'
                if block.lang
                else ""
            )
            html_parts.append(
                f"<pre><code{cls}>{html_lib.escape(block.text)}</code></pre>"
            )
        elif block.kind == "rule":
            html_parts.append("<hr>")
        elif block.kind == "table" and block.rows:
            width = max(len(row) for row in block.rows)
            header = block.rows[0] + [""] * (width - len(block.rows[0]))
            head_html = "".join(f"<th>{inline(cell)}</th>" for cell in header)
            body_html = ""
            for row in block.rows[1:]:
                cells = row + [""] * (width - len(row))
                body_html += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>"
            html_parts.append(
                f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>"
            )
    return "\n".join(html_parts)


def markdown_to_html(markdown: str) -> str:
    fragment = markdown_to_html_fragment(markdown)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        "<title>Document</title>\n</head>\n<body>\n"
        f"{fragment}\n"
        "</body>\n</html>\n"
    )


class _HTMLToMarkdown(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.pre = 0
        self.skip = 0
        self.lists: list[str] = []
        self.quote_depth = 0
        self.hrefs: list[str] = []
        self.table_depth = 0
        self.table_rows = 0
        self.table_cells = 0

    def _break(self, count: int = 2) -> None:
        joined = "".join(self.out)
        trailing = len(joined) - len(joined.rstrip("\n"))
        if trailing < count:
            self.out.append("\n" * (count - trailing))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head", "title"):
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "pre":
            self._break(2)
            self.out.append("```\n")
            self.pre += 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._break(2)
            self.out.append("#" * int(tag[1]) + " ")
        elif tag in ("p", "div", "section", "article", "header", "footer"):
            self._break(2)
            if self.quote_depth and tag == "p":
                self.out.append("> ")
        elif tag == "br":
            self.out.append("\n")
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")
        elif tag == "code" and not self.pre:
            self.out.append("`")
        elif tag in ("ul", "ol"):
            self._break(2)
            self.lists.append(tag)
        elif tag == "li":
            self._break(1)
            ordered = bool(self.lists and self.lists[-1] == "ol")
            self.out.append("1. " if ordered else "- ")
        elif tag == "blockquote":
            self._break(2)
            self.quote_depth += 1
        elif tag == "a":
            href = ""
            for key, value in attrs:
                if key.lower() == "href" and value:
                    href = value
                    break
            self.hrefs.append(href)
            self.out.append("[")
        elif tag == "hr":
            self._break(2)
            self.out.append("-----\n\n")
        elif tag == "table":
            self._break(2)
            self.table_depth += 1
            self.table_rows = 0
        elif tag == "tr":
            self._break(1)
            self.table_cells = 0
        elif tag in ("td", "th"):
            self.out.append("| ")
            self.table_cells += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head", "title"):
            if self.skip:
                self.skip -= 1
            return
        if self.skip:
            return
        if tag == "pre":
            self.out.append("\n```")
            self.pre = max(0, self.pre - 1)
            self._break(2)
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._break(2)
        elif tag in ("p", "div", "section", "article", "header", "footer"):
            self._break(2)
        elif tag in ("strong", "b"):
            self.out.append("**")
        elif tag in ("em", "i"):
            self.out.append("*")
        elif tag == "code" and not self.pre:
            self.out.append("`")
        elif tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._break(2)
        elif tag == "li":
            self._break(1)
        elif tag == "blockquote":
            self._break(2)
            self.quote_depth = max(0, self.quote_depth - 1)
        elif tag in ("td", "th"):
            self.out.append(" ")
        elif tag == "a":
            href = self.hrefs.pop() if self.hrefs else ""
            self.out.append(f"]({href})" if href else "]")
        elif tag == "tr":
            self.out.append("|\n")
            if self.table_depth and self.table_rows == 0 and self.table_cells:
                self.out.append("| " + " | ".join("---" for _ in range(self.table_cells)) + " |\n")
            self.table_rows += 1
        elif tag == "table":
            self._break(2)
            self.table_depth = max(0, self.table_depth - 1)


    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.pre:
            self.out.append(data)
        else:
            self.out.append(re.sub(r"\s+", " ", data))

    def markdown(self) -> str:
        text = "".join(self.out)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
        cleaned: list[str] = []
        blank = 0
        for line in lines:
            if not line:
                blank += 1
                if blank <= 1 and cleaned:
                    cleaned.append("")
            else:
                blank = 0
                cleaned.append(line)
        return "\n".join(cleaned).strip() + "\n"


def html_to_markdown(html_text: str) -> str:
    if not html_text.strip():
        return ""
    parser = _HTMLToMarkdown()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        # Last resort: strip tags and return the text.
        text = re.sub(r"<[^>]+>", " ", html_text)
        return html_lib.unescape(re.sub(r"[ \t]+", " ", text)).strip() + "\n"
    return parser.markdown()


# --- ODT ------------------------------------------------------------------

_ODT_CONTENT_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink"'
)


def _odt_inline(text: str) -> str:
    out: list[str] = []
    for kind, value, extra in _inline_tokens(text):
        if kind == "bold":
            out.append(
                f'<text:span text:style-name="Bold">{_xml_escape(value)}</text:span>'
            )
        elif kind == "italic":
            out.append(
                f'<text:span text:style-name="Italic">{_xml_escape(value)}</text:span>'
            )
        elif kind == "code":
            out.append(
                f'<text:span text:style-name="Code">{_xml_escape(value)}</text:span>'
            )
        elif kind == "link" and extra:
            out.append(
                f"<text:a xlink:href={_xml_quoteattr(extra)}>{_xml_escape(value)}</text:a>"
            )
        else:
            out.append(_xml_escape(value))
    return "".join(out)


def markdown_to_odt(markdown: str) -> bytes:
    body: list[str] = []
    table_index = 0
    for block in _parse_blocks(markdown):
        if block.kind == "heading":
            level = max(1, min(6, block.level))
            body.append(
                f'<text:h text:outline-level="{level}">{_odt_inline(block.text)}</text:h>'
            )
        elif block.kind == "paragraph":
            body.append(f"<text:p>{_odt_inline(block.text)}</text:p>")
        elif block.kind == "quote":
            body.append(f"<text:p>{_odt_inline(block.text)}</text:p>")
        elif block.kind == "list":
            style = "NumberList" if block.ordered else "BulletList"
            items = "".join(
                f"<text:list-item><text:p>{_odt_inline(item)}</text:p></text:list-item>"
                for item in block.items
            )
            body.append(f'<text:list text:style-name="{style}">{items}</text:list>')
        elif block.kind == "code":
            for line in (block.text.split("\n") if block.text else [""]):
                body.append(
                    '<text:p><text:span text:style-name="Code">'
                    f"{_xml_escape(line)}</text:span></text:p>"
                )
        elif block.kind == "rule":
            body.append("<text:p>-----</text:p>")
        elif block.kind == "table" and block.rows:
            table_index += 1
            width = max(len(row) for row in block.rows)
            rows_xml: list[str] = []
            for row in block.rows:
                cells = list(row) + [""] * (width - len(row))
                rows_xml.append(
                    "<table:table-row>"
                    + "".join(
                        f"<table:table-cell><text:p>{_odt_inline(cell)}</text:p></table:table-cell>"
                        for cell in cells
                    )
                    + "</table:table-row>"
                )
            body.append(
                f'<table:table table:name="Table{table_index}">'
                f'<table:table-column table:number-columns-repeated="{width}"/>'
                + "".join(rows_xml)
                + "</table:table>"
            )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<office:document-content {_ODT_CONTENT_NS} office:version=\"1.2\">\n"
        "<office:body><office:text>\n"
        + "\n".join(body)
        + "\n</office:text></office:body>\n</office:document-content>\n"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-styles '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'office:version="1.2">\n<office:styles>\n'
        '<style:style style:name="Bold" style:family="text">'
        '<style:text-properties fo:font-weight="bold"/></style:style>\n'
        '<style:style style:name="Italic" style:family="text">'
        '<style:text-properties fo:font-style="italic"/></style:style>\n'
        '<style:style style:name="Code" style:family="text">'
        '<style:text-properties style:font-name="Courier New"/></style:style>\n'
        '<text:list-style style:name="BulletList">'
        '<text:list-level-style-bullet text:level="1" text:bullet-char="•"/>'
        "</text:list-style>\n"
        '<text:list-style style:name="NumberList">'
        '<text:list-level-style-number text:level="1" style:num-format="1" '
        'style:num-suffix="."/>'
        "</text:list-style>\n"
        "</office:styles>\n</office:document-styles>\n"
    )
    meta = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-meta '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
        'office:version="1.2"><office:meta>'
        "<meta:generator>Octop WordCraft</meta:generator>"
        "</office:meta></office:document-meta>\n"
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<manifest:manifest '
        'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.2">\n'
        '<manifest:file-entry manifest:full-path="/" manifest:version="1.2" '
        'manifest:media-type="application/vnd.oasis.opendocument.text"/>\n'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>\n'
        '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>\n'
        "</manifest:manifest>\n"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        mimetype = zipfile.ZipInfo("mimetype")
        mimetype.compress_type = zipfile.ZIP_STORED
        archive.writestr(mimetype, "application/vnd.oasis.opendocument.text")
        archive.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
        archive.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
        archive.writestr("styles.xml", styles, zipfile.ZIP_DEFLATED)
        archive.writestr("meta.xml", meta, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


# --- RTF ------------------------------------------------------------------


def _rtf_escape(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\t":
            out.append("\\tab ")
        elif 32 <= code < 127:
            out.append(ch)
        else:
            units = [code]
            if code > 0xFFFF:
                value = code - 0x10000
                units = [0xD800 + (value >> 10), 0xDC00 + (value & 0x3FF)]
            for unit in units:
                signed = unit if unit < 0x8000 else unit - 0x10000
                out.append(f"\\u{signed}?")
    return "".join(out)


def _rtf_inline(text: str) -> str:
    out: list[str] = []
    for kind, value, extra in _inline_tokens(text):
        if kind == "bold":
            out.append("{\\b " + _rtf_escape(value) + "}")
        elif kind == "italic":
            out.append("{\\i " + _rtf_escape(value) + "}")
        elif kind == "code":
            out.append("{\\f1 " + _rtf_escape(value) + "}")
        elif kind == "link" and extra:
            out.append(_rtf_escape(value) + " (" + _rtf_escape(extra) + ")")
        else:
            out.append(_rtf_escape(value))
    return "".join(out)


def markdown_to_rtf(markdown: str) -> bytes:
    parts: list[str] = [
        "{\\rtf1\\ansi\\ansicpg936\\deff0"
        "{\\fonttbl{\\f0\\fnil Calibri;}{\\f1\\fmodern Consolas;}}"
        "\\viewkind4\\uc1\n"
    ]
    for block in _parse_blocks(markdown):
        if block.kind == "heading":
            level = max(1, min(6, block.level))
            size = max(22, 34 - (level - 1) * 2)
            parts.append(
                f"{{\\pard\\sb160\\sa80\\b\\fs{size} {_rtf_inline(block.text)}\\par}}\n"
            )
        elif block.kind == "paragraph":
            parts.append(f"{{\\pard\\f0\\sa100\\fs22 {_rtf_inline(block.text)}\\par}}\n")
        elif block.kind == "quote":
            parts.append(
                f"{{\\pard\\li360\\i\\f0\\fs22 {_rtf_inline(block.text)}\\par}}\n"
            )
        elif block.kind == "list":
            for idx, item in enumerate(block.items, 1):
                prefix = f"{idx}. " if block.ordered else "• "
                parts.append(
                    f"{{\\pard\\li360\\f0\\fs22 {_rtf_escape(prefix)}"
                    f"{_rtf_inline(item)}\\par}}\n"
                )
        elif block.kind == "code":
            for line in (block.text.split("\n") if block.text else [""]):
                parts.append(
                    f"{{\\pard\\f1\\fs18 {_rtf_escape(line)}\\par}}\n"
                )
        elif block.kind == "rule":
            parts.append("{\\pard\\f0\\fs22 -----\\par}\n")
        elif block.kind == "table" and block.rows:
            for row in block.rows:
                parts.append(
                    "{\\pard\\f0\\fs20 "
                    + " | ".join(_rtf_inline(cell) for cell in row)
                    + "\\par}\n"
                )
    parts.append("}\n")
    return "".join(parts).encode("utf-8")


# --- LaTeX (.tex) ---------------------------------------------------------

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "^": r"\textasciicircum{}",
    "_": r"\_",
    "%": r"\%",
    "~": r"\textasciitilde{}",
}


def _latex_escape(text: str) -> str:
    return "".join(_LATEX_ESCAPES.get(ch, ch) for ch in text)


def _latex_inline(text: str) -> str:
    out: list[str] = []
    for kind, value, extra in _inline_tokens(text):
        if kind == "bold":
            out.append(r"\textbf{" + _latex_escape(value) + "}")
        elif kind == "italic":
            out.append(r"\textit{" + _latex_escape(value) + "}")
        elif kind == "code":
            out.append(r"\texttt{" + _latex_escape(value) + "}")
        elif kind == "link" and extra:
            out.append(
                r"\href{" + _latex_escape(extra) + "}{" + _latex_escape(value) + "}"
            )
        else:
            out.append(_latex_escape(value))
    return "".join(out)


def markdown_to_latex(markdown: str) -> str:
    parts: list[str] = [
        r"\documentclass{article}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage{hyperref}",
        r"\begin{document}",
        "",
    ]
    for block in _parse_blocks(markdown):
        if block.kind == "heading":
            level = max(1, min(4, block.level))
            command = ["section", "subsection", "subsubsection", "paragraph"][
                level - 1
            ]
            parts.append(f"\\{command}{{{_latex_inline(block.text)}}}\n")
        elif block.kind == "paragraph":
            parts.append(_latex_inline(block.text) + "\n")
        elif block.kind == "quote":
            parts.append(
                "\\begin{quote}\n" + _latex_inline(block.text) + "\n\\end{quote}\n"
            )
        elif block.kind == "list":
            env = "enumerate" if block.ordered else "itemize"
            parts.append(f"\\begin{{{env}}}")
            for item in block.items:
                parts.append(r"\item " + _latex_inline(item))
            parts.append(f"\\end{{{env}}}\n")
        elif block.kind == "code":
            parts.append("\\begin{verbatim}\n" + block.text + "\n\\end{verbatim}\n")
        elif block.kind == "rule":
            parts.append("\\hrulefill\n")
        elif block.kind == "table" and block.rows:
            width = max(len(row) for row in block.rows)
            cols = "l" * width
            parts.append(f"\\begin{{tabular}}{{{cols}}}")
            for idx, row in enumerate(block.rows):
                cells = list(row) + [""] * (width - len(row))
                parts.append(" & ".join(_latex_inline(c) for c in cells) + r" \\")
                if idx == 0 and len(block.rows) > 1:
                    parts.append("\\hline")
            parts.append("\\end{tabular}\n")
    parts.append("")
    parts.append(r"\end{document}")
    return "\n".join(parts) + "\n"


_LATEX_SIMPLE_COMMANDS = (
    "textbf|textit|emph|texttt|textrm|textsf|textsc|textnormal|underline|mbox|text"
)


def latex_to_markdown(latex: str) -> str:
    text = re.sub(r"(?<!\\)%.*$", "", latex, flags=re.MULTILINE)
    body_match = re.search(
        r"\\begin\{document\}(.*?)\\end\{document\}", text, flags=re.DOTALL
    )
    if body_match:
        text = body_match.group(1)
    # Verbatim blocks -> fenced code.
    text = re.sub(
        r"\\begin\{verbatim\}(.*?)\\end\{verbatim\}",
        lambda m: "\n```\n" + m.group(1).strip("\n") + "\n```\n",
        text,
        flags=re.DOTALL,
    )
    # Sections.
    for command, hashes in (
        ("section", "#"),
        ("subsection", "##"),
        ("subsubsection", "###"),
        ("paragraph", "####"),
    ):
        text = re.sub(
            rf"\\{command}\*?\{{([^{{}}]*)\}}",
            lambda m, h=hashes: f"\n\n{h} {m.group(1).strip()}\n\n",
            text,
        )
    # Lists.
    def replace_list(match: re.Match[str]) -> str:
        env = match.group(1)
        parts = re.split(r"\\item\b[ \t]*", match.group(2))
        items = [part.strip() for part in parts[1:] if part.strip()]
        if env == "enumerate":
            lines = [f"{idx}. {item}" for idx, item in enumerate(items, 1)]
        else:
            lines = [f"- {item}" for item in items]
        return "\n\n" + "\n".join(lines) + "\n\n"

    text = re.sub(
        r"\\begin\{(itemize|enumerate)\}(.*?)\\end\{\1\}",
        replace_list,
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"(?m)^\s*\\item\b[ \t]*", "- ", text)

    # Tabular environments -> Markdown pipe tables.
    def replace_tabular(match: re.Match[str]) -> str:
        rows: list[list[str]] = []
        for raw_row in re.split(r"\\\\", match.group(1)):
            raw_row = raw_row.replace("\\hline", "").strip()
            if not raw_row:
                continue
            rows.append([cell.strip() for cell in raw_row.split("&")])
        if not rows:
            return "\n\n"
        width = max(len(row) for row in rows)
        lines = []
        for idx, row in enumerate(rows):
            cells = row + [""] * (width - len(row))
            lines.append("| " + " | ".join(cells) + " |")
            if idx == 0:
                lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
        return "\n\n" + "\n".join(lines) + "\n\n"

    text = re.sub(
        r"\\begin\{tabular\}\{[^{}]*\}(.*?)\\end\{tabular\}",
        replace_tabular,
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"\\begin\{[^{}]*\}|\\end\{[^{}]*\}", "\n\n", text)
    # Links before generic commands.
    text = re.sub(
        r"\\href\{([^{}]*)\}\{([^{}]*)\}",
        lambda m: f"[{m.group(2)}]({m.group(1)})",
        text,
    )
    # Inline formatting commands.
    text = re.sub(
        rf"\\(textbf)\{{([^{{}}]*)\}}", lambda m: f"**{m.group(2)}**", text
    )
    text = re.sub(
        rf"\\(textit|emph)\{{([^{{}}]*)\}}", lambda m: f"*{m.group(2)}*", text
    )
    text = re.sub(
        r"\\texttt\{([^{}]*)\}", lambda m: f"`{m.group(1)}`", text
    )
    # Drop remaining commands but keep their argument text.
    for _ in range(3):
        text = re.sub(
            rf"\\{_LATEX_SIMPLE_COMMANDS}\{{([^{{}}]*)\}}", lambda m: m.group(1), text
        )
    text = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", "", text)
    text = text.replace("\\\\", "\n").replace("~", " ")
    for escaped, char in (
        (r"\%", "%"),
        (r"\&", "&"),
        (r"\_", "_"),
        (r"\#", "#"),
        (r"\$", "$"),
        (r"\{", "{"),
        (r"\}", "}"),
    ):
        text = text.replace(escaped, char)
    text = text.replace("{", "").replace("}", "")
    lines = [line.strip() for line in text.split("\n")]
    cleaned: list[str] = []
    blank = 0
    for line in lines:
        if not line:
            blank += 1
            if blank <= 1 and cleaned:
                cleaned.append("")
        else:
            blank = 0
            cleaned.append(line)
    return "\n".join(cleaned).strip() + "\n"


# --- public conversion entry points --------------------------------------


def to_markdown(path: str, data: bytes) -> str:
    ext = extension_of(path)
    if ext == "docx":
        return DocxDocConverter.to_markdown(data)
    if ext in ("odt", "rtf", "doc"):
        if not data.strip():
            return ""
        try:
            import anydoc  # type: ignore[import-untyped]
        except Exception as exc:  # pragma: no cover - dependency is declared
            raise ValueError(
                f"reading .{ext} requires the firecrawl-anydoc package: {exc}"
            ) from exc
        try:
            return anydoc.to_markdown_bytes(data, ext)  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"failed to read .{ext} document: {exc}") from exc
    if ext in ("md", "markdown"):
        return data.decode("utf-8-sig", errors="replace")
    if ext == "txt":
        return data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    if ext in ("html", "htm"):
        return html_to_markdown(data.decode("utf-8-sig", errors="replace"))
    if ext == "tex":
        return latex_to_markdown(data.decode("utf-8-sig", errors="replace"))
    raise ValueError(
        f"unsupported document format .{ext}; supported: {SUPPORTED_EXTENSIONS_LABEL}"
    )


def from_markdown(path: str, markdown: str) -> bytes:
    ext = extension_of(path)
    if ext == "docx":
        return DocxDocConverter.from_markdown(markdown)
    if ext == "doc":
        raise ValueError(
            "旧版 .doc 仅支持导入：WordCraft 不能保存 .doc，AI 也无法写回；请先在 WordCraft 中将文件另存为 .docx 后再编辑新文件。Legacy .doc is import-only in WordCraft — use File > Save As to create a .docx and edit that instead."
        )
    if ext in ("md", "markdown"):
        return (markdown.rstrip() + "\n").encode("utf-8")
    if ext == "txt":
        return markdown_to_plain(markdown).encode("utf-8")
    if ext in ("html", "htm"):
        return markdown_to_html(markdown).encode("utf-8")
    if ext == "odt":
        return markdown_to_odt(markdown)
    if ext == "rtf":
        return markdown_to_rtf(markdown)
    if ext == "tex":
        return markdown_to_latex(markdown).encode("utf-8")
    raise ValueError(
        f"unsupported document format .{ext}; supported: {SUPPORTED_EXTENSIONS_LABEL}"
    )


def append_markdown(path: str, existing: bytes, markdown: str) -> bytes:
    ext = extension_of(path)
    if ext == "docx":
        return append_markdown_to_docx(existing, markdown)
    if ext == "doc":
        raise ValueError(
            "旧版 .doc 仅支持导入：WordCraft 不能保存 .doc，AI 也无法写回；请先在 WordCraft 中将文件另存为 .docx 后再编辑新文件。Legacy .doc is import-only in WordCraft — use File > Save As to create a .docx and edit that instead."
        )
    if not existing.strip():
        return from_markdown(path, markdown)
    if ext in ("md", "markdown"):
        base = existing.decode("utf-8-sig", errors="replace").rstrip()
        addition = markdown.strip()
        return ((base + "\n\n" if base else "") + addition + "\n").encode("utf-8")
    if ext == "txt":
        base = existing.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").rstrip()
        addition = markdown_to_plain(markdown).strip()
        return ((base + "\n\n" if base else "") + addition + "\n").encode("utf-8")
    base_md = to_markdown(path, existing).rstrip()
    addition = markdown.strip()
    combined = (base_md + "\n\n" if base_md else "") + addition
    return from_markdown(path, combined)
