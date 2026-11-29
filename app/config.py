import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    """Tiny .env loader.

    Keeps the project dependency-free. Existing environment variables always
    win, so `VISION_API_KEY=... python -m app.cli ...` still overrides the file.
    """
    env_path = path or (PROJECT_ROOT / ".env")
    if not env_path.exists():
        return
    try:
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        return


@dataclass
class Settings:
    dpi: int = 150
    backend: str = "local"
    include_background: bool = True
    min_text_confidence: float = 0.45
    graphic_min_area: int = 1800
    image_api_url: str = ""
    image_api_key: str = ""

    # Vision enhancement (page understanding + chart data extraction).
    # auto -> enabled when a key is available, off -> never call the network.
    vision_mode: str = "auto"
    vision_base_url: str = "https://www.cnxmai.com"
    vision_api_key: str = ""
    vision_model: str = "gpt-6.2-sol"
    vision_concurrency: int = 3
    vision_cache_dir: str = ".cache/vision"

    # native -> rebuild chart regions as editable PowerPoint charts,
    # image  -> keep them as cropped bitmaps.
    charts_mode: str = "native"

    # auto -> use the PDF text layer when the page has one, OCR otherwise
    # off  -> always OCR
    text_layer_mode: str = "auto"
    text_layer_min_chars: int = 24

    # native -> rebuild ruled tables as editable PowerPoint tables
    # off    -> keep them as pictures
    tables_mode: str = "native"

    @property
    def vision_active(self) -> bool:
        if self.vision_mode == "off":
            return False
        if self.vision_mode == "on":
            return True
        return bool(self.vision_api_key)


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        dpi=int(os.getenv("PDF2PPTX_DPI", "150")),
        backend=os.getenv("PDF2PPTX_OCR_BACKEND", "local"),
        include_background=os.getenv("PDF2PPTX_INCLUDE_BACKGROUND", "1") != "0",
        image_api_url=os.getenv("IMAGE_API_URL", ""),
        image_api_key=os.getenv("IMAGE_API_KEY", ""),
        vision_mode=os.getenv("VISION_MODE", "auto").strip().lower(),
        vision_base_url=os.getenv("VISION_BASE_URL", "https://www.cnxmai.com"),
        vision_api_key=os.getenv("VISION_API_KEY", ""),
        vision_model=os.getenv("VISION_MODEL", "gpt-6.2-sol"),
        vision_concurrency=int(os.getenv("VISION_CONCURRENCY", "3")),
        vision_cache_dir=os.getenv("VISION_CACHE_DIR", ".cache/vision"),
        charts_mode=os.getenv("CHARTS_MODE", "native").strip().lower(),
        text_layer_mode=os.getenv("TEXT_LAYER_MODE", "auto").strip().lower(),
        text_layer_min_chars=int(os.getenv("TEXT_LAYER_MIN_CHARS", "24")),
        tables_mode=os.getenv("TABLES_MODE", "native").strip().lower(),
    )
