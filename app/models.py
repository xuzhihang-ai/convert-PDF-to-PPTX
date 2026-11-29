from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Box:
    """Bounding box in rendered-image pixel coordinates."""

    x: float
    y: float
    w: float
    h: float

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def contains(self, other: "Box", tolerance: float = 0.0) -> bool:
        """True when `other` sits (mostly) inside this box."""
        x0 = other.x + other.w * tolerance
        y0 = other.y + other.h * tolerance
        x1 = other.x + other.w * (1 - tolerance)
        y1 = other.y + other.h * (1 - tolerance)
        return (
            x0 >= self.x
            and y0 >= self.y
            and x1 <= self.x + self.w
            and y1 <= self.y + self.h
        )


@dataclass
class TextElement:
    text: str
    box: Box
    confidence: float = 1.0
    # Glyph height in rendered-page pixels. For text-layer spans this is the
    # exact PDF font size converted to pixels, for OCR it is the line height.
    font_size: float = 14.0
    color: Tuple[int, int, int] = (20, 30, 60)
    align: str = "left"
    # ocr | text (PDF text layer)
    source: str = "ocr"
    # Semantic role guessed locally or by the vision model.
    # title | subtitle | heading | body | caption | page_number | label
    role: str = "body"
    original_text: str = ""
    # Resolved PowerPoint font family (text layer only).
    font_name: str = ""
    bold: Optional[bool] = None
    # Clockwise rotation in degrees (text layer only).
    rotation: float = 0.0


@dataclass
class ImageElement:
    image_path: str
    box: Box
    source: str = "crop"
    # Set when this region was rebuilt as a native PowerPoint chart, so the
    # bitmap must not be pasted on top of the chart.
    converted_to_chart: bool = False
    # Same, for regions rebuilt as a native PowerPoint table.
    converted_to_table: bool = False


@dataclass
class ShapeElement:
    kind: str
    box: Box
    color: Tuple[int, int, int] = (0, 150, 200)


@dataclass
class ChartSeries:
    name: str
    values: List[float] = field(default_factory=list)


@dataclass
class ChartElement:
    """A native (editable) chart rebuilt from a chart region in the PDF."""

    box: Box
    chart_type: str = "column"
    categories: List[str] = field(default_factory=list)
    series: List[ChartSeries] = field(default_factory=list)
    title: str = ""
    background_color: Optional[Tuple[int, int, int]] = None
    text_color: Tuple[int, int, int] = (255, 255, 255)
    series_colors: List[Tuple[int, int, int]] = field(default_factory=list)


@dataclass
class TableElement:
    """A native (editable) PowerPoint table rebuilt from a PDF table."""

    box: Box
    rows: List[List[str]] = field(default_factory=list)
    # Relative column widths / row heights, normalised to 1.0.
    col_ratios: List[float] = field(default_factory=list)
    row_ratios: List[float] = field(default_factory=list)
    font_size: float = 9.0
    text_color: Tuple[int, int, int] = (32, 40, 54)
    border_color: Tuple[int, int, int] = (176, 188, 204)
    fill_color: Optional[Tuple[int, int, int]] = None
    # Tinted band behind the first row, when the source table has one.
    header_fill: Optional[Tuple[int, int, int]] = None

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def col_count(self) -> int:
        return max((len(row) for row in self.rows), default=0)


@dataclass
class PageElements:
    index: int
    width: int
    height: int
    image_path: str
    # Untouched render of the page (text still visible). Used for vision
    # analysis, because `image_path` has the text erased for the background.
    source_image_path: str = ""
    texts: List[TextElement] = field(default_factory=list)
    images: List[ImageElement] = field(default_factory=list)
    shapes: List[ShapeElement] = field(default_factory=list)
    charts: List[ChartElement] = field(default_factory=list)
    tables: List[TableElement] = field(default_factory=list)
    # heuristic | vision
    role_source: str = "heuristic"
    # ocr | text  -> where the text coordinates came from
    text_source: str = "ocr"


@dataclass
class ConversionResult:
    pages: List[PageElements]
    pptx_path: str
    warnings: List[str] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
