"""Generate an editability verification report for the converted PPTX files."""

from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "output" / "可编辑性验证.md"
TARGETS = [
    ("视觉保真版（视觉增强 + 原生图表）", "output/测试3.pptx", True),
    ("纯结构化版（无整页背景）", "output/测试3_editable.pptx", False),
    ("文本层 + 原生表格样例", "output/text_layer.pptx", True),
    ("扫描页网格表格样例", "output/scanned_table.pptx", True),
]


def summarize(rel_path: str) -> tuple[int, int, int, int, int, list[str]]:
    path = ROOT / rel_path
    if not path.exists():
        raise SystemExit(f"Missing PPTX: {path}")
    prs = Presentation(str(path))
    total_texts = 0
    total_pics = 0
    total_charts = 0
    total_tables = 0
    samples: list[str] = []
    for i, slide in enumerate(prs.slides, 1):
        texts = [
            shape.text_frame.text.strip()
            for shape in slide.shapes
            if shape.has_text_frame and shape.text_frame.text.strip()
        ]
        pics = sum(
            1
            for shape in slide.shapes
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
        )
        charts = sum(1 for shape in slide.shapes if getattr(shape, "has_chart", False))
        tables = sum(1 for shape in slide.shapes if getattr(shape, "has_table", False))
        total_texts += len(texts)
        total_pics += pics
        total_charts += charts
        total_tables += tables
        samples.append(
            f"| {i} | {len(texts)} | {pics} | {charts} | {tables} | "
            + (" / ".join(texts[:3]).replace("|", "\\|")[:80] or "—")
            + " |"
        )
    return (
        len(prs.slides),
        total_texts,
        total_pics,
        total_charts,
        total_tables,
        samples,
    )


def main() -> None:
    lines = [
        "# PPTX 可编辑性验证",
        "",
        "- 验证方式：用 `python-pptx` 重新打开成品，逐页统计独立文本框、图片对象、"
        "原生图表和原生表格。",
        "- 文本框对应 `add_textbox`，图片对应 `add_picture`，图表对应 `add_chart`，"
        "表格对应 `add_table`；都能在 PowerPoint / WPS 里单独选中、移动、缩放。",
        "- 图表和表格是**原生对象**：图表右键「编辑数据」可改分类名和数值，"
        "表格可直接改单元格文字、增删行列。",
        "",
        "- 主样本：`samples/测试3.pdf`（10 页，图片型 PDF，无文字层）。",
        "- 表格样本：`tests/fixtures/text_layer.pdf`（文本层 + 表格）与 "
        "`tests/fixtures/scanned_table.pdf`（同一页转成图片，模拟扫描件）。",
        "",
    ]
    for label, rel_path, has_bg in TARGETS:
        slides, texts, pics, charts, tables, samples = summarize(rel_path)
        lines += [
            f"## {label}：`{rel_path}`",
            "",
            f"- 幻灯片数量：{slides}",
            f"- 文本框对象：{texts}",
            f"- 图片对象：{pics}"
            + ("（含整页背景图）" if has_bg else "（全部为裁切出的独立图片）"),
            f"- 原生图表对象：{charts}" + ("（可编辑数据）" if charts else ""),
            f"- 原生表格对象：{tables}" + ("（可编辑单元格）" if tables else ""),
            "",
            "| 页码 | 文本框 | 图片 | 原生图表 | 原生表格 | 文字示例 |",
            "| --- | --- | --- | --- | --- | --- |",
            *samples,
            "",
        ]
    lines += [
        "## 各类元素的还原方式",
        "",
        "| 元素 | 还原方式 | 可编辑性 |",
        "| --- | --- | --- |",
        "| 文字（文本层 PDF） | 读取 PDF span 的字符框、字号、颜色、字体、粗细，"
        "写入独立文本框 | 可逐条选中编辑，字号与颜色与源文件一致 |",
        "| 文字（扫描页） | OCR 定位 + 视觉模型标注角色 | 可逐条选中编辑，字号按行高换算 |",
        "| 图片 / 插画 | 版面分析识别非文字区域，裁切为独立图片对象 | 可单独移动、缩放、替换 |",
        "| 数据图表 | 视觉模型读出分类名与数值，用 `add_chart` 生成原生图表 | "
        "可「编辑数据」，改数值后图表自动重绘 |",
        "| 表格（文本层 PDF） | `find_tables()` 读取单元格网格与文字 | 可改单元格、增删行列 |",
        "| 表格（扫描页） | 形态学提取网格线，投影出行列边界，OCR 文本按中心落格 | 同上 |",
        "| 背景 | 整页渲染图先擦除原有文字、图表和表格像素，再作为背景垫在最底层 | 可整体更换或删除 |",
        "",
        "## 关键实现细节",
        "",
        "- **坐标与语义分离**：坐标来自文本层 / OCR / 区域检测，视觉模型只负责"
        "「这段文字是什么角色」「图表有哪些数据」，不会因为模型定位偏差导致元素漂移。",
        "- **文本层优先**：有文字层的页面跳过 OCR，字号和颜色不做估算。",
        "- **避免重影**：背景图先擦掉原文字；图表和表格区域另外整块抹除，"
        "否则原生对象会和原图线条叠成两层。",
        "- **图层顺序**：背景 → 图片 → 表格 → 图表 → 文字，文字始终在最上层。",
        "- **图表配色**：图表区域背景色、文字色、系列色从原图对应区域采样，"
        "避免出现白底方块。",
        "- **表格配色**：文字色取单元格内的深色像素，边框色由文字色与背景色混合，"
        "表头底色单独采样。",
        "",
        "## 已知限制",
        "",
        "- 扫描页统一使用 Microsoft YaHei；文本层页面会映射到最接近的本机字体，"
        "字重和笔画仍有细微差异。",
        "- 图表样式（网格线、圆角、渐变填充）是近似还原，无法与设计稿逐像素一致。",
        "- 合并单元格按普通网格还原，跨行跨列会丢失；竖排文字只做 90° 旋转近似。",
        "- 复杂插画、流程图仍是独立图片对象，没有拆成 PPT 原生形状。",
        "- 扫描页表格依赖 OCR 的召回率，个别单元格可能为空；文本层页面无此问题。",
        "- 视觉模型读不准的图表数值会留空，此时该图表回退为图片对象，不做猜测。",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(REPORT)


if __name__ == "__main__":
    main()
