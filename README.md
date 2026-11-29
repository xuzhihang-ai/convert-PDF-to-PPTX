# PDF → 可编辑 PPTX 转换框架

把 PDF 每页还原成**文字可独立编辑、图片可独立选择、图表和表格可原生编辑**的 PPTX。

两条取数路径自动切换：

- **有文字层的 PDF**：直接读文本层的字符框、字号、颜色、字体，跳过 OCR，坐标和字号都是精确值。
- **扫描 / 图片型 PDF**：渲染页面 + RapidOCR 识别，再用视觉模型补语义。

核心思路是**坐标与语义分离**：坐标来自文本层、OCR 和区域检测，视觉模型只负责判断「这段文字是什么角色」「这张图里有哪些数据」，因此模型定位有偏差也不会让元素漂移。

## 当前状态

- **在线 Demo 已部署**：<http://111.231.10.129:8000>　（2 核 2G 云服务器，Docker 运行，上传 PDF 直接下载 PPTX；考核结束后可能下线，本地启动方式见「快速开始」）
- 已按「只测 1 套 PDF」搭建并跑通。
- 测试素材：`samples/测试3.pdf`（郑州莱奥特科技「柯幻熊猫 AI 智能体」画册，10 页，图片型 PDF，无文字层）。
- 已接入 HR 提供的 OpenAI 兼容接口，用于版面理解与图表数据抽取。
- 无密钥时自动降级为纯本地流程（RapidOCR + 启发式规则），仍可出稿。
- 支持 PDF 文本层直读、原生可编辑图表、原生可编辑表格；扫描页的表格用网格线检测还原。

## 目录结构

```text
pdf2pptx-studio/
├── app/
│   ├── cli.py                      # 命令行入口
│   ├── config.py                   # 配置（环境变量 + .env）
│   ├── main.py                     # FastAPI 在线 Demo
│   ├── models.py                   # 元素数据结构
│   └── converter/
│       ├── pipeline.py             # 转换总流程
│       ├── render.py               # PDF → 页面图片 + 文本层 + 表格结构
│       ├── textlayer.py            # 文本层 span → 可编辑文本对象
│       ├── fonts.py                # PDF 字体名 → 本机可用字体
│       ├── layout.py               # 文本层优先，OCR 兜底 + 区域检测
│       ├── tables.py               # 表格识别（文本层 / 扫描网格线）
│       ├── background.py           # 背景文字擦除 / 图表表格区域抹除
│       ├── ocr/
│       │   ├── base.py             # OCR 后端抽象
│       │   ├── local.py            # RapidOCR 本地后端（默认）
│       │   └── cloud.py            # 通用云端 OCR 占位
│       ├── vision/
│       │   ├── client.py           # OpenAI 兼容视觉客户端
│       │   └── analyzer.py         # 版面角色 / 图表数据抽取
│       └── builders/
│           └── pptx_builder.py     # 生成可编辑 PPTX（原生图表 + 原生表格）
├── samples/                        # 测试 PDF（含第三方文档，不入库）
├── output/                         # 转换产物
├── docs/
│   └── 还原情况说明.md             # 各元素类型还原情况与无法还原的内容
├── tests/
│   ├── make_fixtures.py            # 生成文本层 / 扫描表格测试 PDF
│   ├── test_smoke.py
│   ├── test_vision_parse.py
│   ├── test_text_tables.py
│   └── verify_editable.py          # 可编辑性验证报告
├── .env.example
├── .dockerignore
├── Dockerfile                      # 部署镜像（内含国内 apt / pip 镜像源）
├── requirements.txt                # 直接依赖（版本范围）
├── requirements-lock.txt           # 完整依赖锁定（推荐用于复现）
└── README.md
```

## 快速开始

