FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 RUNTIME_DIR=/app/runtime
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data ./data
COPY events ./events
COPY scripts ./scripts
RUN useradd -m appuser && mkdir -p /app/runtime && chown -R appuser /app/runtime
USER appuser
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
