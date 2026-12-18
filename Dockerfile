FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY pyproject.toml alembic.ini ./
COPY app/ app/
COPY scripts/ scripts/
COPY alembic/ alembic/
RUN pip install --no-cache-dir . && useradd --create-home ledger

FROM base AS tests
COPY tests/ tests/
RUN pip install --no-cache-dir '.[test]'
USER ledger
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q"]

FROM base AS runtime
USER ledger
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
