FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
COPY vibesplain ./vibesplain
RUN pip install --no-cache-dir .
ENV TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=/opt/tree-sitter-cache
RUN python -m vibesplain.languages.install \
    && useradd --system --no-create-home --uid 10001 vibesplain \
    && chmod -R a+rX /opt/tree-sitter-cache

USER vibesplain
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"
CMD ["sh", "-c", "uvicorn vibesplain.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
