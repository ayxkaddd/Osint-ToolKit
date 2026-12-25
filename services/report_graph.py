"""The graph as a printed report shows it: dark on white, in letters that can be read on paper.

The same tree as on the Graph tab (what was looked up, the records under it, what they exposed),
drawn as rows: one figure per identifier looked up, split where a page ends. Pictures from other
sites are left out, and so is everything known from other investigations.
"""
from html import escape
from typing import Any, Optional

from services.entities import type_label

WIDTH, ROW, BOX = 864, 34, 26
COLUMNS = 4                 # deeper than this is a count on the last box
CHILDREN = 8                # of one node and kind; "and 12 more" says the rest
FIGURE_ROWS = 22            # about a printed page
MAX_ROWS = 220
GAP = 26                    # between columns, where the links are
STYLES = {                  # fill, border, letters
    "searched": ("#6d28d9", "#6d28d9", "#ffffff"),
    "identifier": ("#f5f3ff", "#c4b5fd", "#4c1d95"),
    "breach": ("#fef2f2", "#fca5a5", "#7f1d1d"),
    "card": ("#ffffff", "#d1d5db", "#1f2937"),
    "group": ("#f9fafb", "#e5e7eb", "#4b5563"),
}
LETTER = 6.7                # width of one at 12px, on the safe side


def _cut(text: str, width: float) -> str:
    # letters outside Latin are about as wide, ideographs twice
    room, out = width / LETTER, ""
    for char in text:
        room -= 1.8 if ord(char) > 0x2E80 else 1
        if room < 0:
            return out.rstrip()[:-1] + "…"
        out += char
    return out


def _words(node: dict[str, Any]) -> tuple[str, str, str]:
    """(what the box says, in grey after it, style)"""
    kind = node["kind"]
    if kind == "identifier":
        return str(node.get("display") or node.get("value") or ""), type_label(node.get("type") or ""), \
            "searched" if node.get("searched_by") else "identifier"
    if kind == "card":
        leaked = "password" in (node.get("flags") or [])
        more = "password leaked" if leaked else str(node.get("subtitle") or node.get("date") or "")
        return str(node.get("title") or ""), more, "breach" if node.get("card") == "breach" else "card"
    if kind == "fact":
        return f"Same {str(node.get('name') or '').lower()}", str(node.get("label") or ""), "identifier"
    if kind == "group":
        return f"{node.get('label')}", str(node.get("count") or ""), "group"
    return str(node.get("target") or node.get("summary") or "Lookup"), "", "searched"


def _tree(graph: dict[str, Any]) -> tuple[list[str], dict[str, dict], dict[str, list[str]]]:
    nodes = {n["id"]: n for n in graph["nodes"]}
    children: dict[str, list[str]] = {}
    roots = []
    for node_id, node in nodes.items():
        owner = node.get("home") or node.get("owner")
        if owner in nodes and owner != node_id:
            children.setdefault(owner, []).append(node_id)
        else:
            roots.append(node_id)
    for ids in (roots, *children.values()):
        ids.sort(key=lambda i: (nodes[i]["kind"] == "group", nodes[i].get("rank") or 0))
    return roots, nodes, children


