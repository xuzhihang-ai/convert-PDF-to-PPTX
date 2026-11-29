# PDF → 可编辑 PPTX 在线 Demo
# 构建：docker build -t pdf2pptx .
# 运行：docker run -d --name pdf2pptx -p 8000:8000 --env-file .env -m 1600m pdf2pptx

FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VISION_CACHE_DIR=/app/.cache/vision

# OpenCV 运行所需的两个最小系统库；不装会在 import cv2 时直接报错。
# 先把 Debian 官方源换成清华镜像：国内直连 deb.debian.org 常年几十 KB/s，
# 光拉 9.6MB 包索引就要好几分钟，换源后十几秒跑完。
RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g' \
        /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null; \
    apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 依赖单独一层，代码改动不会触发重新安装。
COPY requirements-lock.txt ./
RUN pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements-lock.txt

COPY app ./app

RUN mkdir -p output .cache/vision

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"

# 单 worker：一是 2G 内存扛不住多进程，二是并发控制在应用内用信号量实现。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
