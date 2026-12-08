# Ekalaiva/Dockerfile
ARG PYTHON_VERSION=3.13.18
FROM python:${PYTHON_VERSION}-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_PYTHON_DOWNLOADS=never
ENV PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Refresh Debian security fixes while retaining the document and circuit engines.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
    poppler-utils \
    texlive-base \
    texlive-pictures \
    texlive-latex-extra \
    texlive-fonts-recommended \
    texlive-science \
    ngspice \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Poppler binaries (pdftotext, pdftoppm, etc.) live here in Debian/Ubuntu
ENV POPPLER_PATH=/usr/bin

FROM base AS dependencies

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Export from the checked lock so a mirror can serve identical, hash-verified files.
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
# Copy backend code
COPY . .

# Use PORT env variable (Azure sets this), default to 8080
ENV PORT=8080
EXPOSE 8080

CMD uvicorn backend.main:app --host 0.0.0.0 --port $PORT
