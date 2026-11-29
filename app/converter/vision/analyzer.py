"""Vision-based page understanding.

The model is only asked for *semantics* (text role, OCR corrections, chart
data). All coordinates still come from the local OCR/region detection, which
keeps element positions pixel-accurate even when the model's own grounding is
sloppy.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from ...models import Box, ChartElement, ChartSeries, PageElements
from .client import VisionClient, VisionError

PROMPT_VERSION = "v3"

ROLE_WHITELIST = {
    "title",
    "subtitle",
    "heading",
    "body",
    "caption",
    "page_number",
    "label",
}

CHART_TYPES = {"line", "column", "bar", "pie", "area"}

SYSTEM_PROMPT = (
    "你是把 PDF 页面还原为 PPT 对象的版面分析引擎。"
    "只输出一个 JSON 对象，不要 markdown 代码块，不要解释。"
)


def _pct(value: float, total: int) -> int:
    if total <= 0:
        return 0
    return int(round(max(0.0, min(1.0, value / total)) * 100))


def build_prompt(page: PageElements) -> str:
    lines = [
        "这是一页设计稿。OCR 已经识别出文本行；另外还检测到若干非文字区域"
        "（插画 / 图标 / 照片 / 数据图表）。",
        "",
        "文本行（编号 [i] · 位置为占页面的百分比区间）：",
    ]
    for i, text in enumerate(page.texts):
        x0 = _pct(text.box.x, page.width)
        x1 = _pct(text.box.x + text.box.w, page.width)
        y0 = _pct(text.box.y, page.height)
        y1 = _pct(text.box.y + text.box.h, page.height)
        content = " ".join(text.text.split())[:120]
        lines.append(f"[{i}] x{x0}-{x1}% y{y0}-{y1}% | {content}")

    if not page.texts:
        lines.append("（无）")

    lines.append("")
    lines.append("非文字区域：")
    ordered = sorted(
        enumerate(page.images), key=lambda pair: pair[1].box.area, reverse=True
    )[:12]
    if not ordered:
        lines.append("（无）")
    for r, image in ordered:
        x0 = _pct(image.box.x, page.width)
        x1 = _pct(image.box.x + image.box.w, page.width)
        y0 = _pct(image.box.y, page.height)
        y1 = _pct(image.box.y + image.box.h, page.height)
        w = _pct(image.box.w, page.width)
        h = _pct(image.box.h, page.height)
        lines.append(f"[r{r}] x{x0}-{x1}% y{y0}-{y1}% | 占页面 {w}% 宽 × {h}% 高")

    lines += [
        "",
        "请输出 JSON：",
        "{",
        '  "texts": [{"i": 0, "role": "title", "fixed": "仅在明显错字时给出纠正后的文字"}],',
        '  "charts": [{"r": 0, "type": "line", "bbox": [8, 33, 48, 68], "title": "图表标题",',
        '              "categories": ["分类1"], "series": [{"name": "系列1", "values": [1.2]}]}]',
        "}",
        "",
        "role 取值：",
        "- title：页面主标题，整页最多 1 个",
        "- subtitle：副标题",
        "- heading：小节标题或卡片标题",
        "- body：正文段落",
        "- caption：注释、页脚、口号、装饰性文字",
        "- page_number：页码",
        "- label：图表内的刻度值或数据标签",
        "",
        "fixed 规则：",
        "- 只在 OCR 明显认错字时才填，填完整的一句话",
        "- 禁止改写措辞、禁止增删内容、禁止润色，字数变化不得超过 2 字",
        "- 没把握就不填这个字段",
        "",
        "charts 规则：",
        "- 只输出真正的数据图表；插画、图标、照片、流程图、装饰线条一律不要输出",
        "- 每一项都必须同时给出 r 和 bbox 两个字段，缺一不可",
        "- r 是这个图表所在的非文字区域编号；bbox 是该图表绘图区在页面中的百分比位置",
        "  [x0, y0, x1, y1]，取值 0-100",
        "- bbox 要框住坐标轴、柱子或折线以及图例，但不要包含图表上方的标题文字和图注",
        "- bbox 从图中直接目测，不要照抄区域编号对应的范围",
        "- type 只能是 line / column / bar / pie / area",
        "- values 必须是纯数字，不带单位、不带千分位逗号",
        "- values 长度必须等于 categories 长度",
        "- 某个系列数值读不准就返回空数组 []，不要猜",
        "",
        "没有把握的字段一律省略。只输出 JSON。",
    ]
    return "\n".join(lines)


def _to_float(value) -> Optional[float]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        cleaned = (
            value.strip()
            .replace(",", "")
            .replace("，", "")
            .replace("%", "")
            .replace("％", "")
        )
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _plausible_fix(original: str, fixed: str) -> bool:
    a = "".join(original.split())
    b = "".join(fixed.split())
    if not b or a == b:
        return False
    if len(b) > 240:
        return False
    allowed = max(2, int(len(a) * 0.2))
    return abs(len(a) - len(b)) <= allowed


def _region_colors(
    image_path: str, box: "object"
) -> Tuple[Tuple[int, int, int], Tuple[int, int, int], List[Tuple[int, int, int]]]:
    """Sample the region background, a readable text color and accent colors."""
    fallback = ((32, 44, 72), (255, 255, 255), [(0, 200, 220), (70, 130, 240)])
    try:
        img = Image.open(image_path).convert("RGB")
        x0 = max(0, int(box.x))
        y0 = max(0, int(box.y))
        x1 = min(img.width, int(box.x + box.w))
        y1 = min(img.height, int(box.y + box.h))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return fallback
        crop = np.asarray(img.crop((x0, y0, x1, y1))).reshape(-1, 3).astype(np.int16)
    except Exception:
        return fallback

    if crop.size == 0:
        return fallback

    background = tuple(int(v) for v in np.median(crop, axis=0))
    lum = 0.299 * background[0] + 0.587 * background[1] + 0.114 * background[2]
    text_color = (28, 32, 40) if lum > 150 else (245, 247, 250)

    # Accent colors: quantize and keep the most common saturated buckets.
    mx = crop.max(axis=1)
    mn = crop.min(axis=1)
    sat = mx - mn
    mask = (sat > 55) & (mx > 70)
    accents: List[Tuple[int, int, int]] = []
    if int(mask.sum()) >= 30:
        cand = crop[mask]
        buckets: Dict[Tuple[int, int, int], int] = {}
        for px in cand:
            key = (int(px[0]) // 48, int(px[1]) // 48, int(px[2]) // 48)
            buckets[key] = buckets.get(key, 0) + 1
        for key, _ in sorted(buckets.items(), key=lambda kv: kv[1], reverse=True)[:4]:
            sample = cand[
                (cand[:, 0] // 48 == key[0])
                & (cand[:, 1] // 48 == key[1])
                & (cand[:, 2] // 48 == key[2])
            ]
            if sample.size == 0:
                continue
            color = tuple(int(v) for v in np.median(sample, axis=0))
            if all(
                abs(color[0] - c[0]) + abs(color[1] - c[1]) + abs(color[2] - c[2]) > 60
                for c in accents
            ):
                accents.append(color)
    if not accents:
        accents = list(fallback[2])
    return background, text_color, accents


def _parse_bbox(raw, page: PageElements):
    """Validate a model-provided [x0, y0, x1, y1] percentage box."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x0, y0, x1, y1 = [float(v) for v in raw]
    except (TypeError, ValueError):
        return None
    if not (0 <= x0 < x1 <= 100 and 0 <= y0 < y1 <= 100):
        return None
    w_pct, h_pct = x1 - x0, y1 - y0
    if w_pct < 10 or h_pct < 8 or w_pct * h_pct > 8500:
        return None
    return Box(
        x0 / 100 * page.width,
        y0 / 100 * page.height,
        w_pct / 100 * page.width,
        h_pct / 100 * page.height,
    )


