from abc import ABC, abstractmethod
from typing import List

from ...models import TextElement


class OCRBackend(ABC):
    """Abstract OCR backend. Coordinates returned are in rendered-image pixels."""

    name = "base"

    @abstractmethod
    def recognize(self, image_path: str, scale: float = 1.0) -> List[TextElement]:
        raise NotImplementedError
