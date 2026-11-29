import base64
import json
import urllib.request
from typing import List

from ...models import Box, TextElement
from .base import OCRBackend


class CloudOCRBackend(OCRBackend):
    """Placeholder for HR-provided image API.

    Contract:
      POST {image_api_url}
      headers: Authorization: Bearer <key>, Content-Type: application/json
      body: {"image": "<base64 png>", "language": "ch"}
      response: {"results": [{"box": [x1,y1,x2,y2], "text": "...", "score": 0.9}]}
    """

    name = "cloud"

    def __init__(self, url: str, key: str):
        if not url or not key:
            raise RuntimeError(
                "Cloud OCR requires IMAGE_API_URL and IMAGE_API_KEY. "
                "Ask HR for the key, then set both environment variables."
            )
        self.url = url
        self.key = key

    def recognize(self, image_path: str, scale: float = 1.0) -> List[TextElement]:
        with open(image_path, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode("ascii")
        payload = {"image": image_b64, "language": "ch"}
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        elements: List[TextElement] = []
        for item in data.get("results", []):
            x1, y1, x2, y2 = item["box"]
            text = item.get("text", "")
            if not text:
                continue
            elements.append(
                TextElement(
                    text=str(text),
                    box=Box(
                        float(x1) / scale,
                        float(y1) / scale,
                        (float(x2) - float(x1)) / scale,
                        (float(y2) - float(y1)) / scale,
                    ),
                    confidence=float(item.get("score", 1.0)),
                    font_size=max(8.0, (float(y2) - float(y1)) * 0.78 / scale),
                    source="cloud",
                )
            )
        return elements
