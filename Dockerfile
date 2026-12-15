FROM python:3.12-slim

# libgomp1: OpenMP runtime needed by LightGBM.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The code finds db/, datasets/ and docs/ relative to src/, so it runs from /app/src
# instead of being pip-installed into site-packages (where those folders would be missing).
COPY src ./src
COPY db ./db
COPY datasets ./datasets
COPY scripts ./scripts
COPY docs ./docs
COPY Makefile split_manifest.json ./

ARG GIT_SHA=unknown
ENV GIT_SHA=${GIT_SHA} \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["uvicorn", "delivery.api:app", "--host", "0.0.0.0", "--port", "8000"]
