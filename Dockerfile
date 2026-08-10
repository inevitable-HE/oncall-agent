# API 服务镜像（AC-01 一键启动）
FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY src ./src
COPY apps ./apps
COPY alembic ./alembic
COPY alembic.ini ./
COPY data ./data

RUN pip install uv && uv sync --frozen --no-dev

EXPOSE 8000
CMD ["sh", "-c", "uv run alembic upgrade head && uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000"]
