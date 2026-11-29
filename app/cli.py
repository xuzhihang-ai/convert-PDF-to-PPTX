import argparse

from .config import load_settings
from .converter.pipeline import convert_pdf


def main() -> None:
    parser = argparse.ArgumentParser(prog="pdf2pptx")
    sub = parser.add_subparsers(dest="cmd", required=True)

    cv = sub.add_parser("convert", help="Convert a PDF to editable PPTX")
    cv.add_argument("input", help="Path to source PDF")
    cv.add_argument("-o", "--output", default="output/converted.pptx")
    cv.add_argument("--dpi", type=int, default=150)
    cv.add_argument("--backend", choices=["local", "cloud"], default="local")
    cv.add_argument(
        "--no-background",
        action="store_true",
        help="Do not keep the full-page image as background",
    )
    cv.add_argument(
        "--enhance",
        choices=["auto", "on", "off"],
        default="auto",
        help="Vision enhancement: auto (use it when a key exists), on, off",
    )
    cv.add_argument(
        "--vision-model",
        default=None,
        help="Override the vision model, e.g. gpt-6.2-sol",
    )
    cv.add_argument(
        "--charts",
        choices=["native", "image"],
        default="native",
        help="native: rebuild charts as editable PowerPoint charts; image: keep bitmaps",
    )
    cv.add_argument(
        "--tables",
        choices=["native", "off"],
        default="native",
        help="native: rebuild ruled tables as editable PowerPoint tables; off: keep bitmaps",
    )
    cv.add_argument(
        "--text-layer",
        choices=["auto", "off"],
        default="auto",
        help="auto: read the PDF text layer when present (exact metrics), off: always OCR",
    )
    cv.add_argument(
        "--no-vision-cache",
        action="store_true",
        help="Ignore cached vision results and call the API again",
    )

    args = parser.parse_args()
    settings = load_settings()
    settings.dpi = args.dpi
    settings.backend = args.backend
    settings.include_background = not args.no_background
    settings.vision_mode = args.enhance
    settings.charts_mode = args.charts
    settings.tables_mode = args.tables
    settings.text_layer_mode = args.text_layer
    if args.vision_model:
        settings.vision_model = args.vision_model
    if args.no_vision_cache:
        settings.vision_cache_dir = ""

    result = convert_pdf(args.input, args.output, settings)

    # Count objects from the written file, not from the intermediate model:
    # text inside chart regions is deliberately dropped, so the two differ.
    from pptx import Presentation

    prs = Presentation(result.pptx_path)
    written_texts = sum(
        1
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame and shape.text_frame.text.strip()
    )
    written_pics = sum(
        1 for slide in prs.slides for shape in slide.shapes if shape.shape_type == 13
    )
    written_charts = sum(
        1 for slide in prs.slides for shape in slide.shapes if getattr(shape, "has_chart", False)
    )
    written_tables = sum(
        1 for slide in prs.slides for shape in slide.shapes if getattr(shape, "has_table", False)
    )

    print(f"Converted {len(result.pages)} pages -> {result.pptx_path}")
    print(
        f"Objects in file: {written_texts} text boxes, {written_pics} pictures, "
        f"{written_charts} native charts, {written_tables} native tables"
    )
    print(
        "Text source: "
        f"{result.stats.get('text_pages', 0)} pages from PDF text layer, "
        f"{result.stats.get('ocr_pages', 0)} pages OCR"
    )
    if settings.vision_active:
        print(
            "Vision: "
            f"{result.stats.get('roles', 0)} roles, "
            f"{result.stats.get('fixes', 0)} OCR fixes, "
            f"{result.stats.get('charts', 0)} charts"
        )
    else:
        print("Vision: off (local heuristics only)")
    if result.warnings:
        print("Warnings:")
        for warning in result.warnings:
            print(" -", warning)


if __name__ == "__main__":
    main()
