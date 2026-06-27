
# IngestionGateway

Микросервис для первичной обработки аудиоданных (ingestion gateway).
Архитектура состоит из двух слоёв:
1. **FastAPI-шлюз** — принимает HTTP-трафик, валидирует запросы, генерирует `trace_id` и маршрутизирует вызовы.
2. **gRPC-сервер** — выполняет CPU-bound вычисления (имитация через `numpy.linalg.svd`) в `ProcessPoolExecutor`, не блокируя event loop.

## Стек

- **Зависимости:** `uv`
- **Web / API:** `FastAPI`, `Uvicorn`, `Pydantic`
- **RPC:** `gRPC`, `Protobuf`
- **Observability:** `structlog` (JSON-логи с `trace_id`)
- **Нагрузочное тестирование:** `Locust`
- **Данные и ML:** `DVC`, `MinIO`, `MLflow`, `OpenAI Whisper`
- **Оркестрация:** `Apache Airflow 3` (Task SDK)
- **CI/CD:** GitLab CI, GitHub Actions

## Быстрый старт

```bash
make install
make run          # Docker Compose: grpc-backend + http-gateway (+ MinIO, MLflow, Airflow)
make healthcheck
```

Локальная разработка — два терминала:

```bash
make run-core     # gRPC :50051
make run-gateway  # HTTP  :8000, Swagger: http://localhost:8000/docs
```

Перегенерация protobuf-стабов после изменения `proto/service.proto`:

```bash
make generate
```

Остановка контейнеров:

```bash
make stop
```

## Архитектурные решения

**Observability.** `trace_id` генерируется в FastAPI и передаётся в gRPC через metadata. Логи gateway и core пишутся в JSON; примеры — в `example_logs/`.

**Graceful shutdown.** По `SIGINT`/`SIGTERM` сервер перестаёт принимать новые запросы, дожидается завершения задач в `ProcessPoolExecutor` (`executor.shutdown(wait=True)`) и завершает работу.

**Fail fast.** Pydantic-модель на шлюзе; пустой `payload` на gRPC возвращает `INVALID_ARGUMENT` → HTTP 400 без запуска вычислений.

**Memory circuit breaker.** Перед обработкой gRPC проверяет RAM через `psutil`; при занятости > 90% — `RESOURCE_EXHAUSTED` → HTTP 503.

**Нагрузочное тестирование.** Locust, 20 concurrent users:

```bash
make run-load-test
```

## Docker

Multi-stage `Dockerfile` (builder + `python:3.11-slim`), non-root user `appuser`, сервисы в `docker-compose.yml` с `healthcheck` и `depends_on: service_healthy`.

| Сервис | Назначение |
|---|---|
| `grpc-backend` | gRPC-ядро |
| `http-gateway` | FastAPI-шлюз, порт 8000 |
| `minio` / `mlflow` | S3-remote для DVC и артефакты MLflow |
| `airflow-*` | Оркестрация аудио-пайплайна (UI :8080) |

Шлюз подключается к backend через `GRPC_HOST=grpc-backend:50051`.

## CI/CD

Pipeline запускается на каждый push:

| Stage | GitLab CI | GitHub Actions |
|---|---|---|
| Lint (flake8) | `validate` | job `lint` |
| Docker build + push | `build_and_push` → GitLab Container Registry | job `build` → GHCR (`ghcr.io`) |