def _overlap_ratio(a: Box, b: Box) -> float:
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x + a.w, b.x + b.w)
    y1 = min(a.y + a.h, b.y + b.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    smaller = min(a.area, b.area) or 1.0
    return intersection / smaller


def _h_overlap(a: Box, b: Box) -> float:
    return max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))


def _snap_chart_box(box: Box, page: PageElements) -> Box:
    """Grow a chart box up to its title and down to its caption.

    Models tend to frame only the plot area, which clips the top of the grid.
    Snapping to the neighbouring title/caption lines fixes that without
    trusting any extra model coordinates.
    """
    height = page.height
    limit = height * 0.07
    top = box.y + height * 0.012
    bottom = box.y + box.h - height * 0.012
    left = box.x
    right = box.x + box.w
    width_ref = max(1.0, min(box.w, page.width * 0.5))

    title_bottoms = []
    caption_tops = []
    for text in page.texts:
        tb = text.box
        overlap = _h_overlap(tb, box)
        if overlap <= width_ref * 0.15:
            continue
        if text.role in ("heading", "title", "subtitle"):
            tb_bottom = tb.y + tb.h
            if tb_bottom <= box.y + height * 0.01 and (box.y - tb_bottom) <= limit:
                title_bottoms.append(tb_bottom)
        elif text.role == "caption":
            if tb.y >= box.y + box.h - height * 0.01 and (tb.y - (box.y + box.h)) <= limit:
                caption_tops.append(tb.y)

    if title_bottoms:
        top = max(title_bottoms) + height * 0.004
    if caption_tops:
        bottom = min(caption_tops) - height * 0.004

    if bottom <= top:
        return box
    return Box(left, top, right - left, bottom - top)


