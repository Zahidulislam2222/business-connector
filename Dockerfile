# Built on the PC, checked, and copied to the server as one file.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
RUN pip install --no-cache-dir --disable-pip-version-check uv==0.12.10
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --compile-bytecode

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
  && install -d -m 700 -o app -g app /files /copies
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY api ./api
COPY connector ./connector
COPY intake ./intake
COPY paperwork ./paperwork
COPY server ./server
COPY manage.py ./
ENV PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BC_FILES_DIR=/files
USER 10001:10001
EXPOSE 8400
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8400/readyz', timeout=4)"]
CMD ["python", "-m", "server.run"]
