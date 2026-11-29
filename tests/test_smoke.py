import tempfile
from pathlib import Path

from app.converter.render import render_pdf

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "测试3.pdf"


def test_render_sample_pdf():
    if not SAMPLE.exists():
        return

    with tempfile.TemporaryDirectory() as td:
        pages = render_pdf(str(SAMPLE), td, dpi=72)
        # Files only exist inside the temporary directory scope.
        assert len(pages) == 10
        assert all(Path(p["path"]).exists() for p in pages)
