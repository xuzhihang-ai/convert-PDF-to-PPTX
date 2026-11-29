"""Detect tables and rebuild them as native PowerPoint tables.

Two paths:

* text-layer PDF  -> PyMuPDF's table finder already returns the cell grid and
  the cell text, which is exact.
* scanned page    -> find the ruling lines with morphology, derive row/column
  boundaries from them, then pour the recognised text lines into the cells.

Both paths end in :class:`TableElement`, which the PPTX builder writes with
``add_table`` so the result is editable in PowerPoint and WPS.
"""

import re
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image

from ..models import Box, PageElements, TableElement, TextElement

MIN_COL_WIDTH_PX = 12
MIN_ROW_HEIGHT_PX = 10


def _read_bgr(path: str) -> np.ndarray:
    return cv2.imread(path, cv2.IMREAD_COLOR)


def _median_color(pixels: np.ndarray) -> Tuple[int, int, int]:
    return tuple(int(v) for v in np.median(pixels.reshape(-1, 3), axis=0))


def _palette(
    image_path: str, box: Box
) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
    """Return (text color, border color) sampled around a table region."""
    fallback = ((34, 42, 58), (186, 196, 210))
    try:
        img = Image.open(image_path).convert("RGB")
        x0 = max(0, int(box.x))
        y0 = max(0, int(box.y))
        x1 = min(img.width, int(box.x + box.w))
        y1 = min(img.height, int(box.y + box.h))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return fallback
        crop = np.asarray(img.crop((x0, y0, x1, y1))).astype(np.int16)
    except Exception:
        return fallback

    flat = crop.reshape(-1, 3)
    background = np.median(flat, axis=0)
    lum = 0.299 * flat[:, 0] + 0.587 * flat[:, 1] + 0.114 * flat[:, 2]
    bg_lum = 0.299 * background[0] + 0.587 * background[1] + 0.114 * background[2]

    # Pick glyph pixels, not grid lines: a table has far more rule pixels than
    # text pixels, so a plain percentile lands on the light grey borders.
    if bg_lum > 140:
        ink = flat[lum <= bg_lum * 0.55]
        if ink.shape[0] < 3:
            ink = flat[lum <= np.percentile(lum, 3)]
        text_color = _median_color(ink) if ink.shape[0] else (32, 40, 54)
    else:
        ink = flat[lum >= bg_lum + (255 - bg_lum) * 0.45]
        if ink.shape[0] < 3:
            ink = flat[lum >= np.percentile(lum, 97)]
        text_color = _median_color(ink) if ink.shape[0] else (240, 244, 250)

    # Borders are a muted version of the text colour blended into the page.
    border = tuple(
        int(0.25 * t + 0.75 * b) for t, b in zip(text_color, background)
    )
    return text_color, border


def _text_size(text: TextElement) -> float:
    """Approximate em size in pixels for both OCR and text-layer elements."""
    if text.source == "text" and text.font_size:
        return text.font_size
    return text.box.h * 0.70


def _clean_cell(value: str) -> str:
    """Undo OCR spacing inside numbers ("1 08%" -> "108%")."""
    cleaned = re.sub(r"(?<=\d)\s+(?=\d)", "", value)
    cleaned = re.sub(r"(?<=[+\-])\s+(?=\d)", "", cleaned)
    cleaned = re.sub(r"\s+(?=[%％])", "", cleaned)
    return cleaned.strip()


def _text_center_inside(text: TextElement, box: Box) -> bool:
    cx = text.box.x + text.box.w / 2
    cy = text.box.y + text.box.h / 2
    return box.x <= cx <= box.x + box.w and box.y <= cy <= box.y + box.h