```bash
# 1. 安装依赖（Python 3.13 实测通过；推荐用锁定版本保证可复现）
python -m venv .venv
.venv/Scripts/activate            # Windows
pip install -r requirements-lock.txt
# 仅装直接依赖、不锁版本：pip install -r requirements.txt

# 2. 配置视觉模型（可选，不配也能跑）
cp .env.example .env
# 编辑 .env，填入 VISION_API_KEY

# 3. 命令行转换
python -m app.cli convert samples/测试3.pdf -o output/测试3.pptx

# 4. 不保留整页背景图（纯可编辑对象模式）
python -m app.cli convert samples/测试3.pdf -o output/测试3_editable.pptx --no-background

# 5. 重新生成可编辑性验证报告
python tests/verify_editable.py

# 6. 启动在线 Demo
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# 浏览器打开 http://127.0.0.1:8000

# 7.（可选）生成文本层 / 扫描表格测试件并验证表格链路
python tests/make_fixtures.py
python -m app.cli convert tests/fixtures/text_layer.pdf -o output/text_layer.pptx --enhance off
python -m app.cli convert tests/fixtures/scanned_table.pdf -o output/scanned_table.pptx --enhance off
```

### 公网部署（Docker）

以下步骤针对一台全新的 Ubuntu 22.04 / 24.04、2 核 2G、已放行 8000 端口的云服务器。命令里的 `sudo` 不能省：`ubuntu` 是普通用户，写 `/etc` 和访问 Docker 套接字都需要提权。

```bash
# 1. 安装 Docker —— 用 Ubuntu 官方源，不要用 get.docker.com 一键脚本
#    国内直连该脚本常报 curl: (35) Recv failure: Connection reset by peer
sudo apt-get update && sudo apt-get install -y docker.io
sudo systemctl enable --now docker
docker --version

# 2. 配镜像加速：不配的话拉 python:3.13-slim 会超时
sudo mkdir -p /etc/docker
echo '{"registry-mirrors":["https://mirror.ccs.tencentyun.com"]}' | sudo tee /etc/docker/daemon.json
sudo systemctl restart docker

# 3. 增加 2G swap：2G 内存实例跑 OCR 峰值接近 1G，构建阶段也容易被 OOM 杀掉
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h

# 4. 获取代码
git clone https://github.com/xuzhihang-ai/convert-PDF-to-PPTX.git
cd convert-PDF-to-PPTX

# 5. 配置密钥（只写在服务器上，.env 已被 .gitignore 排除，不会进仓库）
cat > .env <<'EOF'
VISION_BASE_URL=https://www.cnxmai.com
VISION_API_KEY=在此填入密钥
VISION_MODEL=gpt-6.2-sol
VISION_CONCURRENCY=2
EOF

# 6. 构建（5～10 分钟，要下 400MB 左右依赖）
sudo docker build -t pdf2pptx .

# 7. 启动
sudo docker run -d --name pdf2pptx --restart unless-stopped \
  -p 8000:8000 --env-file .env -m 1600m pdf2pptx

# 8. 验证
sleep 20
sudo docker ps                        # 状态应为 Up (healthy)
curl -s http://127.0.0.1:8000/health  # 期望 {"status":"ok","max_mb":20,"max_pages":15}
```

访问 `http://<公网IP>:8000`。国内服务器使用非 80 端口，无需备案。

**实际部署时踩到的四个坑，记录下来避免重复：**

1. **`get.docker.com` 一键脚本在国内服务器上必失败**，报 `curl: (35) Recv failure: Connection reset by peer`。它的 `--mirror Aliyun` 只是给脚本内部使用，`curl` 那一步照样直连 Docker 官方站。改用 `apt-get install docker.io` 一条命令解决。
2. **所有命令都要带 `sudo`**。漏了会依次出现 `mkdir: cannot create directory '/etc/docker': Permission denied` 和 `permission denied while trying to connect to the docker API at unix:///var/run/docker.sock`。想省掉 `sudo` 可执行 `sudo usermod -aG docker $USER && newgrp docker`。
3. **基础镜像内的 apt 源走 `deb.debian.org`，国内只有几十 KB/s**。`python:3.13-slim` 是 Debian 系统，`apt-get update` 光拉 9.6MB 包索引就要好几分钟，看起来像卡死。Dockerfile 里已把源替换为清华镜像，自行修改时请保留这一步。日志里出现 `deb.debian.org` 或 `trixie` 是**容器内的 Debian**，与宿主机 Ubuntu 无关，不需要处理宿主机的源。
4. **构建不要直接挂在 VNC / SSH 前台**。会话中断会让构建前功尽弃，建议先 `sudo apt-get install -y tmux && tmux new -s build`，断了用 `tmux attach -t build` 接回来。

