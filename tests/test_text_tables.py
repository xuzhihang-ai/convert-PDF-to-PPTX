import sys
from pathlib import Path

import pytest
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parent))

from make_fixtures import _build_vector  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.converter.pipeline import convert_pdf  # noqa: E402
from app.converter.tables import (  # noqa: E402
    _clean_cell,
    tables_from_pdf_meta,
    text_belongs_to_table,
)
from app.converter.textlayer import (  # noqa: E402
    is_usable_text_layer,
    spans_to_texts,
)
from app.models import Box, PageElements, TableElement, TextElement  # noqa: E402


def _span(text, bbox, line, size=24.0, color=0x112233, font="Arial", flags=0):
    return {
        "text": text,
        "bbox": bbox,
        "size": size,
        "color": color,
        "font": font,
        "flags": flags,
        "dir": (1.0, 0.0),
        "line": line,
    }


def test_text_layer_needs_enough_clean_text():
    assert not is_usable_text_layer([])
    assert not is_usable_text_layer([_span("页脚", (0, 0, 10, 10), 0)])
    good = [_span("这是一段足够长的正文内容，用来判断文本层是否可正常使用", (0, 0, 400, 20), 0)]
    assert is_usable_text_layer(good)
    broken = [_span("\ufffd" * 40, (0, 0, 400, 20), 0)]
    assert not is_usable_text_layer(broken)


def test_spans_on_one_line_merge_into_one_text():
    spans = [
        _span("第一季度", (10, 10, 90, 34), 0, size=24),
        _span("营业收入", (92, 10, 172, 34), 0, size=24),
    ]
    texts = spans_to_texts(spans, scale=2.0, page_width_px=1000)
    assert len(texts) == 1
    assert texts[0].text == "第一季度营业收入"
    # 24pt at scale 2 -> 48 px em size, converted by the builder later.
    assert texts[0].font_size == pytest.approx(48.0)
    assert texts[0].source == "text"


def test_wide_gap_keeps_separate_boxes():
    spans = [
        _span("左栏文字", (10, 10, 90, 34), 0),
        _span("右栏文字", (700, 10, 780, 34), 0),
    ]
    texts = spans_to_texts(spans, scale=1.0, page_width_px=800)
    assert len(texts) == 2


def test_font_name_is_resolved_to_installed_family():
    spans = [_span("标题", (0, 0, 100, 40), 0, font="ABCDEF+SourceHanSansCN-Bold")]
    texts = spans_to_texts(spans, scale=1.0, page_width_px=800)
    assert texts[0].font_name == "Microsoft YaHei"
    assert texts[0].bold is True


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1 08%", "108%"),
        ("5 2 0", "520"),
        ("+ 6%", "+6%"),
        ("收入（万元）", "收入（万元）"),
    ],
)
def test_cell_text_cleans_ocr_spacing(raw, expected):
    assert _clean_cell(raw) == expected


def _page(width=1000, height=600):
    return PageElements(index=1, width=width, height=height, image_path="")


def test_pdf_table_meta_becomes_native_table():
    page = _page()
    page.texts = [
        TextElement(
            text="华东",
            box=Box(20, 20, 40, 18),
            source="text",
            font_size=26.0,
        )
    ]
    raw = [
        {
            "bbox": (10, 10, 400, 200),
            "rows": [["区域", "收入"], ["华东", "1280"]],
            "col_ratios": [0.4, 0.6],
            "row_ratios": [0.5, 0.5],
        }
    ]
    tables = tables_from_pdf_meta(raw, scale=2.0, page=page)
    assert len(tables) == 1
    table = tables[0]
    assert table.row_count == 2 and table.col_count == 2
    assert table.rows[1] == ["华东", "1280"]
    assert table.box.w == pytest.approx(780.0)
    assert sum(table.col_ratios) == pytest.approx(1.0)


def test_single_column_table_is_rejected():
    raw = [{"bbox": (0, 0, 100, 100), "rows": [["a"], ["b"]], "rows_x": []}]
    assert tables_from_pdf_meta(raw, scale=1.0, page=_page()) == []


def test_text_inside_table_is_dropped():
    table = TableElement(box=Box(0, 0, 200, 100), rows=[["a", "b"], ["c", "d"]])
    inside = TextElement(text="a", box=Box(10, 10, 30, 20))
    outside = TextElement(text="x", box=Box(300, 300, 30, 20))
    assert text_belongs_to_table(inside, [table])
    assert not text_belongs_to_table(outside, [table])


def test_text_layer_pdf_becomes_editable_pptx(tmp_path):
    pdf = tmp_path / "text_layer.pdf"
    _build_vector(pdf)

    settings = load_settings()
    settings.vision_mode = "off"
    settings.dpi = 150
    output = tmp_path / "out.pptx"
    result = convert_pdf(str(pdf), str(output), settings)

    assert result.pages[0].text_source == "text"
    assert len(result.pages[0].tables) == 1

    prs = Presentation(str(output))
    assert prs.slide_width == pytest.approx(13.333 * 914400, rel=1e-3)
    slide = prs.slides[0]
    tables = [shape for shape in slide.shapes if getattr(shape, "has_table", False)]
    assert len(tables) == 1
    table = tables[0].table
    assert table.cell(0, 0).text == "区域"
    assert table.cell(1, 1).text == "1,280"

    title = [
        shape
        for shape in slide.shapes
        if shape.has_text_frame and shape.text_frame.text.strip() == "季度经营分析"
    ]
    assert len(title) == 1
    run = title[0].text_frame.paragraphs[0].runs[0]
    # The source PDF uses 32pt on a 13.33in page, so the PPTX keeps 32pt.
    assert run.font.size.pt == pytest.approx(32.0, abs=0.2)
