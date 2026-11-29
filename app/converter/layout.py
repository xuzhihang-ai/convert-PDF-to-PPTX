from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image

from ..config import Settings
from ..models import Box, ImageElement, PageElements, TextElement
from .background import inpaint_text_regions
from .ocr.base import OCRBackend
from .tables import build_tables
from .textlayer import is_usable_text_layer, spans_to_texts


def _ring_pixels(img: Image.Image, box: Box, pad: int = 7) -> np.ndarray | None:
    arr = np.asarray(img.convert("RGB")).astype(np.float32)
    h, w = arr.shape[:2]
    x0 = max(0, int(box.x))
    y0 = max(0, int(box.y))
    x1 = min(w, int(box.x + box.w))
    y1 = min(h, int(box.y + box.h))
    strips = [
        arr[max(0, y0 - pad) : y0, x0:x1],
        arr[y1 : min(h, y1 + pad), x0:x1],
        arr[y0:y1, max(0, x0 - pad) : x0],
        arr[y0:y1, x1 : min(w, x1 + pad)],
    ]
    chunks = [s.reshape(-1, 3) for s in strips if s.size]
    if not chunks:
        return None
    return np.concatenate(chunks, axis=0)


def _estimate_color(img: Image.Image, box: Box) -> Tuple[int, int, int]:
    """Estimate text color from the contrast against the surrounding ring."""
    x0 = max(0, int(box.x))
    y0 = max(0, int(box.y))
    x1 = min(img.width, int(box.x + box.w))
    y1 = min(img.height, int(box.y + box.h))
    if x1 <= x0 or y1 <= y0:
        return (20, 30, 60)
    inner = np.asarray(img.crop((x0, y0, x1, y1)).convert("RGB")).astype(np.float32)
    flat = inner.reshape(-1, 3)
    ring = _ring_pixels(img, box)
    background = np.median(ring if ring is not None else flat, axis=0)
    dist = np.linalg.norm(flat - background, axis=1)
    if float(dist.max()) < 8.0:
        return tuple(int(v) for v in background)
    foreground = flat[dist >= np.percentile(dist, 94)]
    if foreground.shape[0] == 0:
        return tuple(int(v) for v in background)
    return tuple(int(v) for v in np.median(foreground, axis=0))


def _estimate_align(box: Box, page_width: int) -> str:
    center = box.x + box.w / 2
    if center < page_width * 0.38:
        return "left"
    if center > page_width * 0.62:
        return "right"
    return "center"