日常运维：

```bash
sudo docker logs -f pdf2pptx                 # 看日志
sudo docker restart pdf2pptx                 # 重启（不会重新读取 .env）
sudo docker stop pdf2pptx && sudo docker rm pdf2pptx   # 停止并删除

# 改完 .env 必须重建容器：--env-file 只在创建时读取，restart 不会加载新值
sudo docker rm -f pdf2pptx && sudo docker run -d --name pdf2pptx \
  --restart unless-stopped -p 8000:8000 --env-file .env -m 1600m pdf2pptx

# 更新代码后重建
git pull && sudo docker build -t pdf2pptx . && \
  sudo docker rm -f pdf2pptx && sudo docker run -d --name pdf2pptx \
  --restart unless-stopped -p 8000:8000 --env-file .env -m 1600m pdf2pptx
```

**Demo 的资源约束**（`app/main.py` 内置，不需要额外配置）：

| 限制 | 值 | 原因 |
| --- | --- | --- |
| 单文件大小 | 20 MB | 防止大文件占满内存 |
| 页数 | 15 页 | 控制单次转换时长与 API 消耗 |
| 并发 | 1 | 2G 内存实例只能同时跑一个转换 |
| 单次超时 | 240 秒 | 超时返回 504，提示降低页数或关闭视觉增强 |

上传文件只写入临时目录，转换结束立即删除；输出 PPTX 在下载完成后删除。服务器不保留任何用户文件。

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--enhance auto\|on\|off` | 视觉增强开关。`auto` 表示有密钥就启用，默认 |
| `--vision-model` | 覆盖模型名，默认 `gpt-6.2-sol` |
| `--charts native\|image` | `native` 把图表重建为可编辑图表，`image` 保留图片 |
| `--tables native\|off` | `native` 把表格重建为可编辑表格，`off` 保留图片 |
| `--text-layer auto\|off` | `auto` 优先读 PDF 文本层，`off` 强制走 OCR |
| `--no-background` | 不保留整页背景 |
| `--no-vision-cache` | 忽略缓存，强制重新调用接口 |
| `--dpi` | 渲染分辨率，默认 150 |

## 当前实测结果

`samples/测试3.pdf`（10 页）跑通结果：

| 产物 | 说明 | 文本框 | 图片对象 | 原生图表 | 原生表格 |
| --- | --- | --- | --- | --- | --- |
| `output/测试3.pptx` | 视觉保真版，保留整页背景 | 142 | 33（含 10 张背景） | 2 | 0（原稿无表格） |
| `output/测试3_editable.pptx` | 纯结构化版，无整页背景 | 142 | 23（全部为裁切图片） | 2 | 0 |
| `output/text_layer.pptx` | 文本层 + 表格样例 | 5 | 1（整页背景） | 0 | 1 |
| `output/scanned_table.pptx` | 扫描页网格表格样例 | 7 | 1（整页背景） | 0 | 1 |
| `output/可编辑性验证.md` | 逐页对象统计与还原说明 | — | — | — | — |

文本层样例可以验证精度：源 PDF 的标题 32pt、正文 15pt，转出的 PPTX 仍是 32pt / 15pt，表格单元格 13pt，颜色为源文件的 `#0D3373`，不是估算值。

视觉增强一次跑完 10 页约 2～3 分钟（并发 3；命中缓存后约 1 分钟，主要是本地 OCR 耗时）。单页约 700～900 tokens。

## 视觉增强做什么

启用后，每页图片连同 OCR 文本清单一起发给视觉模型，要求它只返回 JSON：

```json
{
  "texts": [{"i": 0, "role": "title", "fixed": "纠错后的文字"}],
  "charts": [{"r": 3, "type": "line", "bbox": [8, 33, 48, 68],
              "categories": ["2023", "2024"], "series": [{"name": "规模", "values": [320, 680]}]}]
}
```

模型负责三件事：

1. **文字角色**：`title` / `subtitle` / `heading` / `body` / `caption` / `page_number` / `label`，用于加粗和图表文字归属判断。
2. **OCR 纠错**：只在明显错字时返回 `fixed`，本地还会校验字数变化不超过 2 字，防止模型改写原文。
3. **图表数据**：识别图表类型、分类名、数值，以及图表绘图区的百分比位置。

