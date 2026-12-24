FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY migrations migrations
COPY lumina lumina
COPY web web
RUN useradd --system --uid 10001 lumina
USER 10001
CMD ["uvicorn", "lumina.serve:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-access-log"]
