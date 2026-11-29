"""Build editable text elements from a PDF text layer.

When the source PDF still carries text (the normal case for a deck exported
from PowerPoint, Keynote or WPS), the text layer is far better than OCR: exact
glyph boxes, exact font size, exact colour and the real font family. OCR stays
as the fallback for scanned pages.
"""

import math
from typing import List, Sequence

from ..models import Box, TextElement
from .fonts import is_bold_font, resolve_font

# Below this many characters a page is treated as scanned. A page that only
# carries a footer or a page number should still go through OCR.
MIN_TEXT_CHARS = 24

# Characters that indicate a broken ToUnicode map rather than real content.
_BAD_CHARS = set("\ufffd\u0000\u0001\u0002\u0003\u0004\u0005")


def text_layer_chars(spans: Sequence[dict]) -> int:
    return sum(len((span.get("text") or "").strip()) for span in spans)


def is_usable_text_layer(spans: Sequence[dict], min_chars: int = MIN_TEXT_CHARS) -> bool:
    """True when the page has enough clean text to skip OCR."""
    if not spans:
        return False
    text = "".join((span.get("text") or "") for span in spans)
    stripped = "".join(text.split())
    if len(stripped) < min_chars:
        return False
    bad = sum(1 for ch in stripped if ch in _BAD_CHARS)
    return bad / max(1, len(stripped)) < 0.05


def _rotation_of(direction: Sequence[float]) -> float:
    try:
        dx, dy = float(direction[0]), float(direction[1])
    except (TypeError, ValueError, IndexError):
        return 0.0
    angle = math.degrees(math.atan2(dy, dx))
    angle = round(angle * 10) / 10
    if abs(angle) < 1.0:
        return 0.0
    return angle % 360.0


def _rgb(color: int):
    value = int(color) & 0xFFFFFF
    return ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)


def _close_color(a, b, tolerance: int = 26) -> bool:
    return sum(abs(a[i] - b[i]) for i in range(3)) <= tolerance


def _should_join(group: dict, span: dict, scale: float) -> bool:
    if span["line"] != group["line"]:
        return False
    if abs(span["size"] - group["size"]) > 0.8:
        return False
    if not _close_color(span["color"], group["color"]):
        return False
    if span["bold"] != group["bold"]:
        return False
    if span["font"] != group["font"]:
        return False
    if abs(span["rotation"] - group["rotation"]) > 2.0:
        return False
    gap = span["x0"] - group["x1"]
    # A big gap means a separate column or a right-aligned tag, not one line.
    return gap <= max(3.0, span["size"] * scale * 0.6)


def spans_to_texts(
    spans: Sequence[dict], scale: float, page_width_px: float
) -> List[TextElement]:
    """Merge PDF spans into line-level text elements in pixel coordinates."""
    groups: List[dict] = []

    for span in spans:
        text = span.get("text") or ""
        if not text.strip():
            continue
        bbox = span.get("bbox") or (0, 0, 0, 0)
        x0, y0, x1, y1 = (float(v) * scale for v in bbox)
        if x1 <= x0 or y1 <= y0:
            continue
        rotation = _rotation_of(span.get("dir", (1, 0)))
        size = float(span.get("size") or 12.0)
        font = resolve_font(span.get("font") or "", text)
        candidate = {
            "text": text,
            "x0": x0,
            "y0": y0,
            "x1": x1,
            "y1": y1,
            "size": size,
            "color": _rgb(span.get("color", 0)),
            "font": font,
            "bold": is_bold_font(span.get("font") or "", int(span.get("flags") or 0)),
            "rotation": rotation,
            "line": span.get("line", 0),
        }

        if groups and _should_join(groups[-1], candidate, scale):
            group = groups[-1]
            group["text"] += text
            group["x0"] = min(group["x0"], x0)
            group["y0"] = min(group["y0"], y0)
            group["x1"] = max(group["x1"], x1)
            group["y1"] = max(group["y1"], y1)
            continue
        groups.append(candidate)

    elements: List[TextElement] = []
    for group in groups:
        # Spans never contain a hard line break, but strip stray ones anyway.
        raw = group["text"].replace("\r", " ").replace("\n", " ").strip()
        if not raw:
            continue

        width = group["x1"] - group["x0"]
        height = group["y1"] - group["y0"]
        x, y = group["x0"], group["y0"]
        rotation = group["rotation"]
        if 45 <= rotation <= 135 or 225 <= rotation <= 315:
            # PyMuPDF reports an axis-aligned box for rotated text. Swap the
            # dimensions and re-centre so rotation about the centre lines up.
            cx = x + width / 2
            cy = y + height / 2
            x, y = cx - height / 2, cy - width / 2
            width, height = height, width

        center = x + width / 2
        if center < page_width_px * 0.38:
            align = "left"
        elif center > page_width_px * 0.62:
            align = "right"
        else:
            align = "center"

        elements.append(
            TextElement(
                text=raw,
                box=Box(x, y, width, height),
                confidence=1.0,
                # Em size in pixels; the builder converts it to points.
                font_size=group["size"] * scale,
                color=group["color"],
                align=align,
                source="text",
                font_name=group["font"],
                bold=group["bold"],
                rotation=rotation,
            )
        )
    return elements
