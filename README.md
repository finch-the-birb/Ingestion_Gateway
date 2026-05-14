
# HW: IngestionGateway

Микросервис для первичной обработки аудиоданных (ingestion gateway). 
Архитектура состоит из двух слоев взаимодействия:
1. **FastAPI-шлюз:** Принимает внешний HTTP-трафик, осуществляет строгую валидацию, генерирует `trace_id` и маршрутизирует запрос.
2. **gRPC-сервер:** Принимает бинарные данные, выполняет тяжелые CPU-bound вычисления (имитация через `numpy.linalg.svd`) в неблокирующем режиме (`ProcessPoolExecutor`).

## Используемый стек
- **Управление зависимостями:** `uv`
- **Web / API:** `FastAPI`, `Uvicorn`, `Pydantic`
- **RPC / контракты:** `gRPC`, `Protobuf` (`grpcio-tools`)
- **Observability:** `structlog` (структурированное JSON-логирование)
- **Тестирование:** `Locust`, `psutil` (для Circuit Breaker)
- **Оркестрация (Итерация 5):** `Apache Airflow 3` (Task SDK), `Docker Compose`, опциональная зависимость `apache-airflow` (`uv sync --extra airflow`)


## Инструкция по запуску

Проект управляется через `Makefile`. Все команды автоматически используют виртуальное окружение `uv`, вручную активировать `.venv` не требуется.

### 1. Подготовка окружения

Установить все зависимости одной командой:
```bash
make install
```

*(Опционально)* При изменении контракта `service.proto`, можно перегенерировать Python-код стабов:
```bash
make generate
```

### 2. Запуск сервисов

#### Вариант A: Локальный запуск (для разработки)
Для полноценной работы потребуются два открытых терминала.

**Терминал 1 (запуск ядра):**
```bash
make run-core
```

**Терминал 2 (запуск шлюза):**
```bash
make run-gateway
```
*После запуска шлюз и Swagger UI будут доступны по адресу: http://localhost:8000/docs*

#### Вариант B: Запуск через Docker Compose
Для быстрого развертывания всей системы в контейнерах:
```bash
make run
```

Проверка статуса и health endpoint:
```bash
make healthcheck
```

Остановка контейнеров:
```bash
make stop
```


## Покрытые требования: 

### 1. Observability
Реализован проброс уникального `trace_id` из FastAPI-шлюза в gRPC-ядро через метаданные (gRPC metadata). 
Все логи пишутся в формате JSON. Настроена запись логов как в `stdout`, так и в файлы.

**Артефакт:** В директории `example_logs/` лежат файлы `gateway.log` и `core.log`. В них примеры log'ов системы (включая ошибки валидации и перегрузки по памяти). Разные этапы обработки одного запроса в шлюзе и ядре объединены общим `trace_id`.

### 2. Graceful shutdown
Сервис обрабатывает системные сигналы `SIGINT`/`SIGTERM`. При попытке остановки сервер перестает принимать новые HTTP/gRPC запросы, дожидается завершения вычислений в пуле процессов (`executor.shutdown(wait=True)`) и только потом завершает работу.

**Пример вывода:**
![Graceful shutdown](/artifacts/shutdown.png)

### 3. Fail fast
На уровне FastAPI настроена Pydantic-модель. При передаче пустой строки в `payload`, gRPC-сервер обрывает обработку со статусом `INVALID_ARGUMENT`, что уходит клиенту как `400 Bad Request`. Вычисления при этом не запускаются.

### 4. Memory circuit breaker
Перед началом обработки запроса ядро проверяет потребление оперативной памяти системы с помощью `psutil`. Если RAM занята на > 90%, сервер возвращает gRPC-ошибку `RESOURCE_EXHAUSTED`, защищая кластер от `out of memory`. FastAPI-шлюз перехватывает этот статус и отдает клиенту `503 Service Unavailable`.

### 5. Отчет о нагрузочном тестировании
Для проверки неблокирующего I/O (EventLoop не должен блокироваться математикой) проведен нагрузочный тест. CPU-bound задачи корректно вынесены в `ProcessPoolExecutor`.

