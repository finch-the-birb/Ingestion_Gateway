from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from airflow.sdk import DAG, task

RAW_AUDIO_DIR = Path("/opt/airflow/data/raw_audio")
AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".opus"}


@task
def scan_for_audio() -> list[str]:
    """Return sorted list of audio file paths under raw_audio."""
    if not RAW_AUDIO_DIR.is_dir():
        return []
    paths: list[str] = []
    for p in sorted(RAW_AUDIO_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES:
            paths.append(str(p.resolve()))
    return paths


@task
def run_transcription(file_path: str) -> str:
    """Transcribe a single audio file with Whisper (tiny model)."""
    import whisper

    model = whisper.load_model("tiny")
    result = model.transcribe(file_path)
    return (result.get("text") or "").strip()


@task
def generate_report(transcriptions: list[str]) -> None:
    """Scan transcripts for threat keywords; log status and any CRITICAL line."""
    keywords = ("угроза", "взлом", "атака")
    log = logging.getLogger("airflow.task")

    for i, text in enumerate(transcriptions):
        log.info("Transcription[%s]: %s", i, text)

    threat = False
    for text in transcriptions:
        lower = text.lower()
        if any(k in lower for k in keywords):
            threat = True
            break

    if threat:
        log.info("CRITICAL THREAT DETECTED")
    else:
        log.info("No threat keywords detected in transcriptions.")


with DAG(
    dag_id="cerebro_whisper_pipeline",
    start_date=datetime(2024, 1, 1),
    schedule=None,
    catchup=False,
    tags=["cerebro", "whisper", "homework"],
    doc_md="Scan raw audio, transcribe in parallel (mapped), then report threats.",
) as dag:
    audio_paths = scan_for_audio()
    transcripts = run_transcription.expand(file_path=audio_paths)
    generate_report(transcripts)
