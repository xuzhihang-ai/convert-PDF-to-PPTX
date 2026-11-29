from pathlib import Path
from typing import Dict, List

import pymupdf


def _extract_spans(page) -> List[Dict]:
    """Flatten the PDF text layer into per-span records in PDF points."""
    spans: List[Dict] = []
    try:
        raw = page.get_text("dict")
    except Exception:
        return spans

    line_id = 0
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            direction = line.get("dir", (1.0, 0.0))
            for span in line.get("spans", []):
                text = span.get("text") or ""
                if not text.strip():
                    line_id += 1
                    continue
                spans.append(
                    {
                        "text": text,
                        "bbox": tuple(span.get("bbox") or (0, 0, 0, 0)),
                        "size": float(span.get("size") or 12.0),
                        "color": int(span.get("color") or 0),
                        "font": span.get("font") or "",
                        "flags": int(span.get("flags") or 0),
                        "dir": tuple(direction),
                        "line": line_id,
                    }
                )
            line_id += 1
    return spans


def _cell_box(cell):
    """Accept either a bbox tuple or a Cell object."""
    bbox = getattr(cell, "bbox", cell)
    try:
        return tuple(float(v) for v in bbox)
    except (TypeError, ValueError):
        return None


def _extract_tables(page) -> List[Dict]:
    """Read native tables with PyMuPDF's table finder (text-layer pages only)."""
    finder = None
    try:
        finder = page.find_tables()
    except Exception:
        return []

    tables: List[Dict] = []
    for table in getattr(finder, "tables", []) or []:
        try:
            data = table.extract()
        except Exception:
            continue
        if not data:
            continue

        rows = [
            [
                "" if cell is None else " ".join(str(cell).split())
                for cell in row
            ]
            for row in data
        ]
        rows = [row for row in rows if any(cell for cell in row)]
        if len(rows) < 2:
            continue
        col_count = max(len(row) for row in rows)
        if col_count < 2:
            continue
        rows = [row + [""] * (col_count - len(row)) for row in rows]

        bbox = _cell_box(table)
        if bbox is None:
            continue

        row_ratios: List[float] = []
        col_ratios: List[float] = []
        try:
            row_boxes = [_cell_box(row) for row in table.rows]
            row_boxes = [b for b in row_boxes if b]
            if len(row_boxes) == len(rows):
                heights = [max(1.0, b[3] - b[1]) for b in row_boxes]
                total = sum(heights)
                row_ratios = [h / total for h in heights]
        except Exception:
            row_ratios = []
        try:
            first = table.rows[0]
            widths = []
            for cell in first.cells:
                box = _cell_box(cell)
                if box:
                    widths.append(max(1.0, box[2] - box[0]))
            if len(widths) == col_count and sum(widths) > 0:
                total = sum(widths)
                col_ratios = [w / total for w in widths]
        except Exception:
            col_ratios = []

        tables.append(
            {
                "bbox": bbox,
                "rows": rows,
                "row_ratios": row_ratios,
                "col_ratios": col_ratios,
            }
        )
    return tables


def render_pdf(pdf_path: str, out_dir: str, dpi: int = 150) -> List[Dict]:
    """Render every PDF page and collect its text layer / tables.

    Returns one metadata dict per page:
    ``index``, ``path``, ``width``, ``height``, ``pdf_width``, ``pdf_height``,
    ``spans`` and ``tables``.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    pages: List[Dict] = []
    try:
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            path = out / f"page-{i + 1:03d}.png"
            pix.save(str(path))
            pages.append(
                {
                    "index": i + 1,
                    "path": str(path),
                    "width": pix.width,
                    "height": pix.height,
                    "pdf_width": float(page.rect.width),
                    "pdf_height": float(page.rect.height),
                    "spans": _extract_spans(page),
                    "tables": _extract_tables(page),
                }
            )
    finally:
        doc.close()
    return pages
