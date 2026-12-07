# HAF Master Server — Dockerfile (Phase 5)
# 仅部署主控服务端（master/），Agent 节点运行在 Windows 宿主机上

FROM python:3.11-slim

WORKDIR /app

# 系统依赖（OpenCV headless + curl for healthcheck）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*

# 先复制依赖文件，利用 Docker 层缓存
COPY requirements.txt .

# 安装 Python 依赖（排除 Windows 专属包）
RUN pip install --no-cache-dir \
    "pydantic>=2.0" \
    "pyyaml>=6.0" \
    "numpy>=1.24" \
    "fastapi>=0.110" \
    "uvicorn[standard]>=0.29" \
    "websockets>=12.0" \
    "anthropic>=0.25" \
    "httpx>=0.27" \
    "python-dotenv>=1.0" \
    opencv-python-headless psutil rapidocr-onnxruntime

# 复制项目代码
COPY shared/    ./shared/
COPY master/    ./master/
COPY training/  ./training/
COPY skill_library/ ./skill_library/
COPY profiles/  ./profiles/
COPY dashboard/ ./dashboard/
COPY biz_center/ ./biz_center/
COPY rdp_center/__init__.py ./rdp_center/
COPY rdp_center/sdk/ ./rdp_center/sdk/
COPY rdp_center/core/__init__.py rdp_center/core/models.py rdp_center/core/window_calibrator.py ./rdp_center/core/

# 创建数据目录
RUN mkdir -p training/data skill_library/data models

# 对外暴露端口
EXPOSE 8765

# 启动主控服务器
CMD ["python", "-m", "master.server"]
