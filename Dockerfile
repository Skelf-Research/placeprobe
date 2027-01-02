FROM python:3.15-slim

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

RUN useradd --create-home --uid 1000 app && mkdir -p /data && chown app /data
USER app
ENV PATH="/app/.venv/bin:$PATH" PLACEPROBE_DATA_DIR=/data
VOLUME ["/data"]
EXPOSE 8000
CMD ["placeprobe", "serve", "--host", "0.0.0.0", "--port", "8000"]
