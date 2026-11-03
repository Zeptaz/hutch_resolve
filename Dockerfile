# HUTCH Resolve API (FastAPI). Runs as a non-root user; migrations run in a separate one-shot container.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && useradd --system --uid 10001 resolve
COPY alembic.ini ./
COPY backend ./backend
COPY database ./database
COPY scripts/hosted_db_setup.py ./scripts/hosted_db_setup.py
USER resolve
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/v1/healthz',timeout=4).status==200 else 1)"
CMD ["uvicorn", "backend.resolve.app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
