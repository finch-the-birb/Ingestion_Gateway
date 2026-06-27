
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

**Graceful shutdown** — `uv run python core/server.py`: gRPC слушает `[::]:50051`, по `Ctrl+C` цепочка `shutdown_initiated` → `stopping_grpc_server` → `waiting_for_processes` → `server_shutdown_complete`:

![Graceful shutdown: JSON-логи остановки gRPC-сервера](artifacts/shutdown.png)

**Locust, 20 users** — RPS выходит на плато ~25 req/s, failures/s = 0; latency после прогрева воркеров стабилизируется:

![Locust Charts: RPS, response times, 20 concurrent users](artifacts/locust_charts.png)

**Docker Compose** — `docker compose up -d`: `grpc-backend` → `Healthy`, `http-gateway` → `(healthy)`, порты `:50051` и `:8000`:

![Docker Compose: оба сервиса healthy](artifacts/docker_screenshot.png)

### CI/CD

**GitLab CI** — pipeline `Passed`: stage `validate` (job `lint`) и `build_and_push` (job `build`), ветка `checkpoint_2`:

![GitLab CI: lint + build passed](artifacts/pipline_screenshot.png)

[Pipeline на GitLab](https://gitlab.akhcheck.ru/evseev.ivan/mdat/-/pipelines/131147)

**GitLab Container Registry** — образ `mdat`, теги `5961585f` (commit SHA) и `latest`, размер ~95 MiB:

![GitLab Container Registry: tags latest и commit SHA](artifacts/registry_screenshot.png)

[Registry на GitLab](https://gitlab.akhcheck.ru/evseev.ivan/mdat/container_registry/306)

**GitHub Actions** — jobs `lint` и `build` passed, образ пушится в GHCR:

![GitHub Actions: lint + build passed](artifacts/github_job.png)

[Workflow run на GitHub](https://github.com/finch-the-birb/Ingestion_Gateway/actions/runs/28302175470)

### DVC и MLflow

**MinIO Console** — bucket `dvc-bucket`, путь `dvcstore/files/md5/`, 8 объектов после `dvc push`:

![MinIO: DVC remote storage](artifacts/dvc_bucket.png)

**MLflow Experiments** — experiment `CEREBRO_Whisper`: runs `whisper-tiny` и `whisper-base`, params `model_size`, metric `inference_time`:

![MLflow: сравнение runs tiny vs base](artifacts/mlflow_runs.png)

**MLflow Artifacts** — run `whisper-tiny`, файл `transcription.txt` в `s3://mlflow-artifacts/...`, транскрипты трёх клипов:

![MLflow: artifact transcription.txt](artifacts/mlflow_artifacts.png)

**Model Registry** — зарегистрированные версии `CEREBRO_Whisper` v1–v5, привязанные к training runs:

![MLflow: Model Registry CEREBRO_Whisper v1–v5](artifacts/model_registry.png)

### Apache Airflow

**Список DAG** — `cerebro_whisper_pipeline`, tags `cerebro` / `homework` / `whisper`, последний run успешен:

![Airflow: DAG cerebro_whisper_pipeline, successful run](artifacts/airflow.png)

**Graph View** — manual run: `scan_for_audio` → `run_transcription [3]` (dynamic mapping) → `generate_report`, duration ~52 s, все задачи `success`:

![Airflow Graph View: dynamic task mapping на 3 файла](artifacts/aiflow_graph.png)

**Логи `generate_report`** — `Transcription[0..2]` и `No threat keywords detected in transcriptions.`:

![Airflow: логи generate_report](artifacts/airflow_report.png)
