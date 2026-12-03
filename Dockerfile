# 两个目标共享锁定的 Python 与依赖，镜像构建上下文为仓库根目录。
FROM python:3.13.9-slim AS base
WORKDIR /code
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements-lock.txt .
RUN pip install --no-cache-dir -r requirements-lock.txt
COPY config ./config
COPY shared ./shared

FROM base AS model
COPY services/model ./services/model
EXPOSE 8001
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=6 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8001/health')"
CMD ["python", "-m", "uvicorn", "app.main:app", "--app-dir", "services/model", "--host", "0.0.0.0", "--port", "8001"]

FROM base AS app
COPY golden ./golden
COPY services/app ./services/app
COPY data/数据包 ./data/数据包
COPY scripts ./scripts
ENV QH_APP_DB_PATH=/data/runtime/forecast.db QH_MODEL_SERVICE_URL=http://model:8001
RUN mkdir -p /data/runtime
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=6 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["sh", "-c", "python scripts/bootstrap.py && exec python -m uvicorn app.main:app --app-dir services/app --host 0.0.0.0 --port 8000"]
