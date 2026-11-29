"""Unit tests for the vision merge logic (no network access needed)."""

from app.converter.vision.analyzer import (
    _parse_bbox,
    _plausible_fix,
    apply_vision,
)
from app.models import Box, ImageElement, PageElements, TextElement


def make_page() -> PageElements:
    texts = [
        TextElement("市场趋势", Box(40, 40, 160, 32)),
        TextElement("正文内容", Box(40, 120, 240, 18)),
        TextElement("2,500", Box(20, 200, 40, 16)),
    ]
    images = [ImageElement("region.png", Box(20, 180, 300, 200))]
    return PageElements(
        index=1,
        width=400,
        height=400,
        image_path="bg.png",
        source_image_path="src.png",
        texts=texts,
        images=images,
    )


def test_roles_are_applied_from_valid_indices_only():
    page = make_page()
    roles, fixes, charts = apply_vision(
        page,
        {
            "texts": [
                {"i": 0, "role": "title"},
                {"i": 2, "role": "label"},
                {"i": 99, "role": "title"},
                {"i": 1, "role": "not-a-role"},
            ]
        },
    )
    assert page.texts[0].role == "title"
    assert page.texts[2].role == "label"
    assert page.texts[1].role == "body"
    assert roles == 2
    assert fixes == 0
    assert charts == 0
    assert page.role_source == "vision"


def test_ocr_fix_is_accepted_only_when_length_is_close():
    page = make_page()
    _, fixes, _ = apply_vision(
        page,
        {"texts": [{"i": 1, "role": "body", "fixed": "正文内客"}]},
    )
    assert fixes == 1
    assert page.texts[1].text == "正文内客"
    assert page.texts[1].original_text == "正文内容"


def test_rewriting_is_rejected():
    page = make_page()
    before = page.texts[1].text
    _, fixes, _ = apply_vision(
        page,
        {"texts": [{"i": 1, "role": "body", "fixed": "这是一段被模型完全改写过的长句子"}]},
    )
    assert fixes == 0
    assert page.texts[1].text == before


def test_chart_is_built_and_bitmap_is_marked():
    page = make_page()
    _, _, charts = apply_vision(
        page,
        {
            "charts": [
                {
                    "r": 0,
                    "type": "line",
                    "bbox": [5, 45, 80, 95],
                    "categories": ["2023", "2024"],
                    "series": [{"name": "规模", "values": [320, 680]}],
                }
            ]
        },
    )
    assert charts == 1
    assert len(page.charts) == 1
    assert page.charts[0].categories == ["2023", "2024"]
    assert page.charts[0].series[0].values == [320.0, 680.0]
    assert page.images[0].converted_to_chart is True


def test_chart_with_mismatched_values_is_dropped():
    page = make_page()
    _, _, charts = apply_vision(
        page,
        {
            "charts": [
                {
                    "r": 0,
                    "type": "line",
                    "bbox": [5, 45, 80, 95],
                    "categories": ["2023", "2024"],
                    "series": [{"name": "规模", "values": [320]}],
                }
            ]
        },
    )
    assert charts == 0
    assert page.charts == []
    assert page.images[0].converted_to_chart is False


def test_invalid_bbox_falls_back_to_region_box():
    page = make_page()
    _, _, charts = apply_vision(
        page,
        {
            "charts": [
                {
                    "r": 0,
                    "type": "column",
                    "bbox": [80, 50, 10, 20],
                    "categories": ["A", "B"],
                    "series": [{"name": "s", "values": [1, 2]}],
                }
            ]
        },
    )
    assert charts == 1
    assert page.charts[0].box.w == 300


def test_helpers():
    page = make_page()
    assert _plausible_fix("正文内容", "") is False
    assert _plausible_fix("正文内容", "正文内容") is False
    assert _parse_bbox([10, 10, 90, 90], page) is not None
    assert _parse_bbox([90, 10, 10, 90], page) is None
    assert _parse_bbox([10, 10, 12, 12], page) is None
    assert _parse_bbox(None, page) is None