def _detect_graphic_regions(
    img: Image.Image,
    text_boxes: List[Box],
    work_dir: Path,
    page_index: int,
    min_area: int,
) -> List[ImageElement]:
    """Find large non-text ink regions and crop them as independent pictures."""
    target_w = 360
    ratio = target_w / max(1, img.width)
    small = img.resize((target_w, max(1, int(img.height * ratio))))
    arr = np.asarray(small.convert("RGB")).astype(np.float32)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    sat = arr.max(axis=2) - arr.min(axis=2)
    ink = ((lum < 238) | (sat > 25)).astype(np.uint8)

    cell = 12
    gh, gw = ink.shape[0] // cell, ink.shape[1] // cell
    if gh == 0 or gw == 0:
        return []
    grid = np.zeros((gh, gw), dtype=bool)
    for gy in range(gh):
        for gx in range(gw):
            block = ink[gy * cell : (gy + 1) * cell, gx * cell : (gx + 1) * cell]
            grid[gy, gx] = block.mean() > 0.10

    for box in text_boxes:
        gx0 = int(box.x * ratio // cell)
        gy0 = int(box.y * ratio // cell)
        gx1 = int((box.x + box.w) * ratio // cell) + 1
        gy1 = int((box.y + box.h) * ratio // cell) + 1
        grid[max(0, gy0) : min(gh, gy1), max(0, gx0) : min(gw, gx1)] = False

    visited = np.zeros_like(grid)
    regions: List[Box] = []
    for gy in range(gh):
        for gx in range(gw):
            if not grid[gy, gx] or visited[gy, gx]:
                continue
            stack = [(gy, gx)]
            visited[gy, gx] = True
            cells = []
            while stack:
                cy, cx = stack.pop()
                cells.append((cy, cx))
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ny, nx = cy + dy, cx + dx
                    if (
                        0 <= ny < gh
                        and 0 <= nx < gw
                        and grid[ny, nx]
                        and not visited[ny, nx]
                    ):
                        visited[ny, nx] = True
                        stack.append((ny, nx))
            if len(cells) < 3:
                continue
            xs = [c[1] for c in cells]
            ys = [c[0] for c in cells]
            x0 = min(xs) * cell / ratio
            y0 = min(ys) * cell / ratio
            x1 = (max(xs) + 1) * cell / ratio
            y1 = (max(ys) + 1) * cell / ratio
            box = Box(x0, y0, x1 - x0, y1 - y0)
            if (
                box.area >= min_area
                and box.w < img.width * 0.98
                and box.h < img.height * 0.98
            ):
                regions.append(box)

    images: List[ImageElement] = []
    for idx, box in enumerate(regions):
        crop = img.crop(
            (
                max(0, int(box.x)),
                max(0, int(box.y)),
                min(img.width, int(box.x + box.w)),
                min(img.height, int(box.y + box.h)),
            )
        )
        if crop.width < 2 or crop.height < 2:
            continue
        path = work_dir / f"page-{page_index:03d}-graphic-{idx + 1:02d}.png"
        crop.save(path)
        images.append(ImageElement(image_path=str(path), box=box))
    return images


def _iou(a: Box, b: Box) -> float:
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x + a.w, b.x + b.w)
    y1 = min(a.y + a.h, b.y + b.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    union = a.area + b.area - intersection
    return intersection / union if union > 0 else 0.0


def _dedupe_texts(items: List[TextElement]) -> List[TextElement]:
    """Drop duplicate OCR lines for the same glyphs.

    RapidOCR occasionally returns both a full line and a fragment of it. Keeping
    the higher-confidence box avoids stacked, ghosted text boxes.
    """
    kept: List[TextElement] = []
    for item in sorted(items, key=lambda t: t.confidence, reverse=True):
        text = "".join(item.text.split())
        duplicate = False
        for other in kept:
            other_text = "".join(other.text.split())
            if _iou(item.box, other.box) < 0.6:
                continue
            if text and (text in other_text or other_text in text):
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
    return kept


def analyze_page(
    page_info: dict, backend: OCRBackend, settings: Settings, work_dir: Path
) -> PageElements:
    """Extract text and graphics from one rendered page.

    Pages that still carry a PDF text layer skip OCR entirely: the span boxes,
    font sizes and colours are exact, which also makes the background cleanup
    cleaner.
    """
    img = Image.open(page_info["path"]).convert("RGB")
    scale = 1.0
    if page_info.get("pdf_width"):
        scale = img.width / float(page_info["pdf_width"])

    spans = page_info.get("spans") or []
    text_source = "ocr"
    if settings.text_layer_mode != "off" and is_usable_text_layer(
        spans, settings.text_layer_min_chars
    ):
        texts = spans_to_texts(spans, scale, img.width)
        raw_boxes = [text.box for text in texts]
        text_source = "text"
    else:
        texts = []
        raw_texts = backend.recognize(page_info["path"])
        for item in raw_texts:
            if item.confidence < settings.min_text_confidence or not item.text.strip():
                continue
            item.color = _estimate_color(img, item.box)
            item.align = _estimate_align(item.box, img.width)
            texts.append(item)
        texts = _dedupe_texts(texts)
        raw_boxes = [item.box for item in raw_texts]

    background_path = page_info["path"]
    background_img = img
    if settings.include_background:
        clean_path = work_dir / f"page-{page_info['index']:03d}-clean.png"
        background_path = inpaint_text_regions(
            page_info["path"], raw_boxes, str(clean_path)
        )
        background_img = Image.open(background_path).convert("RGB")

    images = _detect_graphic_regions(
        background_img,
        # Use every detected text box, including duplicates dropped above:
        # otherwise the text pixels of a dropped box get cropped as a picture
        # and ghost underneath the surviving text box.
        raw_boxes,
        work_dir,
        page_info["index"],
        settings.graphic_min_area,
    )
    page = PageElements(
        index=page_info["index"],
        width=img.width,
        height=img.height,
        image_path=background_path,
        source_image_path=page_info["path"],
        texts=texts,
        images=images,
        text_source=text_source,
    )
    page.tables = build_tables(
        page,
        page_info.get("tables") or [],
        scale,
        enabled=settings.tables_mode == "native",
    )
    return page
