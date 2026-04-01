import sys
import os
import uuid
import grpc
import logging
import structlog
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

sys.path.insert(
    0,
    os.path.abspath(os.path.join(os.path.dirname(__file__), '../proto'))
)

import service_pb2  # noqa: E402
import service_pb2_grpc  # noqa: E402

os.makedirs("logs", exist_ok=True)

# Настройка логгера Python
logging.basicConfig(
    format="%(message)s",
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/gateway.log")
    ]
)

# Настройка structlog
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer()
    ],
    logger_factory=structlog.stdlib.LoggerFactory(),
)
logger = structlog.get_logger()

app = FastAPI(title="Ingestion Gateway")


@app.get("/health")
async def health_check():
    return {"status": "ok"}


# Fail fast
class AudioRequest(BaseModel):
    agent_id: str = Field(
        ...,
        strict=True,
        description="ID агента-отправителя"
    )
    payload: bytes = Field(..., description="Сырые байты аудио (в base64)")


# Адрес gRPC ядра (читается из переменной окружения)
GRPC_HOST = os.getenv("GRPC_HOST", "localhost:50051")


@app.post("/process")
async def process_audio(request_data: AudioRequest, request: Request):
    # Observability: Генерируем уникальный trace_id
    trace_id = str(uuid.uuid4())

    # Логгер с привязанным trace_id
    log = logger.bind(trace_id=trace_id)

    log.info(event="request_started", agent_id=request_data.agent_id)

    # gRPC
    try:
        async with grpc.aio.insecure_channel(GRPC_HOST) as channel:
            # Создаем "заглушку" для вызова методов
            stub = service_pb2_grpc.IngestionCoreStub(channel)

            grpc_request = service_pb2.ProcessRequest(
                agent_id=request_data.agent_id,
                payload=request_data.payload
            )

            grpc_metadata = (
                ("trace_id", trace_id),
            )

            log.info(event="grpc_call_started")

            response = await stub.ProcessAudio(
                grpc_request,
                metadata=grpc_metadata,
                timeout=5.0  # Защита от бесконечного ожидания
            )

            log.info(event="request_finished", status=response.status)

            return {
                "status": response.status,
                "trace_id": response.trace_id
            }

    # Обработка gRPC ошибок и проброс клиенту
    except grpc.aio.AioRpcError as e:
        log.error(
            event="grpc_error",
            error_code=e.code().name,
            details=e.details()
        )

        # gRPC статусы в HTTP статусы
        if e.code() == grpc.StatusCode.INVALID_ARGUMENT:
            raise HTTPException(status_code=400, detail=e.details())
        elif e.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
            # 503 статус
            raise HTTPException(
                status_code=503,
                detail="Service Unavailable (Overloaded)"
            )
        else:
            raise HTTPException(
                status_code=500,
                detail="Internal Server Error"
            )
