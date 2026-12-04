"""DocLang page to readable Markdown, derived from the .dclg master.

The .dclg file stays the master (Tom's DocLang trial, 2026-12-03); this
rendering is for reading and is lossy on purpose: coordinates are dropped,
table spans become empty slots (GitHub Markdown has no spans; the master and
the DoclingDocument JSON keep them), page headers and footers become HTML
comments in place.

It reads the model's raw token form with a forgiving tokenizer, not an XML
parser, so an invalid page (a mismatched tag, a short table row) still renders
the way the model wrote it. The 2026-12-03 benchmark found docling-core's own
Markdown export flattens two-level headers, writes HTML entities and drops text
inside figures; this renderer keeps all three.
"""

from __future__ import annotations

import html
import json
import re

TOKEN = re.compile(r"<(/?)([a-z_]+)((?:\s+[a-z_]+=\"[^\"]*\")*)\s*(/?)>")
CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
ATTR = re.compile(r'([a-z_]+)="([^"]*)"')
PLACEHOLDER = re.compile(r"\x00(\d+)\x00")
CELLS = {"fcel", "ecel", "ched", "rhed", "srow", "corn", "lcel", "ucel", "xcel"}
SPAN = {"lcel", "ucel", "xcel"}
# Tokens that never open a scope, whether or not the model self-closed them.
VOID = CELLS | {"nl", "ldiv", "br", "page_break", "location", "default_resolution", "thread", "xref", "href"}
PROPS = {"layer", "label"}
INLINE = {
    "bold": ("**", "**"),
    "italic": ("*", "*"),
    "underline": ("<u>", "</u>"),
    "strikethrough": ("~~", "~~"),
    "superscript": ("<sup>", "</sup>"),
    "subscript": ("<sub>", "</sub>"),
}


class Node:
    __slots__ = ("name", "attrs", "children", "props")

    def __init__(self, name: str, attrs: dict) -> None:
        self.name = name
        self.attrs = attrs
        self.children: list = []
        self.props: dict = {}


def parse(dclg: str) -> Node:
    """A forgiving element tree: a closing tag pops to its open element if one
    is open and is ignored otherwise; location tokens are dropped."""
    raw: list[str] = []

    def keep(match):
        raw.append(match.group(1))
        return f"\x00{len(raw) - 1}\x00"

    source = CDATA.sub(keep, dclg)
    root = Node("#root", {})
    stack = [root]

    def add_text(fragment: str) -> None:
        if not fragment:
            return
        parts = PLACEHOLDER.split(fragment)
        text = "".join(raw[int(p)] if i % 2 else html.unescape(p) for i, p in enumerate(parts))
        stack[-1].children.append(text)

    pos = 0
    for match in TOKEN.finditer(source):
        add_text(source[pos : match.start()])
        pos = match.end()
        closing, name, attr_text, self_closing = match.groups()
        if closing:
            for depth in range(len(stack) - 1, 0, -1):
                if stack[depth].name == name:
                    del stack[depth:]
                    break
            continue
        if name == "location":
            continue
        attrs = dict(ATTR.findall(attr_text))
        if name in PROPS and (self_closing or "value" in attrs):
            stack[-1].props[name] = attrs.get("value")
            continue
        node = Node(name, attrs)
        stack[-1].children.append(node)
        if not self_closing and name not in VOID:
            stack.append(node)
    add_text(source[pos:])
    return root


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def raw_text(node: Node) -> str:
    out = []
    for child in node.children:
        out.append(child if isinstance(child, str) else raw_text(child))
    return "".join(out)


def inline(children: list) -> str:
    out = []
    for child in children:
        if isinstance(child, str):
            out.append(child)
            continue
        name = child.name
        if name == "formula":
            body = raw_text(child).strip()
            out.append(f"${body}$" if body else "")
        elif name in INLINE:
            body = inline(child.children)
            if body.strip():
                left, right = INLINE[name]
                out.append(f"{left}{body.strip()}{right}")
        elif name in ("br", "ldiv", "nl"):
            out.append(" ")
        elif name in VOID:
            continue
        else:
            out.append(" " + inline(child.children) + " ")
    return "".join(out)


def paragraph(text: str) -> str:
    text = squash(text)
    if text[:1] in ("#", ">"):
        text = "\\" + text
    return text


def comment(text: str) -> str:
    return squash(text).replace("--", "–")


def table_rows(node: Node) -> tuple[list[str], list[list[str]], list[str]]:
    """Captions, grid rows and footnotes of a <table> (or a chart's <tabular>)."""
    captions: list[str] = []
    footnotes: list[str] = []
    rows: list[list[str]] = []
    row: list[list] = []
    cell: list | None = None
    for child in node.children:
        if isinstance(child, Node) and child.name == "caption":
            captions.append(squash(inline(child.children)))
            continue
        if isinstance(child, Node) and child.name == "footnote":
            footnotes.append(squash(inline(child.children)))
            continue
        if isinstance(child, Node) and child.name in CELLS:
            cell = [child.name, []]
            row.append(cell)
            continue
        if isinstance(child, Node) and child.name == "nl":
            rows.append(row)
            row, cell = [], None
            continue
        if cell is not None:
            cell[1].append(child)
    if row:
        rows.append(row)
    grid = [["" if kind in SPAN else squash(inline(parts)) for kind, parts in r] for r in rows]
    return captions, grid, footnotes


