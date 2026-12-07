"""
Esse script condensa as estatísticas por arquivo (results/text-statistics.csv)
em estatísticas gerais por idioma.

Para cada idioma, cada métrica é resumida com o número de arquivos, o total, a
média, a mediana, o desvio padrão, o mínimo e o máximo. A média é calculada sem
ponderação: cada arquivo do idioma pesa o mesmo.

O mínimo e o máximo de `mean_word_length` e de
`mean_lemma_morphological_variation` não vêm das médias dos arquivos: eles
usam as colunas `min_*` e `max_*` de cada corpus, ou seja, os extremos reais
das palavras e dos LEMAs do corpus.

A coluna `total` só é preenchida para métricas de contagem (word_count), onde
representa o total de palavras do idioma; a soma de razões (TTR, tamanho médio
de palavra, variação morfológica) não tem significado e fica vazia.
"""

import argparse
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = PROJECT_ROOT / "results" / "text-statistics.csv"
DEFAULT_OUTPUT = PROJECT_ROOT / "results" / "language-statistics.csv"

# Métricas resumidas, na ordem em que aparecem no CSV.
METRIC_ORDER = (
    "word_count",
    "type_token_ratio",
    "mean_word_length",
    "mean_lemma_morphological_variation",
)

# Colunas de onde vêm o mínimo e o máximo de cada métrica.
EXTREME_SOURCES = {
    "word_count": ("word_count", "word_count"),
    "type_token_ratio": ("type_token_ratio", "type_token_ratio"),
    "mean_word_length": ("min_word_length", "max_word_length"),
    "mean_lemma_morphological_variation": (
        "min_lemma_morphological_variation",
        "max_lemma_morphological_variation",
    ),
}

# Todas as colunas que o script utiliza do CSV de entrada.
REQUIRED_COLUMNS = (
    "language",
    "word_count",
    "type_token_ratio",
    "mean_word_length",
    "min_word_length",
    "max_word_length",
    "mean_lemma_morphological_variation",
    "min_lemma_morphological_variation",
    "max_lemma_morphological_variation",
)

# Métricas em que a soma dos valores tem significado.
COUNT_METRICS = frozenset({"word_count"})

LANGUAGE_NAMES = {
    "en": "English",
    "pt": "Portuguese",
    "es": "Spanish",
}

CSV_FIELDS = (
    "language",
    "language_name",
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


def read_statistics(path: Path) -> list[dict[str, str]]:
    """Lê as estatísticas por arquivo."""
    with path.open(newline="", encoding="utf-8") as stats_file:
        reader = csv.DictReader(stats_file)
        fieldnames = reader.fieldnames or []
        missing = [field for field in REQUIRED_COLUMNS if field not in fieldnames]
        if missing:
            raise ValueError(f"Colunas ausentes em {path}: {', '.join(missing)}")
        return list(reader)


def summarize(rows: list[dict[str, str]]) -> list[dict[str, str | int | float]]:
    """Resume as métricas por idioma, sem ponderar por arquivo."""
    by_language: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        language = row["language"]
        for column in REQUIRED_COLUMNS:
            if column == "language":
                continue
            raw_value = (row.get(column) or "").strip()
            if not raw_value:
                continue
            try:
                value = float(raw_value)
            except ValueError as error:
                raise ValueError(
                    f"Valor inválido para '{column}' em {row.get('corpus', '?')}: {raw_value!r}"
                ) from error
            by_language[language][column].append(value)

    summary: list[dict[str, str | int | float]] = []
    for language in sorted(by_language):
        columns = by_language[language]
        for metric in METRIC_ORDER:
            values = columns.get(metric)
            if not values:
                continue
            min_column, max_column = EXTREME_SOURCES[metric]
            minimums = columns.get(min_column, [])
            maximums = columns.get(max_column, [])

            summary.append(
                {
                    "language": language,
                    "language_name": language_name(language),
                    "metric": metric,
                    "files": len(values),
                    "total": (round(sum(values), 6) if metric in COUNT_METRICS else ""),
                    "mean": round(statistics.fmean(values), 6),
                    "median": round(statistics.median(values), 6),
                    "std_dev": (
                        round(statistics.stdev(values), 6) if len(values) > 1 else 0.0
                    ),
                    "min": round(min(minimums), 6) if minimums else "",
                    "max": round(max(maximums), 6) if maximums else "",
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
        f"{'idioma':8} {'métrica':30} {'arquivos':>8} {'média':>12} {'mediana':>12}"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        print(
            f"{row['language']:8} {row['metric']:30} {row['files']:>8} {row['mean']:>12} {row['median']:>12}"
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Condensa as estatísticas por arquivo em estatísticas gerais por idioma."
        )
    )

    _ = parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="CSV de estatísticas por arquivo (padrão: %(default)s)",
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
        rows = read_statistics(input_csv)
    except ValueError as error:
        print(f"ERRO: {error}", file=sys.stderr)
        return 2

    if args.split:
        rows = [row for row in rows if row.get("split") == args.split]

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
