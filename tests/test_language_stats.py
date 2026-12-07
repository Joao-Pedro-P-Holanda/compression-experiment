"""Testes para a condensação das estatísticas por idioma."""

import csv
import tempfile
import unittest
from pathlib import Path

from compression_experiment.language_stats import (
    language_name,
    main,
    read_statistics,
    summarize,
)

STATISTICS_CSV = """\
corpus,language,split,word_count,mean_word_length,min_word_length,max_word_length,type_token_ratio,mean_lemma_morphological_variation,min_lemma_morphological_variation,max_lemma_morphological_variation
en_a-ud-dev,en,dev,100,4.0,1,14,0.5,1.5,1,3
en_b-ud-test,en,test,200,6.0,2,20,0.7,2.5,1,6
pt_a-ud-dev,pt,dev,300,5.0,1,10,0.3,3.5,2,5
"""


class SummarizeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_csv(self, content: str) -> Path:
        path = self.tmp_path / "text-statistics.csv"
        _ = path.write_text(content, encoding="utf-8")
        return path

    def test_summarizes_each_language_and_metric(self) -> None:
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = summarize(rows)

        self.assertEqual(len(summary), 8)  # 2 idiomas x 4 métricas
        self.assertEqual({row["language"] for row in summary}, {"en", "pt"})
        self.assertEqual(
            {row["metric"] for row in summary},
            {
                "word_count",
                "mean_word_length",
                "type_token_ratio",
                "mean_lemma_morphological_variation",
            },
        )

    def test_means_are_unweighted(self) -> None:
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = {(row["language"], row["metric"]): row for row in summarize(rows)}

        # Média simples dos dois arquivos em inglês: (100 + 200) / 2.
        self.assertEqual(summary[("en", "word_count")]["mean"], 150.0)
        self.assertEqual(summary[("en", "mean_word_length")]["mean"], 5.0)
        self.assertEqual(summary[("en", "type_token_ratio")]["mean"], 0.6)

    def test_median_and_extremes(self) -> None:
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = {(row["language"], row["metric"]): row for row in summarize(rows)}

        english = summary[("en", "word_count")]
        self.assertEqual(english["median"], 150.0)
        self.assertEqual(english["min"], 100.0)
        self.assertEqual(english["max"], 200.0)
        self.assertEqual(english["files"], 2)

    def test_extremes_come_from_the_per_corpus_min_and_max(self) -> None:
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = {(row["language"], row["metric"]): row for row in summarize(rows)}

        # Mínimo = menor min_* do idioma; máximo = maior max_* do idioma.
        self.assertEqual(summary[("en", "mean_word_length")]["min"], 1.0)
        self.assertEqual(summary[("en", "mean_word_length")]["max"], 20.0)
        self.assertEqual(
            summary[("en", "mean_lemma_morphological_variation")]["min"], 1.0
        )
        self.assertEqual(
            summary[("en", "mean_lemma_morphological_variation")]["max"], 6.0
        )

    def test_extremes_are_not_taken_from_the_means(self) -> None:
        # As médias (4.0 e 6.0) limitariam o mínimo a 4.0 e o máximo a 6.0,
        # mas os extremos reais vão de 1 a 20.
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = {(row["language"], row["metric"]): row for row in summarize(rows)}

        word_length = summary[("en", "mean_word_length")]
        self.assertEqual(word_length["mean"], 5.0)
        self.assertLess(word_length["min"], word_length["mean"])
        self.assertGreater(word_length["max"], word_length["mean"])

    def test_total_only_for_count_metrics(self) -> None:
        rows = read_statistics(self.write_csv(STATISTICS_CSV))
        summary = {(row["language"], row["metric"]): row for row in summarize(rows)}

        self.assertEqual(summary[("en", "word_count")]["total"], 300.0)
        self.assertEqual(summary[("pt", "word_count")]["total"], 300.0)
        self.assertEqual(summary[("en", "type_token_ratio")]["total"], "")
        self.assertEqual(summary[("en", "mean_word_length")]["total"], "")

    def test_language_names(self) -> None:
        self.assertEqual(language_name("en"), "English")
        self.assertEqual(language_name("pt"), "Portuguese")
        self.assertEqual(language_name("es"), "Spanish")
        self.assertEqual(language_name("zz"), "zz")

    def test_missing_column_raises(self) -> None:
        path = self.write_csv("corpus,language,word_count\na,en,1\n")
        with self.assertRaises(ValueError):
            read_statistics(path)


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_csv(self, content: str) -> Path:
        path = self.tmp_path / "text-statistics.csv"
        path.write_text(content, encoding="utf-8")
        return path

    def test_writes_summary_csv(self) -> None:
        source = self.write_csv(STATISTICS_CSV)
        output = self.tmp_path / "results" / "language-statistics.csv"

        exit_code = main(["--input", str(source), "--output", str(output), "--quiet"])

        self.assertEqual(exit_code, 0)
        with output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["language_name"], "English")
        self.assertEqual(rows[0]["metric"], "word_count")

    def test_split_filter(self) -> None:
        source = self.write_csv(STATISTICS_CSV)
        output = self.tmp_path / "results" / "language-statistics.csv"

        exit_code = main(
            [
                "--input",
                str(source),
                "--output",
                str(output),
                "--split",
                "dev",
                "--quiet",
            ]
        )

        self.assertEqual(exit_code, 0)
        with output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        # Apenas en (dev) e pt (dev).
        self.assertEqual({row["language"] for row in rows}, {"en", "pt"})
        self.assertEqual(
            {row["metric"]: row for row in rows}["word_count"]["files"], "1"
        )

    def test_missing_input_returns_error(self) -> None:
        exit_code = main(
            [
                "--input",
                str(self.tmp_path / "missing.csv"),
                "--output",
                str(self.tmp_path / "out.csv"),
                "--quiet",
            ]
        )
        self.assertEqual(exit_code, 2)


if __name__ == "__main__":
    unittest.main()
