"""Generate local fixtures for the text-layer and table paths.

Run:  python tests/make_fixtures.py

Creates:
  tests/fixtures/text_layer.pdf    vector text + a ruled table
  tests/fixtures/scanned_table.pdf the same page rasterised, i.e. no text layer
"""

from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
OUT = HERE / "fixtures"

PAGE_W, PAGE_H = 960, 540
TABLE_X = 60
TABLE_Y = 170
COL_W = [190, 150, 150, 110]
ROW_H = [42, 46, 46, 46, 46]

HEADERS = ["区域", "收入（万元）", "同比", "达成率"]
ROWS = [
    ["华东", "1,280", "+18%", "108%"],
    ["华南", "960", "+11%", "96%"],
    ["华北", "845", "+6%", "91%"],
    ["西部", "520", "-3%", "84%"],
]


def _draw_table(page) -> None:
    total_w = sum(COL_W)
    total_h = sum(ROW_H)
    page.draw_rect(
        pymupdf.Rect(TABLE_X, TABLE_Y, TABLE_X + total_w, TABLE_Y + total_h),
        color=(0.25, 0.31, 0.40),
        width=1.0,
    )
    y = TABLE_Y
    for index, height in enumerate(ROW_H):
        if index:
            page.draw_line(
                pymupdf.Point(TABLE_X, y),
                pymupdf.Point(TABLE_X + total_w, y),
                color=(0.72, 0.76, 0.82),
                width=0.8,
            )
        y += height
    x = TABLE_X
    for width in COL_W[:-1]:
        x += width
        page.draw_line(
            pymupdf.Point(x, TABLE_Y),
            pymupdf.Point(x, TABLE_Y + total_h),
            color=(0.72, 0.76, 0.82),
            width=0.8,
        )

    # Header band
    page.draw_rect(
        pymupdf.Rect(TABLE_X, TABLE_Y, TABLE_X + total_w, TABLE_Y + ROW_H[0]),
        color=None,
        fill=(0.93, 0.96, 0.99),
    )

    y = TABLE_Y
    for row_index, values in enumerate([HEADERS] + ROWS):
        x = TABLE_X
        for col_index, value in enumerate(values):
            page.insert_text(
                (x + 14, y + ROW_H[row_index] * 0.66),
                value,
                fontname="china-s",
                fontsize=13,
                color=(0.10, 0.15, 0.24),
            )
            x += COL_W[col_index]
        y += ROW_H[row_index]


def _build_vector(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_text(
        (60, 72),
        "季度经营分析",
        fontname="china-s",
        fontsize=32,
        color=(0.05, 0.20, 0.45),
    )
    page.insert_text(
        (60, 108),
        "2026 年第三季度 · 华东区域",
        fontname="china-s",
        fontsize=15,
        color=(0.42, 0.47, 0.55),
    )
    _draw_table(page)
    page.insert_text(
        (700, 190),
        "本季度收入同比增长 18%，",
        fontname="china-s",
        fontsize=15,
        color=(0.10, 0.15, 0.24),
    )
    page.insert_text(
        (700, 214),
        "主要来自华东区域的交付增长。",
        fontname="china-s",
        fontsize=15,
        color=(0.10, 0.15, 0.24),
    )
    page.insert_text(
        (60, 512),
        "数据来源：财务共享中心",
        fontname="china-s",
        fontsize=9,
        color=(0.55, 0.60, 0.68),
    )
    doc.save(str(path))
    doc.close()


def _build_scanned(vector_path: Path, out_path: Path) -> None:
    doc = pymupdf.open(str(vector_path))
    pix = doc[0].get_pixmap(dpi=140, alpha=False)
    # JPEG keeps the fixture small; quality 88 is still clean enough for OCR.
    image_bytes = pix.tobytes("jpeg", jpg_quality=88)
    doc.close()

    scanned = pymupdf.open()
    page = scanned.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_image(pymupdf.Rect(0, 0, PAGE_W, PAGE_H), stream=image_bytes)
    scanned.save(str(out_path))
    scanned.close()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    vector = OUT / "text_layer.pdf"
    _build_vector(vector)
    _build_scanned(vector, OUT / "scanned_table.pdf")
    print("wrote", vector)
    print("wrote", OUT / "scanned_table.pdf")


if __name__ == "__main__":
    main()
