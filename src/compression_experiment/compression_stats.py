"""
Condensa os resultados de compressão por arquivo e algoritmo
(``results/compression_results.csv``) em estatísticas por idioma e algoritmo.

Para cada idioma e algoritmo, cada métrica é resumida com o número de
arquivos, o total, a média, a mediana, o desvio padrão, o mínimo e o máximo.
A média é calculada sem ponderação: cada arquivo do idioma pesa o mesmo.

Os totais de tamanho e de tempo de compressão são somados. O total da
percentual de redução fica vazio, pois somar percentuais de arquivos diferentes
não tem significado.
"""

import argparse
import csv
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = PROJECT_ROOT / "results" / "compression_results.csv"
DEFAULT_OUTPUT = PROJECT_ROOT / "results" / "compression-language-statistics.csv"

ALGORITHM_ORDER = ("lzma2", "gzip", "bzip2", "lz4")

# Métricas resumidas, na ordem em que aparecem no CSV.
METRIC_ORDER = (
    "original_size_bytes",
    "compressed_size_bytes",
    "size_reduction_percent",
    "compression_time_seconds",
)

# Métricas em que a soma dos valores tem significado.
TOTAL_METRICS = frozenset(
    {
        "original_size_bytes",
        "compressed_size_bytes",
        "compression_time_seconds",
    }
)

# Todas as colunas que o script utiliza do CSV de entrada.
REQUIRED_COLUMNS = (
    "original_file",
    "corpus",
    "split",
    "algorithm",
    "original_size_bytes",
    "compressed_size_bytes",
    "size_reduction_percent",
    "compression_time_seconds",
)

LANGUAGE_NAMES = {
    "en": "English",
    "pt": "Portuguese",
    "es": "Spanish",
}

LANGUAGE_CODE = re.compile(r"^(?P<code>[a-z]{2,3})_", re.IGNORECASE)
CORPUS_LANGUAGES = {
    "UD_English": "en",
    "UD_Portuguese": "pt",
    "UD_Spanish": "es",
}

CSV_FIELDS = (
    "language",
    "language_name",
    "algorithm",
    "metric",
    "files",
    "total",
    "mean",
    "median",
    "std_dev",
    "min",
    "max",
)


def language_name(language: str) -> str:
    """Nome do idioma a partir do código de duas letras."""
    return LANGUAGE_NAMES.get(language, language)


def detect_language(row: dict[str, str]) -> str:
    """Identifica o idioma pelo nome do arquivo original ou do corpus."""
    original_file = (row.get("original_file") or "").strip()
    filename = Path(original_file).name
    match = LANGUAGE_CODE.match(filename)
    if match is not None:
        return match.group("code").lower()

    corpus = (row.get("corpus") or "").strip()
    for prefix, language in CORPUS_LANGUAGES.items():
        if corpus == prefix or corpus.startswith(f"{prefix}-"):
            return language

    raise ValueError(
        f"Não foi possível identificar o idioma de {original_file or corpus or '?':s}"
    )


def read_results(path: Path) -> list[dict[str, str]]:
    """Lê os resultados de compressão por arquivo e algoritmo."""
    with path.open(newline="", encoding="utf-8") as results_file:
        reader = csv.DictReader(results_file)
        fieldnames = reader.fieldnames or []
        missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
        if missing:
            raise ValueError(f"Colunas ausentes em {path}: {', '.join(missing)}")
        return list(reader)


def _algorithm_sort_key(algorithm: str) -> tuple[int, int | str]:
    """Mantém a ordem dos algoritmos do benchmark e aceita outros valores."""
    try:
        return (0, ALGORITHM_ORDER.index(algorithm))
    except ValueError:
        return (1, algorithm)


def summarize(
    rows: list[dict[str, str]],
) -> list[dict[str, str | int | float]]:
    """Resume as métricas por idioma e algoritmo, sem ponderar por arquivo."""
    by_group: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for row in rows:
        language = detect_language(row)
        algorithm = (row.get("algorithm") or "").strip()
        if not algorithm:
            raise ValueError(f"Algoritmo ausente em {row.get('original_file', '?')}")

        for column in METRIC_ORDER:
            raw_value = (row.get(column) or "").strip()
            if not raw_value:
                continue
            try:
                value = float(raw_value)
            except ValueError as error:
                raise ValueError(
                    f"Valor inválido para '{column}' em {row.get('original_file', '?')}: {raw_value!r}"
                ) from error
            by_group[(language, algorithm)][column].append(value)

    summary: list[dict[str, str | int | float]] = []
    for language, algorithm in sorted(
        by_group,
        key=lambda group: (group[0], _algorithm_sort_key(group[1])),
    ):
        columns = by_group[(language, algorithm)]
        for metric in METRIC_ORDER:
            values = columns.get(metric)
            if not values:
                continue

            summary.append(
                {
                    "language": language,
                    "language_name": language_name(language),
                    "algorithm": algorithm,
                    "metric": metric,
                    "files": len(values),
                    "total": (round(sum(values), 6) if metric in TOTAL_METRICS else ""),
                    "mean": round(statistics.fmean(values), 6),
                    "median": round(statistics.median(values), 6),
                    "std_dev": (
                        round(statistics.stdev(values), 6) if len(values) > 1 else 0.0
                    ),
                    "min": round(min(values), 6),
                    "max": round(max(values), 6),
                }
            )
    return summary


def write_csv(rows: list[dict[str, str | int | float]], output: Path) -> None:
    """Grava o resumo em CSV, sobrescrevendo o arquivo anterior."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def print_summary(rows: list[dict[str, str | int | float]]) -> None:
    """Mostra o resumo no terminal."""
    header = (
        f"{'idioma':8} {'algoritmo':10} {'métrica':30} "
        f"{'arquivos':>8} {'média':>12} {'mediana':>12}"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        print(
            f"""
            {row["language"]:8} {row["algorithm"]:10} {row["metric"]:30}
            {row["files"]:>8} {row["mean"]:>12} {row["median"]:>12}
            """
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Condensa os resultados de compressão em estatísticas gerais por "
            "idioma e algoritmo."
        )
    )
    _ = parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="CSV de resultados de compressão (padrão: %(default)s)",
    )
    _ = parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="CSV de saída (padrão: %(default)s)",
    )
    _ = parser.add_argument(
        "--split",
        choices=("dev", "test", "train"),
        help="considera apenas um split do CSV de entrada",
    )
    _ = parser.add_argument(
        "--algorithm",
        choices=ALGORITHM_ORDER,
        help="considera apenas um algoritmo do CSV de entrada",
    )
    _ = parser.add_argument(
        "--quiet",
        action="store_true",
        help="não imprime o resumo no terminal",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_csv = args.input.resolve()
    output_csv = args.output.resolve()

    if not input_csv.is_file():
        print(f"Arquivo não encontrado: {input_csv}", file=sys.stderr)
        return 2

    try:
        rows = read_results(input_csv)
    except ValueError as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 2

    if args.split:
        rows = [row for row in rows if row.get("split") == args.split]
    if args.algorithm:
        rows = [row for row in rows if row.get("algorithm") == args.algorithm]

    if not rows:
        print(f"Nenhuma linha em {input_csv}", file=sys.stderr)
        return 2

    try:
        summary = summarize(rows)
    except ValueError as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 2

    write_csv(summary, output_csv)
    if not args.quiet:
        print_summary(summary)
    print(f"{len(summary)} linhas gravadas em {output_csv}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
