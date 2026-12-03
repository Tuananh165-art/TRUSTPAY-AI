FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PADDLE_PDX_CACHE_HOME=/app/.cache/paddlex \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

WORKDIR /app/services/ai
COPY services/ai/pyproject.toml services/ai/uv.lock ./
RUN pip install --no-cache-dir uv==0.11.13 \
    && uv sync --locked --no-install-project --no-dev --extra media-ml
COPY services/ai/app ./app

EXPOSE 8001 8002
CMD [".venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
