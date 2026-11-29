from .base import OCRBackend
from .local import LocalOCRBackend
from .cloud import CloudOCRBackend


def get_backend(name: str, settings=None) -> OCRBackend:
    """Factory for OCR backends. Use 'local' or 'cloud'."""
    if name == "local":
        return LocalOCRBackend()
    if name == "cloud":
        settings = settings or __import__(
            "app.config", fromlist=["load_settings"]
        ).load_settings()
        return CloudOCRBackend(settings.image_api_url, settings.image_api_key)
    raise ValueError(f"Unknown OCR backend: {name}")
