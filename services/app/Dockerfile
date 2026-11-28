# 兼容旧构建入口；推荐根 Dockerfile 的 app 目标。
FROM python:3.13.9-slim
WORKDIR /code
COPY requirements-lock.txt .
RUN pip install --no-cache-dir -r requirements-lock.txt
COPY config ./config
COPY shared ./shared
COPY services/app ./services/app
COPY data/数据包 ./data/数据包
COPY scripts ./scripts
ENV QH_APP_DB_PATH=/data/runtime/forecast.db QH_MODEL_SERVICE_URL=http://model:8001
RUN mkdir -p /data/runtime
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=6 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["sh", "-c", "python scripts/bootstrap.py && exec python -m uvicorn app.main:app --app-dir services/app --host 0.0.0.0 --port 8000"]
