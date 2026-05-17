from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf


RAW_SAMPLE_RATE = 44_100
CLIP_DURATION_SECONDS = 2.0

CLIPS: list[dict] = [
    {"name": "clip_threat_detected.wav", "kind": "sine", "frequency": 440.0},
    {"name": "clip_all_clear.wav", "kind": "sine", "frequency": 880.0},
    {"name": "clip_noise.wav", "kind": "noise"},
]


def _sine(frequency: float, duration: float, sample_rate: int) -> np.ndarray:
    t = np.linspace(0.0, duration, int(sample_rate * duration), endpoint=False)
    return 0.3 * np.sin(2.0 * np.pi * frequency * t)


def _noise(duration: float, sample_rate: int, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 0.1 * rng.standard_normal(int(sample_rate * duration))


def generate(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for clip in CLIPS:
        if clip["kind"] == "sine":
            samples = _sine(clip["frequency"], CLIP_DURATION_SECONDS, RAW_SAMPLE_RATE)
        else:
            samples = _noise(CLIP_DURATION_SECONDS, RAW_SAMPLE_RATE)
        path = output_dir / clip["name"]
        sf.write(path, samples.astype(np.float32), RAW_SAMPLE_RATE, subtype="PCM_16")
        written.append(path)
        print(f"wrote {path} ({samples.size} samples @ {RAW_SAMPLE_RATE} Hz)")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/raw_audio"),
        help="Where to write the mock .wav clips.",
    )
    args = parser.parse_args()
    generate(args.output_dir)


if __name__ == "__main__":
    main()