def figures(graph: dict[str, Any]) -> dict[str, Any]:
    """``{"svgs": [...], "left_out": n}``: the drawings, and how many boxes the report hasn't."""
    roots, nodes, children = _tree(graph)
    # one that found nothing is in "Identifiers looked up" already
    roots = [r for r in roots if children.get(r)]
    svgs: list[str] = []
    rows_left, left_out, seen = MAX_ROWS, 0, set()

    def size(node_id: str) -> int:
        if node_id in counted:
            return 0
        counted.add(node_id)
        return 1 + sum(size(c) for c in children.get(node_id, []))

    def branch(node_id: str, depth: int) -> dict[str, Any]:
        seen.add(node_id)
        below = [c for c in children.get(node_id, []) if c not in seen]
        shown: list[dict[str, Any]] = []
        hidden = 0
        if depth + 1 < COLUMNS:
            kept = below[:CHILDREN]
            shown = [branch(c, depth + 1) for c in kept]
            hidden = sum(size(c) for c in below[CHILDREN:])
        else:
            hidden = sum(size(c) for c in below)
        rows = sum(c["rows"] for c in shown) + (1 if hidden and shown else 0)
        return {"node": nodes[node_id], "children": shown, "hidden": hidden, "rows": max(1, rows)}

    for root in roots:
        counted: set = set(seen)
        if rows_left <= 0:
            left_out += size(root)
            continue
        whole = branch(root, 0)
        # a long tree goes on in the next figure, under the same root
        parts: list[list[dict[str, Any]]] = [[]]
        for child in whole["children"]:
            if parts[-1] and sum(c["rows"] for c in parts[-1]) + child["rows"] > FIGURE_ROWS:
                parts.append([])
            parts[-1].append(child)
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            hidden = whole["hidden"] if last else 0
            rows = max(1, sum(c["rows"] for c in part) + (1 if hidden and part else 0))
            rows_left -= rows
            svgs.append(_draw({**whole, "children": part, "hidden": hidden, "rows": rows}, i > 0))
            left_out += hidden
    return {"svgs": svgs, "left_out": left_out}


def _draw(root: dict[str, Any], continued: bool) -> str:
    column = (WIDTH + GAP) / COLUMNS
    box = column - GAP
    links: list[str] = []
    boxes: list[str] = []

    def place(item: dict[str, Any], depth: int, top: float, said: Optional[str] = None) -> float:
        """Draws the box in the middle of its rows; its middle"""
        x, y = depth * column, top + item["rows"] * ROW / 2
        title, more, style = _words(item["node"])
        if said:
            more = said
        elif item["hidden"] and not item["children"]:
            more = f"{more} +{item['hidden']}".strip()
        fill, border, ink = STYLES[style]
        room = box - 16
        name = _cut(title, room if not more else max(room * 0.6, room - len(more) * LETTER - 8))
        rest = _cut(more, room - len(name) * LETTER - 8) if more else ""
        grey = "#ddd6fe" if style == "searched" else "#6b7280"
        boxes.append(
            f'<g><title>{escape(" · ".join(filter(None, (title, more))))}</title>'
            f'<rect x="{x + 0.5:.1f}" y="{y - BOX / 2 + 0.5:.1f}" width="{box - 1:.1f}" height="{BOX - 1}" rx="4" fill="{fill}" stroke="{border}"/>'
            f'<text x="{x + 8:.1f}" y="{y + 4:.1f}" fill="{ink}">{escape(name)}'
            + (f'<tspan dx="8" font-size="11" fill="{grey}">{escape(rest)}</tspan>' if len(rest) > 1 else "") + "</text></g>")
        at, turn, start = top, x + box + GAP / 2, x + box
        for child in item["children"]:
            middle = place(child, depth + 1, at)
            links.append(f"M{start:.1f} {y:.1f}H{turn:.1f}V{middle:.1f}H{(depth + 1) * column:.1f}")
            at += child["rows"] * ROW
        if item["hidden"] and item["children"]:
            middle = at + ROW / 2
            links.append(f"M{start:.1f} {y:.1f}H{turn:.1f}V{middle:.1f}H{(depth + 1) * column:.1f}")
            boxes.append(f'<text x="{(depth + 1) * column + 6:.1f}" y="{middle + 4:.1f}" font-size="11" fill="#6b7280">and {item["hidden"]} more</text>')
        return y

    place(root, 0, 0, "continued" if continued else None)
    height = root["rows"] * ROW
    title = escape(_words(root["node"])[0])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" '
            f'aria-label="What was found from {title}" font-family="ui-sans-serif, system-ui, Arial, sans-serif" font-size="12">'
            f'<path d="{"".join(links)}" fill="none" stroke="#d1d5db"/>{"".join(boxes)}</svg>')