GitLab: [pipelines](https://gitlab.akhcheck.ru/evseev.ivan/mdat/-/pipelines), [container registry](https://gitlab.akhcheck.ru/evseev.ivan/mdat/container_registry/306).

---

## DVC и MLflow

- **DVC** — версионирование аудиоданных, remote — локальный MinIO (S3-compatible);
- **MLflow** — tracking server и Model Registry для экспериментов с Whisper;
- **Whisper** — модели `tiny` и `base`.

### Структура

| Путь | Назначение |
|---|---|
| `pipelines/preprocess.py` | DVC-stage: ресемплинг `data/raw_audio/` → 16 kHz mono → `data/processed_audio/` |
| `pipelines/evaluate.py` | MLflow-эксперимент: Whisper, логирование params/metrics/artifacts, PyFunc + Model Registry |
| `scripts/generate_mock_audio.py` | Генератор тестовых `.wav` |
| `scripts/inspect_mlflow.py` | Сводка runs и версий модели |
| `data/raw_audio.dvc`, `dvc.yaml`, `dvc.lock` | DVC-указатели и пайплайн |

### Полный прогон (DVC + MLflow)

```bash
make verify-dz
```

Или по шагам:

```bash
make mlflow-up
make mock-audio
make dvc-repro
make dvc-push
make evaluate
make mlflow-inspect
```

UI: MLflow — http://localhost:5000, MinIO — http://localhost:9001 (`minioadmin` / `minioadmin123`).

---

## Apache Airflow 3

Оркестрация аудио-пайплайна: Task SDK (`from airflow.sdk import DAG, task`), dynamic task mapping (`.expand()`), кастомный `Dockerfile.airflow` (ffmpeg + whisper).

| Путь | Назначение |
|---|---|
| `dags/cerebro_whisper_pipeline.py` | scan → parallel transcribe → report с детекцией ключевых слов |
| `Dockerfile.airflow` | Расширение официального образа Airflow |

```bash
make mock-audio     # при необходимости
make airflow-up     # postgres + init + apiserver + scheduler + dag-processor
make airflow-logs
make airflow-down   # только Airflow-контейнеры
```

- **Airflow UI:** http://localhost:8080 (`airflow` / `airflow`)
- DAG `cerebro_whisper_pipeline` может быть на паузе — включите и запустите вручную.

Локальная проверка импорта DAG (для IDE):

```bash
uv sync --extra airflow
```

## Заметки

1. **MLflow на старте** может отдавать `RemoteDisconnected` ~2 мин — в compose `start_period: 180s`.
2. **MinIO credentials** автоподставляются в `pipelines/evaluate.py` через `_autoconfig_minio_s3()` (`setdefault`, не перебивает AWS-креды).
3. **Мок-аудио** — синусоиды + шум; Whisper может выдавать `<empty>` — для демо пайплайна достаточно.
4. **Сборка Airflow** тянет `apache/airflow` с Docker Hub; при сетевых сбоях повторите `docker compose build`.

---

## Демонстрация

### Ingestion Gateway

**Graceful shutdown** — сервер дожидается завершения задач в process pool перед выходом:

![Graceful shutdown](/artifacts/shutdown.png)

**Locust, 20 users** — стабильный RPS (~25 req/s), latency без роста в очередь:

![Locust: RPS и latency](/artifacts/locust_charts.png)

**Docker Compose** — оба контейнера в статусе `(healthy)`:

![Docker healthcheck](/artifacts/docker_screenshot.png)

### CI/CD

**GitLab CI** — успешные jobs `lint` и `build`:

![GitLab pipeline](/artifacts/pipline_screenshot.png)

[Pipeline на GitLab](https://gitlab.akhcheck.ru/evseev.ivan/mdat/-/pipelines/131147)

**GitLab Container Registry** — собранный образ:

![GitLab container registry](/artifacts/registry_screenshot.png)

[Registry на GitLab](https://gitlab.akhcheck.ru/evseev.ivan/mdat/container_registry/306)

**GitHub Actions** — *(скриншот и ссылка на прогон будут добавлены после push)*

### DVC и MLflow

**MinIO** — DVC-блобы после `dvc push`:

![DVC blobs в MinIO](/artifacts/dvc_bucket.png)

**MLflow Experiments** — сравнение runs `tiny` vs `base` по `inference_time`:

![MLflow runs](/artifacts/mlflow_runs.png)

**MLflow Artifacts** — файл `transcription.txt` в S3 (MinIO):

![MLflow artifact](/artifacts/mlflow_artifacts.png)

**Model Registry** — зарегистрированные версии `CEREBRO_Whisper`:

![Model Registry](/artifacts/model_registry.png)

### Apache Airflow

**Список DAG** — успешный прогон `cerebro_whisper_pipeline`:

![Airflow DAG runs](/artifacts/airflow.png)

**Graph View** — dynamic task mapping: `run_transcription [3]`:

![Airflow Graph View](/artifacts/aiflow_graph.png)

**Логи `generate_report`** — транскрипции и статус детекции угроз:

![Airflow report logs](/artifacts/airflow_report.png)
