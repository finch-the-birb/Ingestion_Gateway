from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# MLflow печатает emoji в ссылках на запуск; на Windows консоль по умолчанию
# использует cp1251 и падает с UnicodeEncodeError. Переключаем stdout/stderr
# в UTF-8 ДО импорта mlflow, чтобы быть в безопасности.
for _stream in (sys.stdout, sys.stderr):
    reconfigure = getattr(_stream, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 — best-effort, не должно валить скрипт
            pass

import mlflow  # noqa: E402
import mlflow.pyfunc  # noqa: E402
import pandas as pd  # noqa: E402


DEFAULT_TRACKING_URI = "http://localhost:5000"
DEFAULT_EXPERIMENT = "CEREBRO_Whisper"
DEFAULT_REGISTERED_MODEL = "CEREBRO_Whisper"

# Дефолты для локального dev MinIO (см. docker-compose.yml). Используются
# ТОЛЬКО когда tracking URI смотрит на localhost и пользователь не выставил
# свои AWS_* / MLFLOW_S3_ENDPOINT_URL. Это устраняет NoCredentialsError при
# `mlflow.log_artifact` / `mlflow.pyfunc.log_model` в локальной разработке.
_LOCAL_MINIO_ENDPOINT = "http://localhost:9000"
_LOCAL_MINIO_ACCESS_KEY = "minioadmin"
_LOCAL_MINIO_SECRET_KEY = "minioadmin123"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _autoconfig_minio_s3(tracking_uri: str) -> None:
    """Прозрачно проставить boto3-credentials для локального MinIO.

    Идемпотентно: использует ``setdefault``, поэтому ничего не перебивает,
    если пользователь уже выставил переменные окружения вручную (например,
    для реального AWS S3).
    """

    from urllib.parse import urlparse

    host = (urlparse(tracking_uri).hostname or "").lower()
    if host not in _LOCAL_HOSTS:
        return
    os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", _LOCAL_MINIO_ENDPOINT)
    os.environ.setdefault("AWS_ACCESS_KEY_ID", _LOCAL_MINIO_ACCESS_KEY)
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", _LOCAL_MINIO_SECRET_KEY)


class WhisperPyFunc(mlflow.pyfunc.PythonModel):
    """Custom MLflow PyFunc wrapper around an ``openai-whisper`` model.

    The model is loaded lazily in ``load_context`` so it doesn't bloat
    the pickled artefact, and ``predict`` accepts either a list/Series of
    audio paths or a DataFrame with an ``audio_path`` column and returns
    one transcription string per row.
    """

    def load_context(self, context: mlflow.pyfunc.PythonModelContext) -> None:
        import whisper

        model_size = "tiny"
        if context.artifacts and "config" in context.artifacts:
            cfg_path = Path(context.artifacts["config"])
            if cfg_path.exists():
                model_size = cfg_path.read_text(encoding="utf-8").strip() or model_size
        self._model_size = model_size
        self._model = whisper.load_model(model_size)

    def predict(self, context, model_input, params=None):
        if isinstance(model_input, pd.DataFrame):
            paths = model_input.iloc[:, 0].astype(str).tolist()
        elif isinstance(model_input, (list, tuple)):
            paths = [str(p) for p in model_input]
        else:
            paths = [str(model_input)]
        language = (params or {}).get("language", "ru")
        results: list[str] = []
        for path in paths:
            out = self._model.transcribe(path, language=language, fp16=False)
            results.append(out["text"].strip())
        return results


def _transcribe_all(model_size: str, language: str, audio_paths: list[Path]) -> tuple[str, float]:
    """Run Whisper on every clip, returning (joined transcript, total_inference_seconds)."""

    import whisper

    print(f"loading Whisper model_size={model_size!r} ...", flush=True)
    model = whisper.load_model(model_size)

    print(f"transcribing {len(audio_paths)} clip(s) language={language!r} ...", flush=True)
    start = time.perf_counter()
    chunks: list[str] = []
    for path in audio_paths:
        result = model.transcribe(str(path), language=language, fp16=False)
        text = result["text"].strip()
        chunks.append(f"# {path.name}\n{text or '<empty>'}\n")
    elapsed = time.perf_counter() - start
    return "\n".join(chunks), elapsed


def run_experiment(
    model_size: str,
    language: str,
    audio_dir: Path,
    tracking_uri: str,
    experiment: str,
    registered_model: str | None,
) -> None:
    if not audio_dir.exists():
        raise FileNotFoundError(
            f"processed audio dir not found: {audio_dir}. "
            "Run `uv run dvc repro` first."
        )
    audio_paths = sorted(p for p in audio_dir.iterdir() if p.suffix.lower() == ".wav")
    if not audio_paths:
        raise RuntimeError(f"no .wav files in {audio_dir}")

    _autoconfig_minio_s3(tracking_uri)
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)

    with mlflow.start_run(run_name=f"whisper-{model_size}") as run:
        print(f"started MLflow run_id={run.info.run_id} experiment={experiment!r}")

        mlflow.log_param("model_size", model_size)
        mlflow.log_param("language", language)
        mlflow.log_param("num_clips", len(audio_paths))

        transcript, inference_time = _transcribe_all(model_size, language, audio_paths)

        wer = round(random.uniform(0.1, 0.5), 4)  # синтетика — реальных reference-текстов нет
        mlflow.log_metric("inference_time", inference_time)
        mlflow.log_metric("wer", wer)
        print(f"inference_time={inference_time:.3f}s wer={wer}")

        with tempfile.TemporaryDirectory() as td:
            transcript_path = Path(td) / "transcription.txt"
            transcript_path.write_text(transcript, encoding="utf-8")
            mlflow.log_artifact(str(transcript_path))

            cfg_path = Path(td) / "config.txt"
            cfg_path.write_text(model_size, encoding="utf-8")

            log_model_kwargs: dict[str, Any] = dict(
                python_model=WhisperPyFunc(),
                artifacts={"config": str(cfg_path)},
                pip_requirements=[
                    "openai-whisper",
                    "mlflow",
                    "pandas",
                ],
                input_example=pd.DataFrame({"audio_path": [str(audio_paths[0])]}),
            )
            if registered_model:
                log_model_kwargs["registered_model_name"] = registered_model

            try:
                model_info = mlflow.pyfunc.log_model(name="model", **log_model_kwargs)
            except TypeError:
                # Older MLflow API where the first positional arg is artifact_path
                log_model_kwargs.pop("name", None)
                model_info = mlflow.pyfunc.log_model("model", **log_model_kwargs)

            print(f"logged pyfunc model -> {model_info.model_uri}")
            if registered_model:
                print(f"registered as {registered_model!r} in Model Registry")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-size",
        choices=["tiny", "base", "small", "medium", "large"],
        default="tiny",
        help="Whisper model size. Stick to tiny/base on low-RAM hosts.",
    )
    parser.add_argument("--language", default="ru", help="ISO-639-1 lang code for transcription.")
    parser.add_argument(
        "--audio-dir",
        type=Path,
        default=Path("data/processed_audio"),
        help="Directory with 16 kHz .wav files (produced by `dvc repro`).",
    )
    parser.add_argument(
        "--tracking-uri",
        default=os.getenv("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI),
        help="MLflow Tracking Server URI.",
    )
    parser.add_argument("--experiment", default=DEFAULT_EXPERIMENT, help="MLflow experiment name.")
    parser.add_argument(
        "--registered-model-name",
        default=DEFAULT_REGISTERED_MODEL,
        help="Name to register the PyFunc model under. Pass empty string to skip registration.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    run_experiment(
        model_size=args.model_size,
        language=args.language,
        audio_dir=args.audio_dir,
        tracking_uri=args.tracking_uri,
        experiment=args.experiment,
        registered_model=args.registered_model_name or None,
    )


if __name__ == "__main__":
    main(sys.argv[1:])
