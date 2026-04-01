import sys
import os
import asyncio
import signal
import grpc
import logging
import structlog
import psutil
import numpy as np
from concurrent.futures import ProcessPoolExecutor

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"
sys.path.insert(
    0,
    os.path.abspath(os.path.join(os.path.dirname(__file__), '../proto'))
)

import service_pb2  # noqa: E402
import service_pb2_grpc  # noqa: E402

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    format="%(message)s",
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/core.log")
    ]
)

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer()
    ],
    logger_factory=structlog.stdlib.LoggerFactory(),
)
logger = structlog.get_logger()


def compute_features_heavy(data: bytes) -> dict:
    """CPU-bound задача. Выполнять только в отдельном процессе!"""

    size = min(len(data) // 100, 300)
    if size == 0:  # Защита от нулевого размера матрицы
        size = 1

    matrix = np.random.rand(size, size)
    # имитация расчета спектрограммы
    _ = np.linalg.svd(matrix)

    return {"status": "processed", "matrix_size": size}


class IngestionProcessor(service_pb2_grpc.IngestionCoreServicer):
    def __init__(self, executor: ProcessPoolExecutor):
        self.executor = executor

    async def ProcessAudio(
        self,
        request: service_pb2.ProcessRequest,
        context: grpc.aio.ServicerContext
    ):
        # Observability
        metadata = dict(context.invocation_metadata())
        trace_id = metadata.get("trace_id", "unknown")

        # Привязываем trace_id к логгеру
        log = logger.bind(trace_id=trace_id)

        # Для сбора времени
        loop = asyncio.get_running_loop()
        start_time = loop.time()

        log.info(event="request_started", agent_id=request.agent_id)

        # Fail fast
        if not request.payload:
            log.warning(event="empty_payload")
            # Мгновенно обрываем запрос с gRPC-ошибкой
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "Payload length is 0"
            )

        # Memory circuit breaker
        ram_percent = psutil.virtual_memory().percent
        if ram_percent > 90.0:  # для теста 503 сделать `> 1.0`
            log.error(event="out_of_memory", ram=ram_percent)
            await context.abort(
                grpc.StatusCode.RESOURCE_EXHAUSTED,
                "Server is overloaded"
            )

        # Non-blocking I/O
        try:
            # Передаем задачу в ProcessPoolExecutor
            result = await loop.run_in_executor(
                self.executor,
                compute_features_heavy,
                request.payload
            )

            # Вычисляем длительность для логов по ТЗ
            duration_ms = int((loop.time() - start_time) * 1000)
            log.info(
                event="heavy_compute_finished",
                duration_ms=duration_ms
            )

            return service_pb2.ProcessResponse(
                status=result["status"],
                trace_id=trace_id
            )

        except Exception as e:
            log.error(event="internal_error", error=str(e))
            await context.abort(
                grpc.StatusCode.INTERNAL,
                "Internal calculation error"
            )


async def serve():
    # Создаем пул процессов
    executor = ProcessPoolExecutor(max_workers=4)  # можно os.cpu_count()

    server = grpc.aio.server()
    service_pb2_grpc.add_IngestionCoreServicer_to_server(
        IngestionProcessor(executor),
        server
    )

    listen_addr = '[::]:50051'
    server.add_insecure_port(listen_addr)

    logger.info(event="server_started", address=listen_addr)
    await server.start()

    # Graceful shutdown
    shutdown_event = asyncio.Event()

    def handle_sigterm(*_):
        logger.info(event="shutdown_initiated")
        shutdown_event.set()

    # Обработчики системных сигналов (Ctrl+C, kill)
    loop = asyncio.get_running_loop()
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, handle_sigterm)
    except NotImplementedError:
        # Для совместимости с Windows
        pass

    try:
        await shutdown_event.wait()
    except KeyboardInterrupt:
        logger.info(event="shutdown_initiated")

    # Получили сигнал -> останавливаем сервер
    logger.info(event="stopping_grpc_server")
    await server.stop(grace=5)

    # Дожидаемся завершения пула процессов
    logger.info(event="waiting_for_processes")
    executor.shutdown(wait=True)

    logger.info(event="server_shutdown_complete")


if __name__ == '__main__':
    asyncio.run(serve())
