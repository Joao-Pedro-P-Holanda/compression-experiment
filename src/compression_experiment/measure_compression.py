#!/usr/bin/env python3
"""Benchmark the corpus with the compression tools installed by playbook.yml."""

import argparse
import csv
import json
import re
import shutil
import statistics
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SPLIT_FILE = re.compile(r"-(?P<split>dev|test|train)\.txt$")
CSV_FIELDS = [
    "original_file",
    "corpus",
    "split",
    "algorithm",
    "original_size_bytes",
    "compressed_size_bytes",
    "size_reduction_percent",
    "compression_time_seconds",
    "timed_runs",
    "warmup_runs",
    "parameters",
    "compressed_file",
]


@dataclass(frozen=True)
class Algorithm:
    executable: str
    extension: str
    parameters: tuple[str, ...]


ALGORITHMS = {
    "lzma2": Algorithm("xz", ".xz", ("--format=xz", "--lzma2=preset=6", "--stdout")),
    "gzip": Algorithm("gzip", ".gz", ("-6", "--stdout")),
    "bzip2": Algorithm("bzip2", ".bz2", ("-9", "--stdout")),
    "lz4": Algorithm("lz4", ".lz4", ("-1", "--stdout")),
}


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def nonnegative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be at least 0")
    return number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Compress every dev/test/train .txt file with LZMA2, gzip, bzip2, "
            "and LZ4. Times are means over the timed runs."
        )
    )

    _ = parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=PROJECT_ROOT / "Corpus",
        help="corpus root (default: %(default)s)",
    )

    _ = parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "results" / "compression_results.csv",
        help="CSV destination (default: %(default)s)",
    )

    _ = parser.add_argument(
        "--runs", type=positive_int, default=5, help="timed runs (default: 5)"
    )

    _ = parser.add_argument(
        "--warmups",
        type=nonnegative_int,
        default=1,
        help="untimed runs before timing (default: 1)",
    )

    return parser.parse_args()


def find_input_files(corpus_dir: Path) -> list[Path]:
    return sorted(
        path for path in corpus_dir.rglob("*.txt") if SPLIT_FILE.search(path.name)
    )


def run_compression(input_path: Path, output_path: Path, algorithm: Algorithm) -> float:
    temporary_path = output_path.with_name(f".{output_path.name}.tmp")
    command = [algorithm.executable, *algorithm.parameters, "--", str(input_path)]

    try:
        with temporary_path.open("wb") as destination:
            start = time.perf_counter()
            completed = subprocess.run(
                command,
                stdout=destination,
                stderr=subprocess.PIPE,
                check=False,
            )
            elapsed = time.perf_counter() - start

        if completed.returncode != 0:
            error = completed.stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"{' '.join(command)} failed with exit code {completed.returncode}: {error}"
            )

        temporary_path.replace(output_path)
        return elapsed
    finally:
        temporary_path.unlink(missing_ok=True)


def benchmark_file(
    input_path: Path,
    project_root: Path,
    runs: int,
    warmups: int,
) -> list[dict[str, str | int | float]]:
    rows: list[dict[str, str | int | float]] = []
    original_size = input_path.stat().st_size
    split_match = SPLIT_FILE.search(input_path.name)
    assert split_match is not None

    for name, algorithm in ALGORITHMS.items():
        output_path = input_path.with_name(input_path.name + algorithm.extension)

        for _ in range(warmups):
            run_compression(input_path, output_path, algorithm)

        timings = [
            run_compression(input_path, output_path, algorithm) for _ in range(runs)
        ]
        compressed_size = output_path.stat().st_size
        reduction = (
            (original_size - compressed_size) / original_size * 100
            if original_size
            else 0.0
        )
        relative_input = input_path.relative_to(project_root)
        relative_output = output_path.relative_to(project_root)
        rows.append(
            {
                "original_file": relative_input.as_posix(),
                "corpus": input_path.parent.name,
                "split": split_match.group("split"),
                "algorithm": name,
                "original_size_bytes": original_size,
                "compressed_size_bytes": compressed_size,
                "size_reduction_percent": round(reduction, 6),
                "compression_time_seconds": round(statistics.fmean(timings), 9),
                "timed_runs": runs,
                "warmup_runs": warmups,
                "parameters": json.dumps(algorithm.parameters),
                "compressed_file": relative_output.as_posix(),
            }
        )
        print(
            f"{relative_input} | {name}: {statistics.fmean(timings):.6f}s, {reduction:.2f}% reduction",
            flush=True,
        )

    return rows


def main() -> None:
    args = parse_args()
    corpus_dir = args.corpus_dir.resolve()
    output_csv = args.output.resolve()

    missing_tools = [
        algorithm.executable
        for algorithm in ALGORITHMS.values()
        if shutil.which(algorithm.executable) is None
    ]
    if missing_tools:
        raise SystemExit(
            "Missing compression tools: " + ", ".join(sorted(set(missing_tools)))
        )
    if not corpus_dir.is_dir():
        raise SystemExit(f"Corpus directory does not exist: {corpus_dir}")

    input_files = find_input_files(corpus_dir)
    if not input_files:
        raise SystemExit(f"No dev/test/train .txt files found in {corpus_dir}")

    rows = []
    for input_path in input_files:
        rows.extend(
            benchmark_file(input_path, corpus_dir.parent, args.runs, args.warmups)
        )

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {output_csv}")


if __name__ == "__main__":
    main()
