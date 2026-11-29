from pathlib import Path
from typing import List

import cv2
import numpy as np

from ..models import Box


def _imread(path: str) -> np.ndarray:
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Cannot read image: {path}")
    return img


def _imwrite(path: str, img: np.ndarray) -> None:
    ext = Path(path).suffix or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        raise ValueError(f"Cannot encode image: {path}")
    buf.tofile(path)


def _ring_pixels(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, pad: int = 7):
    h, w = img.shape[:2]
    strips = []
    top = img[max(0, y0 - pad) : y0, x0:x1]
    bottom = img[y1 : min(h, y1 + pad), x0:x1]
    left = img[y0:y1, max(0, x0 - pad) : x0]
    right = img[y0:y1, x1 : min(w, x1 + pad)]
    for strip in (top, bottom, left, right):
        if strip.size:
            strips.append(strip.reshape(-1, 3))
    if not strips:
        return None
    return np.concatenate(strips, axis=0)


def inpaint_text_regions(
    image_path: str, boxes: List[Box], out_path: str, radius: int = 3
) -> str:
    """Remove original text pixels from the page image used as slide background.

    For near-uniform backgrounds (white pages, solid color blocks) the region is
    filled with the surrounding color; busy areas fall back to OpenCV inpainting.
    This avoids both double text and gray inpainting smudges.
    """
    img = _imread(image_path)
    inpaint_mask = np.zeros(img.shape[:2], dtype=np.uint8)

    for box in boxes:
        x0 = max(0, int(box.x) - 4)
        y0 = max(0, int(box.y) - 4)
        x1 = min(img.shape[1], int(box.x + box.w) + 4)
        y1 = min(img.shape[0], int(box.y + box.h) + 4)
        if x1 <= x0 or y1 <= y0:
            continue

        ring = _ring_pixels(img, x0, y0, x1, y1)
        if ring is not None:
            ring_float = ring.astype(np.float32)
            # Ignore saturated decoration (colored rules, icons) when judging
            # the background: a thin colored line would otherwise make the
            # ring look "busy" and force a smudgy inpaint on a flat page.
            saturation = ring_float.max(axis=1) - ring_float.min(axis=1)
            neutral = ring_float[saturation < 45]
            sample = neutral if neutral.shape[0] >= 12 else ring_float
            ring_lum = 0.299 * sample[:, 0] + 0.587 * sample[:, 1] + 0.114 * sample[:, 2]
            bg_lum = float(np.median(ring_lum))
            # Flat light backgrounds can be filled cleanly. Dark/gradient
            # backgrounds use inpainting so the fill does not leave a patch.
            if bg_lum > 150 and float(np.std(ring_lum)) < 10.0:
                color = np.median(sample, axis=0).astype(np.uint8)
                cv2.rectangle(img, (x0, y0), (x1, y1), color.tolist(), -1)
                continue

        cv2.rectangle(inpaint_mask, (x0, y0), (x1, y1), 255, -1)

    if inpaint_mask.any():
        kernel = np.ones((3, 3), np.uint8)
        inpaint_mask = cv2.dilate(inpaint_mask, kernel, iterations=1)
        img = cv2.inpaint(img, inpaint_mask, radius, cv2.INPAINT_TELEA)

    _imwrite(out_path, img)
    return out_path


def erase_regions(
    image_path: str, boxes: List[Box], out_path: str, pad: int = 2, band: int = 10
) -> str:
    """Paint over rectangular regions with the surrounding background color.

    Used before pasting a native chart: the bitmap chart underneath would
    otherwise show through and produce doubled axes and bars. Each row is
    interpolated between the pixels just outside the region, so vertical
    gradients survive.
    """
    img = _imread(image_path)
    height, width = img.shape[:2]

    for box in boxes:
        x0 = max(0, int(box.x) - pad)
        y0 = max(0, int(box.y) - pad)
        x1 = min(width, int(box.x + box.w) + pad)
        y1 = min(height, int(box.y + box.h) + pad)
        if x1 <= x0 or y1 <= y0:
            continue

        span = x1 - x0
        for y in range(y0, y1):
            left = img[y, max(0, x0 - band) : x0]
            right = img[y, x1 : min(width, x1 + band)]
            left_color = np.median(left, axis=0) if left.size else None
            right_color = np.median(right, axis=0) if right.size else None

            if left_color is None and right_color is None:
                reference = img[max(0, y0 - 1), x0:x1]
                if reference.size:
                    img[y, x0:x1] = np.median(reference, axis=0).astype(np.uint8)
                continue
            if left_color is None:
                left_color = right_color
            if right_color is None:
                right_color = left_color

            if span == 1:
                img[y, x0:x1] = left_color.astype(np.uint8)
                continue
            mix = np.linspace(0.0, 1.0, span).reshape(-1, 1)
            img[y, x0:x1] = (left_color * (1 - mix) + right_color * mix).astype(
                np.uint8
            )

    _imwrite(out_path, img)
    return out_path
