FROM python:3.12-slim

# libgomp1: OpenMP runtime needed by LightGBM.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
COPY db ./db
COPY docs ./docs
COPY split_manifest.json ./
RUN pip install --no-cache-dir --no-deps .

ARG GIT_SHA=unknown
ENV GIT_SHA=${GIT_SHA} \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["uvicorn", "delivery.api:app", "--host", "0.0.0.0", "--port", "8000"]
