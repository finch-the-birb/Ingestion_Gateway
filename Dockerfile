# Stage 1: Builder
FROM python:3.11 as builder

WORKDIR /app

# Системные пакеты, необходимые для сборки openai-whisper и обработки аудио
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg wget && \
    rm -rf /var/lib/apt/lists/*

# Копируем файлы зависимостей
COPY pyproject.toml uv.lock ./

# Устанавливаем uv
RUN pip install --no-cache-dir uv

# Экспортируем зависимости в requirements.txt
RUN uv export --no-dev --format requirements-txt > requirements.txt

# Устанавливаем зависимости для компиляции protobuf
RUN uv pip install --system -r requirements.txt

# Копируем proto файлы
COPY proto/ ./proto/

# Компилируем protobuf файлы
RUN python -m grpc_tools.protoc \
    -I. \
    --python_out=. \
    --grpc_python_out=. \
    proto/service.proto

# Скачиваем grpc_health_probe
RUN wget -O /bin/grpc_health_probe https://github.com/grpc-ecosystem/grpc-health-probe/releases/download/v0.4.19/grpc_health_probe-linux-amd64 && \
    chmod +x /bin/grpc_health_probe

# Копируем весь исходный код
COPY core/ ./core/
COPY gateway/ ./gateway/
COPY pipelines/ ./pipelines/

# Stage 2: Runner
FROM python:3.11-slim

# Устанавливаем системные пакеты:
#  - curl: healthcheck
#  - ffmpeg: декодирование/ресемплинг аудио для Whisper и librosa
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Создаем непривилегированного пользователя
RUN useradd -m -r appuser

# Создаем рабочую директорию
WORKDIR /app

# Копируем requirements.txt из builder
COPY --from=builder /app/requirements.txt .

# Устанавливаем зависимости
RUN pip install --no-cache-dir -r requirements.txt

# Копируем исходный код из builder
COPY --from=builder /app/core ./core
COPY --from=builder /app/gateway ./gateway
COPY --from=builder /app/proto ./proto
COPY --from=builder /app/pipelines ./pipelines

# Копируем grpc_health_probe
COPY --from=builder /bin/grpc_health_probe /bin/grpc_health_probe

# Меняем владельца файлов
RUN chown -R appuser:appuser /app

# Переключаемся на непривилегированного пользователя
USER appuser

# Устанавливаем PYTHONPATH
ENV PYTHONPATH=/app
