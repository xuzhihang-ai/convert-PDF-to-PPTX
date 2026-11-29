"""Map PDF font names onto fonts that actually exist on Windows.

A PDF usually embeds a subset font whose PostScript name is useless on the
viewer's machine (``ABCDEF+SourceHanSansCN-Bold``). Writing that name into the
PPTX makes PowerPoint substitute an arbitrary font, so glyph widths and line
breaks drift. This module keeps the look close with a small allow-list.
"""

import re
from typing import Tuple

# Subset prefix added by most PDF producers: six uppercase letters + '+'.
_SUBSET = re.compile(r"^[A-Z]{6}\+")

_CJK_FONTS = [
    ("yahei", "Microsoft YaHei"),
    ("微软雅黑", "Microsoft YaHei"),
    ("sourcehansans", "Microsoft YaHei"),
    ("source han", "Microsoft YaHei"),
    ("notosanscjk", "Microsoft YaHei"),
    ("noto sans cjk", "Microsoft YaHei"),
    ("pingfang", "Microsoft YaHei"),
    ("hiragino", "Microsoft YaHei"),
    ("stheiti", "Microsoft YaHei"),
    ("heiti", "SimHei"),
    ("simhei", "SimHei"),
    ("黑体", "SimHei"),
    ("simsun", "SimSun"),
    ("songti", "SimSun"),
    ("宋体", "SimSun"),
    ("nsimsun", "SimSun"),
    ("kaiti", "KaiTi"),
    ("simkai", "KaiTi"),
    ("楷体", "KaiTi"),
    ("fangsong", "FangSong"),
    ("仿宋", "FangSong"),
    ("dengxian", "DengXian"),
    ("等线", "DengXian"),
    ("microsoft jhenghei", "Microsoft JhengHei"),
]

_LATIN_FONTS = [
    ("arial", "Arial"),
    ("helvetica", "Arial"),
    ("liberationsans", "Arial"),
    ("calibri", "Calibri"),
    ("segoe", "Segoe UI"),
    ("tahoma", "Tahoma"),
    ("verdana", "Verdana"),
    ("georgia", "Georgia"),
    ("times", "Times New Roman"),
    ("cambria", "Cambria"),
    ("courier", "Courier New"),
    ("consolas", "Consolas"),
]


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" for ch in text)


def clean_font_name(raw: str) -> str:
    name = _SUBSET.sub("", (raw or "").strip())
    # Drop style suffixes so the family can be matched.
    name = re.sub(r"[-,_](bold|italic|oblique|regular|light|medium|black)$", "", name, flags=re.I)
    return name.strip()


def resolve_font(raw: str, text: str) -> str:
    """Return a font family that is safe to embed in a PPTX."""
    name = clean_font_name(raw).lower()
    compact = name.replace(" ", "")
    for needle, family in _CJK_FONTS:
        if needle in name or needle.replace(" ", "") in compact:
            return family
    for needle, family in _LATIN_FONTS:
        if needle in name:
            return family
    return "Microsoft YaHei" if _has_cjk(text) else "Arial"


def is_bold_font(raw: str, flags: int = 0) -> bool:
    # Check the raw name: clean_font_name() strips the weight suffix.
    name = (raw or "").lower()
    if any(token in name for token in ("bold", "heavy", "black", "semibold")):
        return True
    if "light" in name or "thin" in name:
        return False
    # PyMuPDF span flags: bit 4 (16) marks a bold font.
    return bool(flags & 16)


def is_italic_font(raw: str, flags: int = 0) -> bool:
    name = (raw or "").lower()
    if "italic" in name or "oblique" in name:
        return True
    # Bit 1 (2) marks an italic font.
    return bool(flags & 2)


def font_traits(raw: str, flags: int = 0) -> Tuple[bool, bool]:
    return is_bold_font(raw, flags), is_italic_font(raw, flags)
