import tempfile
from pathlib import Path

from ..config import PROJECT_ROOT, Settings, load_settings
from ..models import ConversionResult, PageElements
from .background import erase_regions
from .builders.pptx_builder import build_pptx
from .layout import analyze_page
from .ocr import get_backend
from .render import render_pdf
from .vision import VisionClient, VisionError, enhance_pages


def _resolve_cache_dir(raw: str) -> str:
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return str(path)


def convert_pdf(
    pdf_path: str,
    output_path: str,
    settings: Settings | None = None,
    backend=None,
    vision_client: VisionClient | None = None,
) -> ConversionResult:
    """Convert one PDF into an editable PPTX.

    Local OCR always provides the coordinates. When a vision model is
    configured it additionally labels text roles, fixes OCR slips and rebuilds
    chart regions as native PowerPoint charts.
    """
    settings = settings or load_settings()
    backend = backend or get_backend(settings.backend, settings)
    warnings: list[str] = []
    stats = {"roles": 0, "fixes": 0, "charts": 0, "tables": 0}

    with tempfile.TemporaryDirectory(prefix="pdf2pptx-") as td:
        work_dir = Path(td)
        pages_meta = render_pdf(pdf_path, str(work_dir), settings.dpi)
        pages: list[PageElements] = []
        for meta in pages_meta:
            try:
                pages.append(analyze_page(meta, backend, settings, work_dir))
            except Exception as exc:  # keep going, report later
                warnings.append(f"page {meta['index']}: {exc}")

        if not pages:
            raise RuntimeError("All pages failed analysis: " + "; ".join(warnings))

        if settings.vision_active:
            try:
                client = vision_client or VisionClient(
                    api_key=settings.vision_api_key,
                    base_url=settings.vision_base_url,
                    model=settings.vision_model,
                )
                vision_warnings, stats = enhance_pages(
                    pages,
                    client,
                    cache_dir=_resolve_cache_dir(settings.vision_cache_dir),
                    concurrency=settings.vision_concurrency,
                )
                warnings.extend(vision_warnings)
            except VisionError as exc:
                warnings.append(f"vision disabled: {exc}")
            except Exception as exc:
                warnings.append(f"vision failed: {type(exc).__name__}: {exc}")

        # Native charts/tables replace their bitmap counterparts, so the
        # original pixels must be painted out of the background first.
        for page in pages:
            erase_boxes = []
            if settings.charts_mode == "native":
                erase_boxes += [chart.box for chart in page.charts]
            if settings.tables_mode == "native":
                erase_boxes += [table.box for table in page.tables]
            if not erase_boxes:
                continue
            cleaned = work_dir / f"page-{page.index:03d}-nographic.png"
            try:
                erase_regions(page.image_path, erase_boxes, str(cleaned))
                page.image_path = str(cleaned)
            except Exception as exc:
                warnings.append(f"page {page.index}: region erase failed: {exc}")

        stats["tables"] = sum(len(page.tables) for page in pages)
        if settings.tables_mode != "native":
            stats["tables"] = 0
        stats["text_pages"] = sum(1 for page in pages if page.text_source == "text")
        stats["ocr_pages"] = len(pages) - stats["text_pages"]

        pptx_path = build_pptx(
            pages,
            output_path,
            include_background=settings.include_background,
            charts_mode=settings.charts_mode,
            tables_mode=settings.tables_mode,
        )

    return ConversionResult(
        pages=pages, pptx_path=pptx_path, warnings=warnings, stats=stats
    )
