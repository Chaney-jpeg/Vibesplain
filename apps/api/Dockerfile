FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
COPY vibesplain ./vibesplain
RUN pip install --no-cache-dir .
ENV TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=/opt/tree-sitter-cache
RUN python -m vibesplain.languages.install

EXPOSE 8000
CMD ["uvicorn", "vibesplain.main:app", "--host", "0.0.0.0", "--port", "8000"]