**Условия теста:** 20 одновременных пользователей (`users=20`).
Команда для запуска теста:
```bash
make run-load-test
```

Анализ результатов тестирования (по графику ниже):

- RPS: Зеленая линия вышла на плато и демонстрирует абсолютную стабильность на уровне ~25 запросов в секунду. Ошибок (failures) за время работы нет.

- Latency: После естественного кратковременного скачка на старте (фаза прогрева воркеров в пуле процессов и инициализация numpy), задержка резко упала и образовала "ровную полку" на минимальных значениях для 50-го и 95-го перцентилей.

- Вывод: Графики доказывают, что тяжелые математические задачи (SVD-разложение) изолированы в дочерних процессах. Они не блокируют асинхронный цикл gRPC-сервера, задачи не копятся в очередь, а сервер держит постоянную нагрузку.

**График:**
![Отчет Locust](/artifacts/locust_charts.png)

## Docker и оркестрация

Проект поддерживает контейнеризацию с использованием multi-stage Dockerfile и Docker Compose для оркестрации микросервисов.

### Команды для работы с Docker

Запуск всей системы в контейнерах:
```bash
make run
```

Проверка статуса контейнеров и health endpoint:
```bash
make healthcheck
```

Остановка и удаление контейнеров:
```bash
make stop
```

Скриншот проверки:
![Docker Healthcheck](/artifacts/docker_screenshot.png)

### CI/CD артефакты

**Pipeline Status:**
![Pipeline Status](/artifacts/pipline_screenshot.png)

