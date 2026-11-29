from pathlib import Path
from typing import List, Sequence, Tuple

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_MARKER_STYLE,
)
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from ...models import ChartElement, PageElements, TableElement, TextElement
from ..tables import text_belongs_to_table

CHART_TYPE_MAP = {
    "line": XL_CHART_TYPE.LINE,
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "pie": XL_CHART_TYPE.PIE,
    "area": XL_CHART_TYPE.AREA,
}

# Title-ish roles stay bold even after the vision pass.
BOLD_ROLES = {"title", "subtitle", "heading"}


def _try(fn, *args, **kwargs):
    """Best-effort styling: unsupported properties must not break the build."""
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None


def _muted(color: Sequence[int], background: Sequence[int], ratio: float = 0.45):
    """Blend a foreground color toward the background to get a gridline tone."""
    return tuple(
        int(c * ratio + b * (1 - ratio)) for c, b in zip(color, background)
    )


def _similar(a: str, b: str) -> bool:
    left = "".join(a.split())
    right = "".join(b.split())
    if not left or not right:
        return False
    return left in right or right in left


def _box_overlap(a, b) -> float:
    """Intersection over the smaller box."""
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x + a.w, b.x + b.w)
    y1 = min(a.y + a.h, b.y + b.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    smaller = min(a.area, b.area) or 1.0
    return intersection / smaller


def _is_sliver(box, page: PageElements) -> bool:
    """Reject thin fragments (chart frame edges, stray rules) as pictures."""
    aspect = box.w / max(1.0, box.h)
    if 0.22 <= aspect <= 4.5:
        return False
    return box.area < page.width * page.height * 0.03


def _is_banner(box, page: PageElements) -> bool:
    """Full-width thin strips are header/footer rules, not content pictures."""
    return box.w > page.width * 0.8 and box.h < page.height * 0.08


def _adjacent_to_chart(box, charts: List[ChartElement], page: PageElements) -> bool:
    """Frame fragments hugging a native chart are replaced by the chart itself."""
    for chart in charts:
        gap = max(
            chart.box.x - (box.x + box.w),
            box.x - (chart.box.x + chart.box.w),
        )
        vertical = min(box.y + box.h, chart.box.y + chart.box.h) - max(
            box.y, chart.box.y
        )
        if gap < page.width * 0.05 and vertical > box.h * 0.5:
            return True
    return False


def _text_belongs_to_chart(text: TextElement, charts: List[ChartElement]) -> bool:
    """Should this text box be dropped because the chart already draws it?"""
    for chart in charts:
        if not chart.box.contains(text.box, 0.12):
            continue
        if chart.title and _similar(text.text, chart.title):
            return True
        if text.role in ("label", "body", "caption", "page_number"):
            return True
        return False
    return False


def _style_chart(chart, element: ChartElement, chart_type: str) -> None:
    background = element.background_color or (32, 44, 72)
    text_color = element.text_color or (255, 255, 255)
    grid_color = _muted(text_color, background, 0.28)

    # Chart area: blend into the page instead of a white rectangle.
    _try(lambda: chart.format.fill.solid())
    _try(lambda: setattr(chart.format.fill.fore_color, "rgb", RGBColor(*background)))
    _try(lambda: chart.format.line.fill.background())

    # The page keeps its own title text box, so the chart never repeats it.
    chart.has_title = False

    _try(lambda: setattr(chart.font, "size", Pt(8)))
    _try(lambda: setattr(chart.font, "name", "Microsoft YaHei"))
    _try(lambda: setattr(chart.font, "color", _rgb(text_color)))

    _try(lambda: setattr(chart, "has_legend", len(element.series) > 1))
    if len(element.series) > 1:
        _try(lambda: setattr(chart.legend, "position", XL_LEGEND_POSITION.BOTTOM))
        _try(lambda: setattr(chart.legend, "include_in_layout", False))

    plot = chart.plots[0]
    if chart_type == "pie":
        _try(lambda: setattr(plot, "has_data_labels", True))
        labels = plot.data_labels
        _try(lambda: setattr(labels, "show_percentage", True))
        _try(lambda: setattr(labels, "show_value", False))
        _try(lambda: setattr(labels, "show_category_name", False))
        _try(lambda: setattr(labels.font, "size", Pt(8)))
        _try(lambda: setattr(labels.font, "color", _rgb(text_color)))
    else:
        _try(lambda: setattr(plot, "has_data_labels", True))
        labels = plot.data_labels
        _try(lambda: setattr(labels.font, "size", Pt(8)))
        _try(lambda: setattr(labels.font, "color", _rgb(text_color)))
        position = (
            XL_LABEL_POSITION.ABOVE
            if chart_type == "line"
            else XL_LABEL_POSITION.OUTSIDE_END
        )
        _try(lambda: setattr(labels, "position", position))

        cat_axis = chart.category_axis
        _try(lambda: setattr(cat_axis.tick_labels.font, "size", Pt(8)))
        _try(lambda: setattr(cat_axis.tick_labels.font, "color", _rgb(text_color)))
        _try(lambda: setattr(cat_axis.format.line.color, "rgb", RGBColor(*grid_color)))

        val_axis = chart.value_axis
        _try(lambda: setattr(val_axis, "has_major_gridlines", True))
        _try(lambda: setattr(val_axis.major_gridlines.format.line.color, "rgb",
                              RGBColor(*grid_color)))
        _try(lambda: setattr(val_axis.tick_labels.font, "size", Pt(8)))
        _try(lambda: setattr(val_axis.tick_labels.font, "color", _rgb(text_color)))
        _try(lambda: setattr(val_axis.format.line.fill, "background"))


def _rgb(color: Sequence[int]) -> RGBColor:
    return RGBColor(int(color[0]), int(color[1]), int(color[2]))


def _style_series(chart, element: ChartElement, chart_type: str) -> None:
    colors = element.series_colors or [(0, 200, 220), (70, 130, 240)]
    for index, series in enumerate(chart.series):
        color = colors[index % len(colors)]
        rgb = _rgb(color)
        fmt = series.format
        if chart_type == "line":
            _try(lambda f=fmt: setattr(f.line.color, "rgb", rgb))
            _try(lambda f=fmt: setattr(f.line, "width", Pt(2.0)))
            _try(lambda s=series: setattr(s, "smooth", True))
            _try(lambda s=series: setattr(s.marker, "style", XL_MARKER_STYLE.CIRCLE))
            _try(lambda s=series: setattr(s.marker, "size", 5))
            _try(lambda s=series: s.marker.format.fill.solid())
            _try(lambda s=series: setattr(s.marker.format.fill.fore_color, "rgb", rgb))
            _try(lambda s=series: s.marker.format.line.fill.background())
        elif chart_type == "area":
            _try(lambda f=fmt: f.fill.solid())
            _try(lambda f=fmt: setattr(f.fill.fore_color, "rgb", rgb))
            _try(lambda f=fmt: setattr(f.line.color, "rgb", rgb))
        else:
            _try(lambda f=fmt: f.fill.solid())
            _try(lambda f=fmt: setattr(f.fill.fore_color, "rgb", rgb))
            _try(lambda f=fmt: f.line.fill.background())

    if chart_type == "pie" and chart.series:
        points = chart.series[0].points
        for index, point in enumerate(points):
            rgb = _rgb(colors[index % len(colors)])
            _try(lambda p=point, c=rgb: p.format.fill.solid())
            _try(lambda p=point, c=rgb: setattr(p.format.fill.fore_color, "rgb", c))


def _add_chart(slide, element: ChartElement, prs, sx: float, sy: float) -> None:
    chart_type = element.chart_type if element.chart_type in CHART_TYPE_MAP else "column"
    categories = list(element.categories)
    values_by_series = [list(series.values) for series in element.series]
    if chart_type == "bar":
        # PowerPoint draws horizontal bars bottom-up; reverse so the first
        # category stays on top, matching the source design.
        categories = categories[::-1]
        values_by_series = [values[::-1] for values in values_by_series]

    data = CategoryChartData()
    data.categories = categories
    for index, values in enumerate(values_by_series):
        name = element.series[index].name or f"系列{index + 1}"
        data.add_series(name, values)

    graphic = slide.shapes.add_chart(
        CHART_TYPE_MAP[chart_type],
        Inches(element.box.x * sx),
        Inches(element.box.y * sy),
        Inches(max(0.6, element.box.w * sx)),
        Inches(max(0.5, element.box.h * sy)),
        data,
    )
    _style_chart(graphic.chart, element, chart_type)
    _style_series(graphic.chart, element, chart_type)


def _set_cell_border(cell, color: Sequence[int], width_pt: float = 0.75) -> None:
    """Draw borders on a table cell (python-pptx has no API for this)."""
    tc_pr = cell._tc.get_or_add_tcPr()
    tags = ("a:lnL", "a:lnR", "a:lnT", "a:lnB")
    for tag in tags:
        for node in tc_pr.findall(qn(tag)):
            tc_pr.remove(node)
    for index, tag in enumerate(tags):
        line = etree.Element(qn(tag))
        # Schema order matters: borders must precede the cell fill.
        tc_pr.insert(index, line)
        line.set("w", str(int(width_pt * 12700)))
        line.set("cap", "flat")
        line.set("cmpd", "sng")
        line.set("algn", "ctr")
        solid = etree.SubElement(line, qn("a:solidFill"))
        swatch = etree.SubElement(solid, qn("a:srgbClr"))
        swatch.set("val", "%02X%02X%02X" % tuple(int(v) for v in color))
        dash = etree.SubElement(line, qn("a:prstDash"))
        dash.set("val", "solid")


def _add_table(
    slide, element: TableElement, sx: float, sy: float, px_to_pt: float
) -> None:
    """Write a native, editable PowerPoint table."""
    rows, cols = element.row_count, element.col_count
    if rows < 2 or cols < 2:
        return

    shape = slide.shapes.add_table(
        rows,
        cols,
        Inches(element.box.x * sx),
        Inches(element.box.y * sy),
        Inches(max(0.4, element.box.w * sx)),
        Inches(max(0.3, element.box.h * sy)),
    )
    table = shape.table
    table.first_row = False
    table.horz_banding = False

    col_ratios = element.col_ratios
    if len(col_ratios) != cols:
        col_ratios = [1.0 / cols] * cols
    row_ratios = element.row_ratios
    if len(row_ratios) != rows:
        row_ratios = [1.0 / rows] * rows

    for index, ratio in enumerate(col_ratios):
        table.columns[index].width = Inches(max(0.12, element.box.w * sx * ratio))
    for index, ratio in enumerate(row_ratios):
        table.rows[index].height = Inches(max(0.1, element.box.h * sy * ratio))

    font_pt = max(5.5, min(20.0, element.font_size * px_to_pt))
    for row in range(rows):
        for col in range(cols):
            cell = table.cell(row, col)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = Pt(2)
            cell.margin_right = Pt(2)
            cell.margin_top = Pt(1)
            cell.margin_bottom = Pt(1)
            if row == 0 and element.header_fill:
                _try(lambda c=cell: c.fill.solid())
                _try(
                    lambda c=cell: setattr(
                        c.fill.fore_color, "rgb", _rgb(element.header_fill)
                    )
                )
            else:
                _try(lambda c=cell: c.fill.background())
            _set_cell_border(cell, element.border_color)

            value = element.rows[row][col] if col < len(element.rows[row]) else ""
            if not value:
                continue
            frame = cell.text_frame
            frame.word_wrap = True
            frame.text = value
            for paragraph in frame.paragraphs:
                paragraph.alignment = PP_ALIGN.LEFT
                paragraph.line_spacing = 1.0
                paragraph.space_before = Pt(0)
                paragraph.space_after = Pt(0)
                for run in paragraph.runs:
                    run.font.size = Pt(font_pt)
                    run.font.name = "Microsoft YaHei"
                    run.font.color.rgb = _rgb(element.text_color)


def build_pptx(
    pages: List[PageElements],
    output_path: str,
    include_background: bool = True,
    charts_mode: str = "native",
    tables_mode: str = "native",
) -> str:
    """Write editable text boxes, native charts and cropped pictures to a PPTX."""
    if not pages:
        raise ValueError("No pages to convert")
    first = pages[0]
    # Landscape decks use a standard canvas so a 13.33in-wide source PDF maps
    # 1:1 (fonts keep their original point sizes). Portrait pages stay at 7.5in
    # wide, which is the usual handout size.
    aspect = first.width / max(1, first.height)
    if aspect >= 1.5:
        slide_w_in = 13.333  # 16:9
    elif aspect >= 1.2:
        slide_w_in = 10.0  # 4:3
    else:
        slide_w_in = 7.5  # portrait
    slide_h_in = slide_w_in * first.height / first.width

    prs = Presentation()
    prs.slide_width = Inches(slide_w_in)
    prs.slide_height = Inches(slide_h_in)
    blank = prs.slide_layouts[6]
    sx = slide_w_in / first.width
    sy = slide_h_in / first.height

    align_map = {
        "left": PP_ALIGN.LEFT,
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
    }
    # Convert pixel box height to points: 1 inch = 72 pt. An OCR line box is
    # tight around the glyphs, so the font size is ~84% of the box height.
    px_to_pt = slide_h_in * 72 / first.height

    for page in pages:
        slide = prs.slides.add_slide(blank)
        if include_background:
            slide.shapes.add_picture(
                page.image_path, 0, 0, width=prs.slide_width, height=prs.slide_height
            )

        native_charts = page.charts if charts_mode == "native" else []
        native_tables = page.tables if tables_mode == "native" else []

        # Pictures go below text: cropped chart/graphic regions must not cover
        # the editable text that sits on top of them.
        for image in page.images:
            if _is_sliver(image.box, page) or _is_banner(image.box, page):
                continue
            if charts_mode == "native" and (
                image.converted_to_chart
                or any(_box_overlap(image.box, chart.box) >= 0.4 for chart in native_charts)
                or _adjacent_to_chart(image.box, native_charts, page)
            ):
                continue
            if tables_mode == "native" and (
                image.converted_to_table
                or any(_box_overlap(image.box, table.box) >= 0.25 for table in native_tables)
            ):
                continue
            slide.shapes.add_picture(
                image.image_path,
                Inches(image.box.x * sx),
                Inches(image.box.y * sy),
                width=Inches(max(0.1, image.box.w * sx)),
                height=Inches(max(0.1, image.box.h * sy)),
            )

        for table in native_tables:
            _try(lambda t=table: _add_table(slide, t, sx, sy, px_to_pt))

        for chart in native_charts:
            _try(lambda c=chart: _add_chart(slide, c, prs, sx, sy))

        for text in page.texts:
            if native_charts and _text_belongs_to_chart(text, native_charts):
                continue
            if native_tables and text_belongs_to_table(text, native_tables):
                continue
            left = Inches(text.box.x * sx)
            top = Inches(text.box.y * sy)
            width = Inches(max(0.2, text.box.w * sx))
            height = Inches(max(0.12, text.box.h * sy))
            shape = slide.shapes.add_textbox(left, top, width, height)
            if abs(text.rotation) > 0.5:
                shape.rotation = text.rotation % 360
            tf = shape.text_frame
            tf.clear()
            tf.word_wrap = False
            tf.auto_size = MSO_AUTO_SIZE.NONE
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.margin_left = 0
            tf.margin_right = 0
            tf.margin_top = 0
            tf.margin_bottom = 0
            p = tf.paragraphs[0]
            p.text = text.text
            p.alignment = align_map.get(text.align, PP_ALIGN.LEFT)
            p.line_spacing = 1.0
            p.space_before = Pt(0)
            p.space_after = Pt(0)
            if text.source == "text" and text.font_size > 0:
                # Exact PDF em size; the text layer already knows the metrics.
                font_pt = text.font_size * px_to_pt
            else:
                font_pt = text.box.h * px_to_pt * 0.84
            font_pt = max(5.0, min(96.0, font_pt))
            if text.bold is not None:
                bold = text.bold
            else:
                bold = text.role in BOLD_ROLES or font_pt >= 24
            color = text.color
            if not include_background:
                # Without the page bitmap the slide is white, so light text
                # sampled from a dark background would disappear.
                luminance = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
                if luminance > 190:
                    color = (32, 40, 54)
            font_name = text.font_name or "Microsoft YaHei"
            for run in p.runs:
                run.font.size = Pt(font_pt)
                run.font.name = font_name
                run.font.bold = bold
                run.font.color.rgb = RGBColor(*color)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return str(out)
