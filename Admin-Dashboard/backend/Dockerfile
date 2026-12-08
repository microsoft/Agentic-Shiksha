FROM python:3.11.18-slim-trixie AS base

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

FROM base AS dependencies

COPY pyproject.toml uv.lock .python-version ./
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" uv==0.13.4 \
    && uv export --python /usr/local/bin/python --locked --no-dev --format requirements-txt --output-file /tmp/runtime-requirements.txt --quiet \
    && uv venv --python /usr/local/bin/python /app/.venv \
    && uv pip sync --python /app/.venv/bin/python --require-hashes --strict --no-cache \
        --default-index "$PIP_INDEX_URL" /tmp/runtime-requirements.txt

FROM base AS runtime
RUN /usr/local/bin/python -m pip uninstall -y pip setuptools wheel
COPY --from=dependencies /app/.venv /app/.venv
COPY . .

EXPOSE 8050

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8050"]