本地只信任它的语义，不信任坐标：

- 文字坐标仍用 OCR 的像素框；
- 图表框以模型给的 `bbox` 为初值，再用**图表标题的底边**和**图注的顶边**去吸附校正，避免切掉网格顶部；
- 模型改写的文字若字数异常，直接丢弃。

## 文本层优先

有文字层的 PDF 直接读 `page.get_text("dict")`，不走 OCR：

- **精确坐标**：每个字符框来自 PDF，不需要 OCR 猜位置。
- **精确字号**：span 的 `size` 就是设计稿字号，按页面比例换算成 pt。横版页面用标准画布（16:9 用 13.333in、4:3 用 10in），13.33in 宽的 PDF 会 1:1 映射，字号保持不变。
- **精确颜色**：span 自带 sRGB 值，不依赖从背景采样。
- **字体映射**：`ABCDEF+SourceHanSansCN-Bold` 这类嵌入子集名会映射到本机可用字体（雅黑 / 黑体 / 宋体 / Arial…），避免 PowerPoint 随意替换导致换行错位。
- **粗体 / 斜体 / 旋转**：从字体名、span flags 和 `dir` 向量还原；旋转 90° 的文字会交换宽高后按中心旋转。

判断一页是否走文本层：可打印字符数 ≥ 24 且非法字符 < 5%，否则退回 OCR。这样「只有页脚一行字」的页面仍会 OCR，不会漏掉整页图片里的文字。

## 原生表格还原

`--tables native`（默认）时，表格是 `add_table` 生成的原生表格：

- **文本层 PDF**：用 PyMuPDF `find_tables()` 直接拿单元格网格和文字，行列宽高按原表比例还原。
- **扫描 PDF**：形态学提取横竖网格线，投影出列边界和行边界，再把 OCR 文本按中心点落进单元格。
- **表头底色**：检测首行底色，保留浅色表头带。
- **边框**：`python-pptx` 没有边框 API，直接写 `a:lnL/lnR/lnT/lnB`，颜色由文字色与背景色混合得到。
- **去重**：落进单元格的文字不再生成独立文本框；表格区域的位图也不再贴回页面。
- **背景清理**：表格区域整块从背景图抹掉，避免原生表格与原图网格线叠成双线。

少于 2 行 2 列、或单元格几乎没有文字的网格会被放弃，避免把装饰性边框误判成表格。

## 原生图表还原

`--charts native` 时，图表不再是一张图片，而是 `add_chart` 生成的原生图表对象：

- **可编辑数据**：PowerPoint / WPS 里右键「编辑数据」可改分类名和数值，图表立即重绘。
- **背景抹除**：先把背景图上的图表区域整块抹掉（逐行用左右两侧颜色插值填充），否则原图线条会和原生图表叠成两层。
- **配色采样**：图表区背景色、文字色、系列色从原图对应区域采样，避免出现刺眼的白底方块。
- **文字去重**：落在图表框内的刻度数字、数据标签不再单独生成文本框，交给图表自己绘制；图表标题和图注保留为文本框。
- **条形图方向**：PowerPoint 横向条形图默认从下往上排，生成时反转分类顺序，保持与设计稿一致。

识别不准确时（模型给不出完整数值）不会硬猜，该图表自动回退为图片对象。

## 视觉还原处理

- **去重影**：先擦除背景图上的原文字（浅色平坦背景按周边颜色填充，深色/复杂背景用 OpenCV inpainting），再叠加可编辑文字。文本层页面的擦除框是精确字符框，比 OCR 更干净。
- **字号校准**：文本层直接用 PDF 字号；扫描页按渲染 DPI 把 OCR 行高换算成 pt（约 0.84 × 行高），不把像素高度直接当字号。
- **禁止误换行**：OCR 每行文字单独成框，文本框关闭自动换行，避免图表数字（如 `1,680`）被拆成两行。
- **图层顺序**：背景 → 图片 → 图表 → 文字，文字始终在最上层。
- **文字颜色**：从文本框外围背景取对比色，避免把白底深色字误判成白色。
- **无背景版适配**：关掉背景后页面是白底，从深色背景采样出来的浅色文字会自动转深，否则白字会消失。
- **碎片过滤**：细长的边框碎片、通栏的页眉页脚装饰条不再作为独立图片输出，避免页面上散落杂线。
- **OCR 去重**：同一行被识别成两个重叠框时只保留置信度高的一个，防止文字叠影。