def gfm(grid: list[list[str]]) -> str:
    width = max((len(r) for r in grid), default=0)
    if not width:
        return ""
    cell = lambda s: s.replace("|", "\\|")
    padded = [r + [""] * (width - len(r)) for r in grid]
    lines = ["| " + " | ".join(cell(c) for c in padded[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(cell(c) for c in r) + " |" for r in padded[1:]]
    return "\n".join(lines)


def render_table(node: Node) -> list[str]:
    captions, grid, footnotes = table_rows(node)
    out = [paragraph(c) for c in captions if c]
    body = gfm(grid)
    if body:
        out.append(body)
    out += [paragraph(f) for f in footnotes if f]
    return out


def render_list(node: Node, indent: str = "") -> str:
    ordered = node.attrs.get("class") == "ordered"
    items: list[tuple[str | None, list]] = []
    marker: str | None = None
    current: list = []
    nested: list[str] = []

    def flush():
        nonlocal marker, current, nested
        if marker is not None or current or nested:
            items.append((marker, current, nested))
        marker, current, nested = None, [], []

    for child in node.children:
        if isinstance(child, Node) and child.name == "ldiv":
            flush()
            continue
        if isinstance(child, Node) and child.name == "marker":
            marker = squash(inline(child.children))
            continue
        if isinstance(child, Node) and child.name == "list":
            nested.append(render_list(child, indent + "   "))
            continue
        current.append(child)
    flush()
    lines = []
    for number, (mark, parts, sub) in enumerate(items, 1):
        text = squash(inline(parts))
        if mark and re.fullmatch(r"\d{1,3}[.)]", mark):
            head = mark[:-1] + "."  # the printed number is the Markdown number
        elif mark and mark in BULLETS:
            head = "-"
        elif mark:
            head = f"- {mark}"
        else:
            head = f"{number}." if ordered else "-"
        if text or mark:
            lines.append(f"{indent}{head} {text}".rstrip())
        lines += sub
    return "\n".join(lines)


BULLETS = {"•", "-", "–", "—", "*", "·", "○", "●", "■", "□", "▪", "◦", "‣", "➢", "►", "✓"}


def render_picture(node: Node) -> list[str]:
    label = node.props.get("label") or node.attrs.get("class") or ""
    out = [f"<!-- picture{': ' + label if label else ''} -->"]
    inner: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                inner.append(squash(child))
        elif child.name == "caption":
            out.append(paragraph(inline(child.children)))
        elif child.name in ("tabular", "table"):
            out += render_table(child)
        elif child.name in ("description", "summary"):
            out.append(f"> {child.name}: {squash(inline(child.children))}")
        else:
            text = squash(inline(child.children))
            if text:
                inner.append(text)
    if inner:  # text printed inside the figure (axis labels, boxes), on one line
        out.append("> text in figure: " + " · ".join(inner))
    return out


def render_blocks(children: list) -> list[str]:
    out: list[str] = []
    for child in children:
        if isinstance(child, str):
            if child.strip():
                out.append(paragraph(child))
            continue
        name = child.name
        furniture = name in ("page_header", "page_footer") or child.props.get("layer") == "furniture"
        if furniture:
            text = comment(inline(child.children))
            if text:
                out.append(f"<!-- {name if name in ('page_header', 'page_footer') else 'furniture'}: {text} -->")
        elif name == "heading":
            try:
                level = min(max(int(child.attrs.get("level", "2")), 1), 6)
            except ValueError:
                level = 2
            out.append("#" * level + " " + squash(inline(child.children)))
        elif name in ("text", "caption", "value", "key", "field_item"):
            text = paragraph(inline(child.children))
            if text:
                out.append(text)
        elif name == "footnote":
            text = squash(inline(child.children))
            if text:
                out.append("> " + text)
        elif name == "list":
            text = render_list(child)
            if text:
                out.append(text)
        elif name == "table":
            out += render_table(child)
        elif name == "formula":
            body = raw_text(child).strip()
            if body:
                out.append(f"$$\n{body}\n$$")
        elif name == "code":
            language = re.sub(r"[^a-z0-9+#-]", "", (child.props.get("label") or "").lower())
            body = raw_text(child).strip("\n")
            out.append(f"```{language}\n{body}\n```")
        elif name == "picture":
            out += render_picture(child)
        elif name in VOID:
            continue
        else:  # group, field_region, doclang and anything newer: their blocks in order
            out += render_blocks(child.children)
    return out


def front_matter(meta: dict) -> str:
    lines = ["---"]
    for key, value in meta.items():
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines)


def to_markdown(dclg: str, meta: dict | None = None) -> str:
    body = "\n\n".join(block for block in render_blocks(parse(dclg).children) if block)
    head = front_matter(meta) + "\n\n" if meta else ""
    return head + body + "\n"
