.PHONY: install generate run-core run-gateway run-load-test run stop healthcheck lint \
        mlflow-up mlflow-down mlflow-logs mlflow-inspect \
        airflow-init airflow-up airflow-down airflow-logs \
        mock-audio dvc-repro dvc-push dvc-pull dvc-status \
        evaluate-tiny evaluate-base evaluate verify-dz

AIRFLOW_SERVICES := airflow-postgres airflow-init airflow-apiserver airflow-scheduler airflow-dag-processor


install:
	uv sync

generate:
	uv run python -m grpc_tools.protoc -I./proto --python_out=./proto --grpc_python_out=./proto ./proto/service.proto

run-core:
	uv run python core/server.py

run-gateway:
	uv run uvicorn gateway.main:app --host 0.0.0.0 --port 8000

run-load-test:
	uv run locust -f locustfile.py

run:
	docker compose up -d --build

stop:
	docker compose down

healthcheck:
	@echo === Docker Containers ===
	@docker ps
	@echo === Health Check ===
	@curl http://localhost:8000/health

lint:
	uv run flake8 . --count --show-source --statistics

mlflow-up:
	docker compose up -d minio minio-init mlflow
	@echo "MinIO console: http://localhost:9001  (minioadmin / minioadmin123)"
	@echo "MLflow UI    : http://localhost:5000  (станет healthy через 1.5-3 мин)"

mlflow-down:
	docker compose down

mlflow-logs:
	docker compose logs --tail 50 mlflow

airflow-init:
	docker compose build airflow-init
	docker compose run --rm airflow-init

airflow-up:
	docker compose up -d --build $(AIRFLOW_SERVICES)
	@echo "Airflow UI (API server): http://localhost:8080  (airflow / airflow)"

airflow-down:
	docker compose rm -s -f airflow-apiserver airflow-scheduler airflow-dag-processor airflow-init airflow-postgres

airflow-logs:
	docker compose logs -f --tail 100 airflow-scheduler airflow-apiserver

mock-audio:
	uv run python scripts/generate_mock_audio.py

dvc-repro:
	uv run dvc repro

dvc-push:
	uv run dvc push

dvc-pull:
	uv run dvc pull

dvc-status:
	uv run dvc status -c

evaluate-tiny:
	uv run python pipelines/evaluate.py --model-size tiny

evaluate-base:
	uv run python pipelines/evaluate.py --model-size base

evaluate: evaluate-tiny evaluate-base

mlflow-inspect:
	uv run python scripts/inspect_mlflow.py

verify-dz: mlflow-up mock-audio dvc-repro dvc-push evaluate mlflow-inspect
	@echo ""
	@echo "MLflow Experiments : http://localhost:5000/#/experiments"
	@echo "MLflow Models      : http://localhost:5000/#/models/CEREBRO_Whisper"
	@echo "MinIO dvc-bucket   : http://localhost:9001/browser/dvc-bucket"
