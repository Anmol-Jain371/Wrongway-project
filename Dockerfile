FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WRONGWAY_DB=/app/data/wrongway.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY data ./data

EXPOSE 8000

# Seed the labelled sample reports on first boot so the dashboard opens with
# something to read, then hand the container over to the server. Seeding is
# idempotent: it does nothing once sample rows exist.
CMD ["sh", "-c", "python -m app.seed || true; exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
