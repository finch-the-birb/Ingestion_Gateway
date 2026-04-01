.PHONY: install generate run-core run-gateway run-load-test run stop healthcheck lint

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
