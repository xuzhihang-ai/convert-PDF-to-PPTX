from typing import List

from rapidocr_onnxruntime import RapidOCR

from ...models import Box, TextElement
from .base import OCRBackend


class LocalOCRBackend(OCRBackend):
    """Local OCR via RapidOCR. No API key needed."""

    name = "local"

    def __init__(self):
        self.engine = RapidOCR()

    def recognize(self, image_path: str, scale: float = 1.0) -> List[TextElement]:
        result, _ = self.engine(image_path)
        elements: List[TextElement] = []
        if not result:
            return elements
        for item in result:
            box, text, score = item[0], item[1], item[2]
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            x0, y0 = min(xs), min(ys)
            w, h = max(xs) - x0, max(ys) - y0
            if not text or w <= 0 or h <= 0:
                continue
            elements.append(
                TextElement(
                    text=str(text),
                    box=Box(x0 / scale, y0 / scale, w / scale, h / scale),
                    confidence=float(score),
                    font_size=max(8.0, h * 0.78),
                    source="rapidocr",
                )
            )
        return elements
