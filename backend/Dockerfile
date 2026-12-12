FROM python:3.12-slim

# 国内服务器可传入镜像源，例如 https://mirrors.aliyun.com/pypi/simple
ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 依据 uv.lock 导出锁定版本的依赖清单，再用 pip 从镜像源安装（uv 自身会固定走 lock 里记录的 pypi 地址，无法换源）
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir -i "$PIP_INDEX_URL" uv==0.9.26 \
    && uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/requirements.txt \
    && pip install --no-cache-dir -i "$PIP_INDEX_URL" -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt \
    && pip uninstall -y uv

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
