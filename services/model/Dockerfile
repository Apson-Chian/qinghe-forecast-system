# 兼容旧构建入口：docker build -f services/model/Dockerfile .
FROM python:3.13.9-slim
WORKDIR /code
COPY requirements-lock.txt .
RUN pip install --no-cache-dir -r requirements-lock.txt
COPY config ./config
COPY shared ./shared
COPY services/model ./services/model
EXPOSE 8001
HEALTHCHECK --interval=10s --timeout=5s --retries=6 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8001/health')"
CMD ["python", "-m", "uvicorn", "app.main:app", "--app-dir", "services/model", "--host", "0.0.0.0", "--port", "8001"]