[Related link](https://gitlab.akhcheck.ru/evseev.ivan/mdat/-/pipelines/131147)

**Container Registry:**
![Container Registry](/artifacts/registry_screenshot.png)

[Related link](https://gitlab.akhcheck.ru/evseev.ivan/mdat/container_registry/306)

---

# HW: Управление данными и трекинг экспериментов (ДЗ 3 + ДЗ 4)

К проекту подключены:
- **DVC** — версионирование аудиоданных с локальным S3-совместимым хранилищем (MinIO) в роли remote;
- **MLflow** — локальный Tracking Server и Model Registry для экспериментов с Whisper;
- **OpenAI Whisper** (`openai-whisper`) — транскрибация перехватов; в проекте используются лёгкие модели `tiny` и `base`.

## Новые директории и файлы

| Путь | Назначение |
|---|---|
| `pipelines/preprocess.py` | DVC-stage: декодирует и ресемплит аудио из `data/raw_audio/` в 16 kHz mono PCM_16 → `data/processed_audio/`. |
| `pipelines/evaluate.py` | Эксперимент MLflow: гоняет Whisper по `data/processed_audio/`, логирует params/metrics/artifact, упаковывает PyFunc-модель и регистрирует её в Model Registry под именем `CEREBRO_Whisper`. CLI: `--model-size {tiny,base,...}`. |
| `scripts/generate_mock_audio.py` | Генератор 3 коротких `.wav` (2 синусоиды + белый шум). Заменяет «запись на диктофон» из ТЗ. |
| `scripts/inspect_mlflow.py` | Утилита-инспектор: печатает список runs и зарегистрированных версий модели — удобно для самопроверки перед скриншотами. |
| `data/` | DVC-данные. Содержимое в git игнорируется; в репозитории — только `.dvc`-указатели. |
| `dvc.yaml`, `dvc.lock` | Описание DVC-пайплайна (стейдж `preprocess`) и лок-файл с хешами. |
| `.dvc/config` | URL + endpoint MinIO (без секретов, попадает в git). |
| `.dvc/config.local` | Креды MinIO, автоматически игнорируется git. |

> **Замечание по структуре.** В ТЗ скрипты названы `src/preprocess.py` и `src/evaluate.py`. В этом репо они переехали в `pipelines/` для унификации именования с `core/` и `gateway/` (service-oriented layout). Файлы по содержанию идентичны.

## Как проверить локально

### TL;DR через Makefile

Если хочется одной кнопкой — есть агрегирующий таргет:

```bash
make verify-dz
```

Он по очереди:
1. поднимает MinIO + MLflow (`docker compose up -d minio minio-init mlflow`),
2. генерирует мок-аудио в `data/raw_audio/`,
3. прогоняет `dvc repro`,
4. пушит блобы в MinIO (`dvc push`),
5. запускает два эксперимента MLflow (`--model-size tiny` и `--model-size base`),
6. печатает свод по run-ам и зарегистрированным версиям модели.

После завершения скрипт выведет ссылки на нужные UI — там и снимаются скриншоты:

| URL | Что смотреть |
|---|---|
| <http://localhost:5000/#/experiments> | MLflow Experiments → `CEREBRO_Whisper` → runs с разным `model_size` |
| <http://localhost:5000/#/models/CEREBRO_Whisper> | Model Registry с зарегистрированными версиями |
| <http://localhost:9001/browser/dvc-bucket> | MinIO Console: блобы DVC в `dvcstore/files/md5/` (логин `minioadmin` / пароль `minioadmin123`) |

### Гранулярные таргеты

Если нужно вызвать отдельные шаги без полного прохода:

| Что | Команда | К какой итерации |
|---|---|---|
| Поднять только MinIO + MLflow | `make mlflow-up` | инфра |
| Остановить compose | `make mlflow-down` (== `make stop`) | инфра |
| Посмотреть логи MLflow | `make mlflow-logs` | дебаг |
| Сгенерировать мок-аудио | `make mock-audio` | ДЗ 3 |
| Прогнать DVC-пайплайн | `make dvc-repro` | ДЗ 3 |
| Залить блобы в MinIO | `make dvc-push` | ДЗ 3 (Hardcore) |
| Round-trip из MinIO | `make dvc-pull` | ДЗ 3 (Hardcore) |
| Сверить локальный кэш с remote | `make dvc-status` | ДЗ 3 (Hardcore) |
| Эксперимент Whisper-tiny | `make evaluate-tiny` | ДЗ 4 |
| Эксперимент Whisper-base | `make evaluate-base` | ДЗ 4 |
| tiny + base подряд | `make evaluate` | ДЗ 4 |
| Распечатать сводку MLflow | `make mlflow-inspect` | ДЗ 4 |
| Полный E2E проход | `make verify-dz` | ДЗ 3 + ДЗ 4 |

## Полный запуск пайплайна (развёрнутый вариант для воспроизведения скриншотов)

### 0. Проверка окружения

```bash
docker info | findstr ServerVersion
uv --version
ffmpeg -version
```

Docker Desktop должен быть запущен, ffmpeg доступен на хосте.

### 1. Поднять MinIO + MLflow

```bash
docker compose up -d minio minio-init mlflow
```

`minio-init` — одноразовый контейнер на образе `minio/mc`; создаёт бакеты `dvc-bucket` и `mlflow-artifacts` и завершается с кодом 0. Это **штатное поведение**, не ошибка.

Дождаться, пока MLflow станет healthy (1.5–3 минуты — внутри контейнера идёт `pip install mlflow boto3`):

```bash
docker compose ps
```

В колонке `STATUS` у `cerebro-mlflow` должно быть `Up X minutes (healthy)`.

### 2. Сгенерировать мок-аудио и собрать DVC-пайплайн

```bash
uv run python scripts/generate_mock_audio.py
uv run dvc repro
```

Повторный `uv run dvc repro` обязан напечатать `Stage 'preprocess' didn't change, skipping` — это критерий приёмки ДЗ 3.

### 3. Залить данные в MinIO

```bash
uv run dvc push
```

После этого блобы оседают в `dvc-bucket/dvcstore/files/md5/...`. Проверить можно через UI MinIO.

### 4. Прогнать ≥ 2 эксперимента MLflow с разными моделями

```bash
uv run python pipelines/evaluate.py --model-size tiny
uv run python pipelines/evaluate.py --model-size base
```

Каждый запуск:
- скачивает (один раз на машину) Whisper-веса в `~/.cache/whisper/`;
- транскрибирует 3 клипа из `data/processed_audio/`;
- логирует в MLflow: params (`model_size`, `language`, `num_clips`), metrics (`inference_time`, `wer`), artifact `transcription.txt`;
- упаковывает custom PyFunc-модель и регистрирует новую версию `CEREBRO_Whisper` в Model Registry.

### 5. UI для скриншотов

- MLflow: <http://localhost:5000>
- MinIO Console: <http://localhost:9001> (логин `minioadmin` / пароль `minioadmin123`)

### 6. Остановка

```bash
docker compose down          # сервисы выключаются, тома сохраняются
docker compose down -v       # полный сброс (включая MinIO и MLflow данные)
```

## ДЗ 3 — Управление данными (DVC)

### База (10 баллов)

| Критерий приёмки | Где / Чем подтверждается |
|---|---|
| В репозитории нет ни одного `.mp3`/`.wav` | `data/` в `.gitignore`, в git — только `data/raw_audio.dvc` |
| Присутствуют файлы `.dvc` и `dvc.yaml` | `data/raw_audio.dvc`, `dvc.yaml`, `dvc.lock` |
| `dvc repro` корректно отрабатывает локально и идемпотентен | Шаг 2 выше: повторный запуск пишет `Stage 'preprocess' didn't change, skipping` |

### Hardcore (+5 баллов) — MinIO как remote

Сервис `minio` (S3 API на 9000, console на 9001) + init-контейнер `minio-init` описаны в `docker-compose.yml`. DVC remote сконфигурирован так, что `dvc push` работает без дополнительных параметров.

После `dvc push` объекты появляются в bucket'е `dvc-bucket`:

![DVC blobs в MinIO](/artifacts/dvc_bucket.png)

## ДЗ 4 — Трекинг экспериментов (MLflow)

### База (10 баллов)

Скрипт `pipelines/evaluate.py`:
- `mlflow.set_tracking_uri("http://localhost:5000")` (плюс автоконфиг S3-кредов для локального MinIO);
- контекстный менеджер `with mlflow.start_run():`;
- `mlflow.log_param("model_size", ...)`, `mlflow.log_param("language", "ru")`;
- `mlflow.log_metric("inference_time", ...)` (измеряется реально через `time.perf_counter()`);
- `mlflow.log_metric("wer", random.uniform(0.1, 0.5))` (синтетика — эталонных текстов нет);
- `mlflow.log_artifact(transcription_txt_path)`.

Прогнаны ≥ 2 раза с разными `model_size` (`tiny` и `base`):

![MLflow runs: tiny vs base, метрика inference_time](/artifacts/mlflow_runs.png)

Артефакт `transcription.txt` (виден путь `s3://mlflow-artifacts/…` — то есть артефакт реально лежит в MinIO):

![MLflow artifact transcription.txt](/artifacts/mlflow_artifacts.png)

### Hardcore (+5 баллов) — Custom PyFunc Model + Model Registry

В `pipelines/evaluate.py` реализован класс `WhisperPyFunc(mlflow.pyfunc.PythonModel)`:
- `load_context` — лениво подгружает указанную Whisper-модель в память;
- `predict` — принимает путь к аудио (или DataFrame с колонкой `audio_path`) и возвращает строку транскрипции.

Через `mlflow.pyfunc.log_model(python_model=WhisperPyFunc(), ...)` модель упаковывается в артефакт run-а. Параметр `registered_model_name="CEREBRO_Whisper"` регистрирует её в Model Registry — каждый прогон создаёт новую версию:

![CEREBRO_Whisper Model Registry, версии v1..v5](/artifacts/model_registry.png)

CLI поддерживает `--model-size {tiny,base,small,medium,large}` (argparse), что и позволило сделать сравнительные запуски tiny vs base.

---

# HW: Оркестрация пайплайна (Итерация 5 — Apache Airflow 3)

В репозитории добавлены **оркестрация** аудио-пайплайна на **Apache Airflow 3** (Task SDK: `from airflow.sdk import DAG, task`), **динамическое маппирование** задач транскрибации (`.expand()` по списку файлов из `scan_for_audio`), кастомный образ **`Dockerfile.airflow`** (база `apache/airflow`, **ffmpeg** + **openai-whisper**) и сервисы в **`docker-compose.yml`**: Postgres, `airflow-init`, `airflow-apiserver` (UI на **8080**), `airflow-scheduler`, `airflow-dag-processor`.

| Путь | Назначение |
|---|---|
| `dags/cerebro_whisper_pipeline.py` | DAG: сканирование `data/raw_audio/` → параллельная транскрибация Whisper (`tiny`) → отчёт с поиском ключевых слов (угроза / взлом / атака) и логированием `CRITICAL THREAT DETECTED` при совпадении. |
| `Dockerfile.airflow` | Расширение официального образа Airflow под задачи с Whisper и ffmpeg. |

## Запуск (Makefile)

Только стек **Airflow** (остальные сервисы compose не трогаются):

```bash
make mock-audio          # при необходимости: положить .wav в data/raw_audio/ (volume в контейнере: /opt/airflow/data/raw_audio)
make airflow-up          # postgres + init + apiserver + scheduler + dag-processor
```

Повторная инициализация БД и создание админ-пользователя (обычно уже выполняется init-контейнером при первом `airflow-up`):

```bash
make airflow-init
```

Логи планировщика и API-сервера (в Airflow 3 UI — это **api-server**, порт **8080**):

```bash
make airflow-logs
```

Остановить **только** контейнеры Airflow:

```bash
make airflow-down
```

Полный стек проекта (gRPC, шлюз, MinIO, MLflow, Airflow) — как и раньше:

```bash
make run
```

Локальная проверка импорта DAG в `.venv` (опционально, для IDE):

```bash
uv sync --extra airflow
```

## UI и учётные данные

- **Airflow UI:** <http://localhost:8080>
- **Логин / пароль по умолчанию** (если не переопределяли `_AIRFLOW_WWW_USER_*` в compose): **`airflow` / `airflow`**
- DAG **`cerebro_whisper_pipeline`** после импорта может быть **на паузе** — переключите в активное состояние и при необходимости запустите вручную (**Trigger DAG**).

## Артефакты отчётности (скриншоты)

Список DAG и успешный последний прогон:

![Airflow: список DAG и успешный run](/artifacts/airflow.png)

Вкладка **Graph**: цепочка `scan_for_audio` → **`run_transcription [3]`** (динамическое маппирование на три файла) → `generate_report`, все узлы в статусе успеха:

![Airflow: Graph View и dynamic task mapping](/artifacts/aiflow_graph.png)

Логи задачи **`generate_report`**: строки `Transcription[...]` с текстами; сообщение **`CRITICAL THREAT DETECTED`** появляется в логах **только если** в транскрипте встречается одно из слов *угроза*, *взлом*, *атака* (без совпадений в логе будет строка о том, что ключевые слова не обнаружены):

![Airflow: логи generate_report](/artifacts/airflow_report.png)

## Подводные камни и проектные решения

1. **MLflow в первые ~2 минуты отдаёт `RemoteDisconnected`** — контейнер на старте делает `pip install mlflow boto3`. В compose выставлен `start_period: 180s` и `retries: 12` для healthcheck.
2. **`mlflow.log_artifact()` мог падать с `NoCredentialsError`**, потому что клиентский boto3 не знает endpoint MinIO. В `pipelines/evaluate.py` есть функция `_autoconfig_minio_s3()`, которая при tracking-URI на `localhost/127.0.0.1/::1` через `os.environ.setdefault(...)` проставляет `MLFLOW_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`. Использован `setdefault`, поэтому уже выставленные пользовательские креды (например, для реального AWS) не перебиваются.
3. **Мок-аудио из `scripts/generate_mock_audio.py`** — синусы + белый шум. Whisper «слышит» их как почти-молчание, поэтому в `transcription.txt` встречаются `<empty>`, `CMEX`, `Редактор субтитров А.Семёнова` и т. п. Это ожидаемо и достаточно, чтобы продемонстрировать пайплайн end-to-end без необходимости записи реальных голосов.
4. **Секреты MinIO** хранятся в `.dvc/config.local` (auto-gitignored), а общий `.dvc/config` содержит только URL и endpoint — таким образом репозиторий чист от кредов.
5. **Сборка образа Airflow** тянет `apache/airflow` с Docker Hub; при нестабильной сети возможен `TLS handshake timeout` — повторите `docker compose build` / `make run` позже или проверьте прокси/VPN.
