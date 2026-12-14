# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.15 AS uv

FROM python:3.14-slim-trixie AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY README.md* ./
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14-slim-trixie
RUN apt-get update \
  && apt-get install -y --no-install-recommends tesseract-ocr \
  && rm -rf /var/lib/apt/lists/* \
  && useradd --uid 10001 --create-home app \
  && mkdir /storage && chown app /storage
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH OMP_THREAD_LIMIT=1 PYTHONUNBUFFERED=1 APP_STORAGE_DIR=/storage
USER app
WORKDIR /home/app
ENTRYPOINT ["invoice-audit"]
CMD ["api", "--host", "0.0.0.0"]
