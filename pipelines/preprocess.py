from __future__ import annotations

import argparse
from pathlib import Path

import librosa
import soundfile as sf

TARGET_SAMPLE_RATE = 16_000
SUPPORTED_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}


def preprocess_file(
    src: Path,
    dst_dir: Path,
    sample_rate: int = TARGET_SAMPLE_RATE,
) -> Path:
    """Resample one audio file to mono 16 kHz PCM_16 WAV; return the output path."""

    samples, _ = librosa.load(src, sr=sample_rate, mono=True)
    dst = dst_dir / f"{src.stem}.wav"
    sf.write(dst, samples, sample_rate, subtype="PCM_16")
    return dst


def preprocess_dir(
    src_dir: Path,
    dst_dir: Path,
    sample_rate: int = TARGET_SAMPLE_RATE,
) -> list[Path]:
    if not src_dir.exists():
        raise FileNotFoundError(f"raw audio dir does not exist: {src_dir}")
    dst_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    audio_files = sorted(
        p
        for p in src_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
    )
    if not audio_files:
        raise RuntimeError(f"no audio files found in {src_dir}")
    for src in audio_files:
        dst = preprocess_file(src, dst_dir, sample_rate=sample_rate)
        written.append(dst)
        print(f"preprocess: {src} -> {dst} @ {sample_rate} Hz")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/raw_audio"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed_audio"))
    parser.add_argument("--sample-rate", type=int, default=TARGET_SAMPLE_RATE)
    args = parser.parse_args()
    preprocess_dir(args.input_dir, args.output_dir, sample_rate=args.sample_rate)


if __name__ == "__main__":
    main()
