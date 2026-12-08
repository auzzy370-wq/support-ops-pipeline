FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WAREHOUSE_DB=/app/warehouse/support.duckdb

COPY pyproject.toml ./
COPY src ./src
COPY scripts ./scripts
COPY data ./data
RUN pip install --no-cache-dir .

# Build the warehouse from the bundled sample exports at image build time.
RUN support-pipeline run --input data/sample --db /app/warehouse/support.duckdb

EXPOSE 8000
CMD ["uvicorn", "support_pipeline.api:app", "--host", "0.0.0.0", "--port", "8000"]