## 配置项

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `VISION_BASE_URL` | `https://www.cnxmai.com` | 兼容 OpenAI 的接口地址 |
| `VISION_API_KEY` | 空 | 为空时 `--enhance auto` 自动降级本地 |
| `VISION_MODEL` | `gpt-6.2-sol` | 视觉模型名 |
| `VISION_CONCURRENCY` | `3` | 并发页数 |
| `VISION_CACHE_DIR` | `.cache/vision` | 结果缓存目录，按图片哈希命中 |
| `CHARTS_MODE` | `native` | `native` / `image` |
| `TABLES_MODE` | `native` | `native` / `off` |
| `TEXT_LAYER_MODE` | `auto` | `auto` / `off` |
| `TEXT_LAYER_MIN_CHARS` | `24` | 少于此字符数的页面改走 OCR |

接口按 OpenAI 标准调用：`POST {base}/v1/chat/completions`，`Authorization: Bearer <key>`，图片以 base64 data URL 放在 `image_url` 里。

## 切换到其他云端 OCR（可选）

如果需要独立的 OCR 服务而不是视觉模型，设置：

```bash
export IMAGE_API_URL="https://example.com/ocr"
export IMAGE_API_KEY="your-key"
python -m app.cli convert samples/测试3.pdf -o output/测试3_cloud.pptx --backend cloud
```

接口约定（`app/converter/ocr/cloud.py`）：

- 请求：`POST`，`Content-Type: application/json`，`Authorization: Bearer <IMAGE_API_KEY>`
- Body：`{"image": "<base64 png>", "language": "ch"}`
- 响应：`{"results": [{"box": [x1, y1, x2, y2], "text": "文字", "score": 0.95}]}`

接口格式不同时，只改 `cloud.py` 里的请求/响应映射，其余管线不用动。

## 可编辑性说明

- **文字**：文本层页面按字符 span 还原，字号、颜色、字体、粗细都来自源文件；扫描页用 OCR 框定位。两者都写成独立文本框，可选中、修改、移动。
- **图片**：版面分析识别出的较大图形区域裁切为独立图片对象，可单独移动缩放。
- **图表**：原生图表对象，可编辑数据、改类型、换配色。
- **表格**：原生表格对象，可改单元格文字、增删行列、改边框和底色。
- **背景**：默认保留整页背景以保证视觉；`--no-background` 可关闭，仅保留结构化对象。

## 交付清单对照

- [x] 转换工具核心管线
- [x] 本地 OCR 后端（无密钥可用）
- [x] PDF 文本层直读（精确字号 / 颜色 / 字体）
- [x] 视觉增强后端（版面角色 + 图表数据）
- [x] 原生可编辑图表
- [x] 原生可编辑表格（文本层 + 扫描网格线两条路径）
- [x] CLI
- [x] 本地 Web Demo（上传 / 下载，含视觉增强、图表、表格选项）
- [x] 可编辑性验证材料（`output/可编辑性验证.md`）
- [x] 元素还原情况说明（`docs/还原情况说明.md`）
- [x] 测试 PDF 产物（1 套，按 HR 通知）
- [x] 依赖版本锁定（`requirements-lock.txt`）
- [x] GitHub 仓库与 README 提交
- [x] 正式在线 Demo 部署（<http://111.231.10.129:8000>）

## 注意事项

- **不要把密钥写进代码或提交到公开仓库**。`.env` 已在 `.gitignore` 中，仓库里只保留 `.env.example`。
- 视觉接口是第三方中转，请求内容会经过它转发，不要用它处理敏感资料。
- 视觉结果按图片哈希缓存在 `.cache/vision/`，同一份 PDF 重复转换不会重复计费。
- 图片型 PDF 的还原质量依赖 OCR；复杂插画、流程图仍以独立图片对象保留。
