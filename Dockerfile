FROM python:3.11 AS builder

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg wget && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./

RUN pip install --no-cache-dir uv

RUN uv export --no-dev --format requirements-txt > requirements.txt

RUN uv pip install --system -r requirements.txt

COPY proto/ ./proto/

RUN python -m grpc_tools.protoc \
    -I. \
    --python_out=. \
    --grpc_python_out=. \
    proto/service.proto

RUN wget -O /bin/grpc_health_probe https://github.com/grpc-ecosystem/grpc-health-probe/releases/download/v0.4.19/grpc_health_probe-linux-amd64 && \
    chmod +x /bin/grpc_health_probe

COPY core/ ./core/
COPY gateway/ ./gateway/
COPY pipelines/ ./pipelines/

FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl ffmpeg && \
    rm -rf /var/lib/apt/lists/*

RUN useradd -m -r appuser

WORKDIR /app

COPY --from=builder /app/requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY --from=builder /app/core ./core
COPY --from=builder /app/gateway ./gateway
COPY --from=builder /app/proto ./proto
COPY --from=builder /app/pipelines ./pipelines

COPY --from=builder /bin/grpc_health_probe /bin/grpc_health_probe

RUN chown -R appuser:appuser /app

USER appuser

ENV PYTHONPATH=/app