def _build_chart(item: dict, box, page: PageElements) -> Optional[ChartElement]:
    chart_type = str(item.get("type", "")).strip().lower()
    if chart_type not in CHART_TYPES:
        return None

    chart_box = _parse_bbox(item.get("bbox"), page) or box
    if chart_box is None:
        return None
    chart_box = _snap_chart_box(chart_box, page)

    categories = [
        str(c).strip() for c in (item.get("categories") or []) if str(c).strip()
    ]
    if len(categories) < 2:
        return None

    series: List[ChartSeries] = []
    for raw in item.get("series") or []:
        if not isinstance(raw, dict):
            continue
        values: List[float] = []
        broken = False
        for v in raw.get("values") or []:
            number = _to_float(v)
            if number is None:
                broken = True
                break
            values.append(number)
        if broken or len(values) != len(categories):
            continue
        series.append(ChartSeries(name=str(raw.get("name") or "").strip(), values=values))
    if not series:
        return None

    source = page.source_image_path or page.image_path
    background, text_color, accents = _region_colors(source, chart_box)
    return ChartElement(
        box=chart_box,
        chart_type=chart_type,
        categories=categories,
        series=series,
        title=str(item.get("title") or "").strip()[:80],
        background_color=background,
        text_color=text_color,
        series_colors=accents[: max(1, len(series))],
    )


def apply_vision(page: PageElements, data: dict) -> Tuple[int, int, int]:
    """Merge a model reply into the page. Returns (roles, fixes, charts)."""
    role_count = 0
    fix_count = 0
    chart_count = 0

    for item in data.get("texts") or []:
        if not isinstance(item, dict):
            continue
        index = item.get("i")
        if not isinstance(index, int) or not 0 <= index < len(page.texts):
            continue
        text = page.texts[index]

        role = str(item.get("role", "")).strip().lower()
        if role in ROLE_WHITELIST:
            text.role = role
            role_count += 1

        fixed = item.get("fixed")
        if isinstance(fixed, str) and _plausible_fix(text.text, fixed):
            text.original_text = text.text
            text.text = fixed.strip()
            fix_count += 1

    for item in data.get("charts") or []:
        if not isinstance(item, dict):
            continue
        hint = None
        index = item.get("r")
        if isinstance(index, int) and 0 <= index < len(page.images):
            hint = page.images[index].box
        chart = _build_chart(item, hint, page)
        if chart is None:
            continue
        # Do not add the same chart twice.
        if any(_overlap_ratio(existing.box, chart.box) > 0.6 for existing in page.charts):
            continue
        page.charts.append(chart)
        # Any detected bitmap region covered by this chart must not be pasted.
        for image in page.images:
            if _overlap_ratio(image.box, chart.box) >= 0.5:
                image.converted_to_chart = True
        chart_count += 1

    if role_count or chart_count:
        page.role_source = "vision"
    return role_count, fix_count, chart_count


def _cache_key(image_path: str, model: str, page: PageElements) -> str:
    digest = hashlib.sha1()
    with open(image_path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    digest.update(model.encode("utf-8"))
    digest.update(PROMPT_VERSION.encode("utf-8"))
    # The reply is keyed by text index, so any change in detected lines
    # invalidates the cache as well.
    digest.update("|".join(text.text for text in page.texts).encode("utf-8"))
    digest.update(str(len(page.images)).encode("utf-8"))
    return digest.hexdigest()


def enhance_page(
    page: PageElements, client: VisionClient, cache_dir: Optional[str] = None
) -> Tuple[int, int, int]:
    """Run one vision pass over a page.

    Results are cached by rendered-image hash so repeated runs are free.
    """
    source = page.source_image_path or page.image_path
    data: dict
    cached = None
    cache_file = None
    if cache_dir:
        cache_file = Path(cache_dir) / f"{_cache_key(source, client.model, page)}.json"
        if cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                cached = data
            except Exception:
                cached = None

    if cached is None:
        prompt = build_prompt(page)
        data = client.chat_json(prompt, source, system=SYSTEM_PROMPT)
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    return apply_vision(page, data)


def enhance_pages(
    pages: List[PageElements],
    client: VisionClient,
    cache_dir: Optional[str] = None,
    concurrency: int = 3,
) -> Tuple[List[str], Dict[str, int]]:
    """Enhance every page concurrently. Failures degrade to local heuristics."""
    warnings: List[str] = []
    totals = {"roles": 0, "fixes": 0, "charts": 0}

    def work(page: PageElements):
        return page, enhance_page(page, client, cache_dir)

    workers = max(1, min(concurrency, len(pages) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(work, page) for page in pages]
        for future in futures:
            try:
                _, (roles, fixes, charts) = future.result()
                totals["roles"] += roles
                totals["fixes"] += fixes
                totals["charts"] += charts
            except VisionError as exc:
                warnings.append(f"vision: {exc}")
            except Exception as exc:
                warnings.append(f"vision: {type(exc).__name__}: {exc}")

    return warnings, totals
