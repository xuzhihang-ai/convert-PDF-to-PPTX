"""FastAPI 在线 Demo：上传 PDF，下载可编辑 PPTX。

面向公网部署，带有必要的资源约束：
- 单文件 ≤ 20MB，页数 ≤ 15 页
- 同一时间只处理一个任务，避免 2G 内存实例被并发压垮
- 单次转换 240 秒超时
- 上传内容只落在临时目录，转换结束即删除
"""

import asyncio
import tempfile
import uuid
from pathlib import Path

import pymupdf
from fastapi import BackgroundTasks, FastAPI, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .config import load_settings
from .converter.pipeline import convert_pdf

app = FastAPI(title="PDF2PPTX Demo", version="0.3.0")
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

MAX_UPLOAD_MB = 20
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_PAGES = 15
CONVERT_TIMEOUT = 240

# 单实例只放行一个转换任务，第二个请求直接返回 429。
_slot = asyncio.Semaphore(1)

INDEX_HTML = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>PDF → 可编辑 PPTX</title>
  <style>
    body { font-family: -apple-system, "Microsoft YaHei", sans-serif; max-width: 760px;
           margin: 48px auto; color: #1f2937; background: #f8fafc; padding: 0 20px; }
    h1 { color: #0f4c81; margin-bottom: 6px; }
    .lead { color: #475569; margin-top: 0; }
    form { background: #fff; padding: 28px; border: 1px solid #e2e8f0; border-radius: 12px; }
    label { display: block; margin: 14px 0 6px; font-weight: 600; font-size: 14px; }
    input, select, button { font: inherit; padding: 8px 12px; border-radius: 6px;
                            border: 1px solid #cbd5e1; box-sizing: border-box; }
    button { background: #0f4c81; color: white; border: none; cursor: pointer;
             margin-top: 22px; padding: 11px 22px; font-weight: 600; }
    button:hover { background: #0d3f6b; }
    .hint { color: #64748b; font-size: 13px; }
    .row { display: flex; gap: 16px; flex-wrap: wrap; }
    .row > div { flex: 1; min-width: 160px; }
    .notice { background: #fffbeb; border: 1px solid #fde68a; color: #92400e;
              padding: 12px 14px; border-radius: 8px; font-size: 13px; margin-top: 18px; }
    .limits { display: flex; gap: 20px; flex-wrap: wrap; margin: 14px 0 0; padding: 0;
              list-style: none; color: #475569; font-size: 13px; }
    .limits li::before { content: "·"; margin-right: 6px; color: #0f4c81; font-weight: 700; }
  </style>
</head>
<body>
  <h1>PDF → 可编辑 PPTX</h1>
  <p class="lead">上传 PDF，下载文字可编辑、图片可独立移动、图表和表格为原生对象的 PPTX。</p>
  <form action="/convert" method="post" enctype="multipart/form-data">
    <label>PDF 文件</label>
    <input type="file" name="file" accept="application/pdf" required>
    <ul class="limits">
      <li>单文件 ≤ 20MB</li>
      <li>≤ 15 页</li>
      <li>10 页约需 2～3 分钟</li>
    </ul>
    <div class="row">
      <div>
        <label>版面理解（视觉模型）</label>
        <select name="enhance">
          <option value="auto">auto（有密钥时启用）</option>
          <option value="on">on（强制启用）</option>
          <option value="off">off（纯本地 OCR，更快）</option>
        </select>
      </div>
      <div>
        <label>图表还原</label>
        <select name="charts">
          <option value="native">native（可编辑图表）</option>
          <option value="image">image（保留图片）</option>
        </select>
      </div>
      <div>
        <label>表格还原</label>
        <select name="tables">
          <option value="native">native（可编辑表格）</option>
          <option value="off">off（保留图片）</option>
        </select>
      </div>
    </div>
    <div class="row">
      <div>
        <label>渲染 DPI</label>
        <input type="number" name="dpi" value="150" min="72" max="300" style="width:100%">
      </div>
      <div>
        <label>&nbsp;</label>
        <label style="font-weight:400"><input type="checkbox" name="background" value="true" checked> 保留整页背景图</label>
      </div>
    </div>
    <button type="submit">转换并下载</button>
    <div class="notice">
      转换过程会把页面图像发送到第三方视觉模型接口做版面理解，<strong>请勿上传涉密或敏感材料</strong>。
      上传文件在转换结束后立即删除，服务器不留存。
    </div>
  </form>
</body>
</html>
"""


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


def _cleanup(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return INDEX_HTML


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "max_mb": MAX_UPLOAD_MB, "max_pages": MAX_PAGES}


@app.post("/convert")
async def convert(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    dpi: int = Form(150),
    backend: str = Form("local"),
    background: bool = Form(True),
    enhance: str = Form("auto"),
    charts: str = Form("native"),
    tables: str = Form("native"),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        return _error(400, "只支持 PDF 文件")

    # 分块读取，超过上限立即中断，避免大文件把内存吃满。
    buf = bytearray()
    while True:
        chunk = await file.read(1 << 20)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > MAX_UPLOAD_BYTES:
            return _error(413, f"文件超过 {MAX_UPLOAD_MB}MB 上限，请压缩后重试")
    if not buf:
        return _error(400, "文件为空")

    try:
        with pymupdf.open(stream=bytes(buf), filetype="pdf") as doc:
            page_count = doc.page_count
    except Exception:
        return _error(400, "PDF 解析失败，请确认文件未损坏或未加密")
    if page_count == 0:
        return _error(400, "PDF 没有可转换的页面")
    if page_count > MAX_PAGES:
        return _error(400, f"共 {page_count} 页，超过 {MAX_PAGES} 页上限")

    if _slot.locked():
        return _error(429, "当前有任务正在转换，请等待完成后再试")

    async with _slot:
        try:
            settings = load_settings()
            settings.dpi = max(72, min(300, dpi))
            settings.backend = backend
            settings.include_background = background
            settings.vision_mode = enhance if enhance in ("auto", "on", "off") else "auto"
            settings.charts_mode = charts if charts in ("native", "image") else "native"
            settings.tables_mode = tables if tables in ("native", "off") else "native"

            with tempfile.TemporaryDirectory(prefix="pdf2pptx-upload-") as td:
                src = Path(td) / "input.pdf"
                src.write_bytes(bytes(buf))
                out = OUTPUT_DIR / f"demo-{uuid.uuid4().hex}.pptx"
                result = await asyncio.wait_for(
                    run_in_threadpool(convert_pdf, str(src), str(out), settings),
                    timeout=CONVERT_TIMEOUT,
                )
        except asyncio.TimeoutError:
            return _error(504, f"转换超时（超过 {CONVERT_TIMEOUT} 秒），请减少页数或将版面理解设为 off 后重试")
        except Exception as exc:  # noqa: BLE001 - 需要把失败原因回给用户
            return _error(500, f"转换失败：{exc}")

    background_tasks.add_task(_cleanup, out)
    text_count = sum(len(p.texts) for p in result.pages)
    chart_count = sum(len(p.charts) for p in result.pages)
    table_count = sum(len(p.tables) for p in result.pages)
    return FileResponse(
        str(out),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=f"{Path(file.filename).stem}.pptx",
        headers={
            "X-Text-Objects": str(text_count),
            "X-Native-Charts": str(chart_count),
            "X-Native-Tables": str(table_count),
        },
    )