def _cell_texts(page: PageElements, box: Box, rows: int, cols: int) -> List[List[str]]:
    """Pour recognised text lines into a grid of empty cells."""
    cells: List[List[List[TextElement]]] = [
        [[] for _ in range(cols)] for _ in range(rows)
    ]
    col_w = box.w / cols
    row_h = box.h / rows
    for text in page.texts:
        if not _text_center_inside(text, box):
            continue
        cx = text.box.x + text.box.w / 2 - box.x
        cy = text.box.y + text.box.h / 2 - box.y
        col = min(cols - 1, max(0, int(cx // col_w)))
        row = min(rows - 1, max(0, int(cy // row_h)))
        cells[row][col].append(text)

    out: List[List[str]] = []
    for row in cells:
        line = []
        for cell in row:
            ordered = sorted(cell, key=lambda t: (round(t.box.y, 1), t.box.x))
            values = [_clean_cell(t.text) for t in ordered if t.text.strip()]
            line.append("\n".join(value for value in values if value))
        out.append(line)
    return out


def _table_font_size(page: PageElements, box: Box, rows: int) -> float:
    sizes = [
        _text_size(text)
        for text in page.texts
        if _text_center_inside(text, box)
    ]
    if not sizes:
        return 9.0
    sizes.sort()
    em = sizes[len(sizes) // 2]
    # Em size is in page pixels, so it must not be capped here (the cap would
    # depend on DPI); the PPTX builder clamps in points.
    return max(4.0, em)


def _header_fill(
    image_path: str, box: Box, header_ratio: float
) -> Optional[Tuple[int, int, int]]:
    """Detect a tinted header band so it survives the background cleanup."""
    try:
        img = Image.open(image_path).convert("RGB")
        x0 = max(0, int(box.x))
        x1 = min(img.width, int(box.x + box.w))
        y0 = max(0, int(box.y))
        y1 = min(img.height, int(box.y + box.h * header_ratio))
        band = np.asarray(img.crop((x0, y0, x1, y1))).reshape(-1, 3).astype(np.int16)
        body_y0 = int(box.y + box.h * header_ratio)
        body = np.asarray(
            img.crop((x0, body_y0, x1, min(img.height, int(box.y + box.h))))
        ).reshape(-1, 3).astype(np.int16)
    except Exception:
        return None
    if band.shape[0] < 20 or body.shape[0] < 20:
        return None
    band_color = np.median(band, axis=0)
    body_color = np.median(body, axis=0)
    if float(np.abs(band_color - body_color).sum()) < 10.0:
        return None
    return tuple(int(v) for v in band_color)


def tables_from_pdf_meta(
    raw_tables: Sequence[dict], scale: float, page: PageElements
) -> List[TableElement]:
    """Convert PyMuPDF table records into TableElement objects."""
    tables: List[TableElement] = []
    page_area = page.width * page.height
    for raw in raw_tables:
        box = raw.get("bbox")
        if not box:
            continue
        x0, y0, x1, y1 = (float(v) * scale for v in box)
        width, height = x1 - x0, y1 - y0
        if width < 20 or height < 20:
            continue
        element_box = Box(x0, y0, width, height)
        if element_box.area > page_area * 0.94:
            continue
        rows = raw.get("rows") or []
        if len(rows) < 2:
            continue
        cols = max(len(row) for row in rows)
        if cols < 2:
            continue
        cells = [list(row) + [""] * (cols - len(row)) for row in rows]
        if sum(1 for row in cells for cell in row if cell) < 4:
            continue

        col_ratios = raw.get("col_ratios") or []
        row_ratios = raw.get("row_ratios") or []
        if len(col_ratios) != cols:
            col_ratios = [1.0 / cols] * cols
        if len(row_ratios) != len(cells):
            row_ratios = [1.0 / len(cells)] * len(cells)

        source = page.source_image_path or page.image_path
        text_color, border = _palette(source, element_box)
        tables.append(
            TableElement(
                box=element_box,
                rows=cells,
                col_ratios=col_ratios,
                row_ratios=row_ratios,
                font_size=_table_font_size(page, element_box, len(cells)),
                text_color=text_color,
                border_color=border,
                header_fill=_header_fill(source, element_box, row_ratios[0]),
            )
        )
    return tables


def _dilate(mask: np.ndarray, kh: int, kv: int):
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kh, kv))
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)


def _runs(values: np.ndarray, gap: int = 2) -> List[int]:
    """Collapse adjacent indices into the centre of each run."""
    if values.size == 0:
        return []
    centres: List[int] = []
    start = prev = int(values[0])
    for value in values[1:]:
        value = int(value)
        if value - prev <= gap:
            prev = value
            continue
        centres.append((start + prev) // 2)
        start = prev = value
    centres.append((start + prev) // 2)
    return centres


def _boundaries(mask: np.ndarray, axis: int, coverage: float = 0.45) -> List[int]:
    """Row (axis=0) or column (axis=1) positions covered by ruler lines."""
    if mask.size == 0:
        return []
    total = mask.shape[1] if axis == 0 else mask.shape[0]
    if total == 0:
        return []
    score = mask.sum(axis=1 if axis == 0 else 0) / 255.0 / total
    return _runs(np.where(score >= coverage)[0])


def detect_grid_tables(page: PageElements) -> List[TableElement]:
    """Find ruled tables on an image-only page."""
    source = page.source_image_path or page.image_path
    img = _read_bgr(source)
    if img is None:
        return []

    height, width = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Blur first: JPEG ringing around text and rules is amplified by adaptive
    # thresholding and turns into long horizontal noise runs.
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    if float(np.median(gray)) > 120:
        inverted = cv2.bitwise_not(gray)
        binary = cv2.adaptiveThreshold(
            inverted, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 25, -6
        )
    else:
        # Dark page: bright rules are the ink.
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 25, -6
        )

    kh = max(18, width // 45)
    kv = max(18, height // 45)
    horizontal = _dilate(binary, kh, 1)
    vertical = _dilate(binary, 1, kv)
    grid = cv2.bitwise_or(horizontal, vertical)
    grid = cv2.dilate(grid, np.ones((3, 3), np.uint8), iterations=1)

    count, _, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    page_area = float(width * height)
    found: List[TableElement] = []

    for label in range(1, count):
        x, y, w, h, area = stats[label]
        if area < page_area * 0.004:
            continue
        if w < width * 0.12 or h < height * 0.05:
            continue
        if w > width * 0.96 and h > height * 0.9:
            continue

        sub_h = horizontal[y : y + h, x : x + w]
        sub_v = vertical[y : y + h, x : x + w]
        ys = _boundaries(sub_h, 0)
        xs = _boundaries(sub_v, 1)
        if len(ys) < 3 or len(xs) < 3:
            continue
        if any(b - a < MIN_ROW_HEIGHT_PX for a, b in zip(ys, ys[1:])):
            continue
        if any(b - a < MIN_COL_WIDTH_PX for a, b in zip(xs, xs[1:])):
            continue

        box = Box(float(x), float(y), float(w), float(h))
        rows, cols = len(ys) - 1, len(xs) - 1
        if rows * cols < 4:
            continue

        cells = _cell_texts(page, box, rows, cols)
        filled = sum(1 for row in cells for cell in row if cell)
        if filled < 2 or filled / (rows * cols) < 0.25:
            continue

        col_ratios = [(b - a) / max(1.0, xs[-1] - xs[0]) for a, b in zip(xs, xs[1:])]
        row_ratios = [(b - a) / max(1.0, ys[-1] - ys[0]) for a, b in zip(ys, ys[1:])]
        text_color, border = _palette(source, box)
        found.append(
            TableElement(
                box=box,
                rows=cells,
                col_ratios=col_ratios,
                row_ratios=row_ratios,
                font_size=_table_font_size(page, box, rows),
                text_color=text_color,
                border_color=border,
                header_fill=_header_fill(source, box, row_ratios[0]),
            )
        )

    # Drop tables nested in a larger one (frame + inner grid double detection).
    found.sort(key=lambda t: t.box.area, reverse=True)
    kept: List[TableElement] = []
    for table in found:
        if any(table.box.contains(other.box, 0.2) for other in kept):
            continue
        kept.append(table)
    return kept


def build_tables(
    page: PageElements,
    raw_tables: Sequence[dict],
    scale: float,
    enabled: bool = True,
) -> List[TableElement]:
    """Pick the best available table path for one page."""
    if not enabled:
        return []
    tables = tables_from_pdf_meta(raw_tables, scale, page) if raw_tables else []
    if not tables:
        tables = detect_grid_tables(page)
    for table in tables:
        for image in page.images:
            overlap = _overlap(image.box, table.box)
            if overlap >= 0.3:
                image.converted_to_table = True
    return tables


def _overlap(a: Box, b: Box) -> float:
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x + a.w, b.x + b.w)
    y1 = min(a.y + a.h, b.y + b.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    smaller = min(a.area, b.area) or 1.0
    return intersection / smaller


def text_belongs_to_table(text: TextElement, tables: Sequence[TableElement]) -> bool:
    """Text poured into a native table must not also be a loose text box."""
    for table in tables:
        if table.box.contains(text.box, 0.25):
            return True
        if _overlap(text.box, table.box) >= 0.7:
            return True
    return False
