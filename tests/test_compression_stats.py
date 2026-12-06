"""Testes para a condensação dos resultados de compressão por idioma."""

import csv
import tempfile
import unittest
from pathlib import Path

from compression_experiment.compression_stats import (
    detect_language,
    main,
    read_results,
    summarize,
)

COMPRESSION_CSV = """\
original_file,corpus,split,algorithm,original_size_bytes,compressed_size_bytes,size_reduction_percent,compression_time_seconds,timed_runs,warmup_runs,parameters,compressed_file
Corpus/UD_English-A/en_a-ud-dev.txt,UD_English-A,dev,lzma2,100,40,60,0.1,1,0,[],Corpus/UD_English-A/en_a-ud-dev.txt.xz
Corpus/UD_English-B/en_b-ud-test.txt,UD_English-B,test,lzma2,200,120,40,0.3,1,0,[],Corpus/UD_English-B/en_b-ud-test.txt.xz
Corpus/UD_English-A/en_a-ud-dev.txt,UD_English-A,dev,gzip,100,50,50,0.2,1,0,[],Corpus/UD_English-A/en_a-ud-dev.txt.gz
Corpus/UD_English-B/en_b-ud-test.txt,UD_English-B,test,gzip,200,100,50,0.4,1,0,[],Corpus/UD_English-B/en_b-ud-test.txt.gz
Corpus/UD_Portuguese-A/pt_a-ud-dev.txt,UD_Portuguese-A,dev,lzma2,300,90,70,0.5,1,0,[],Corpus/UD_Portuguese-A/pt_a-ud-dev.txt.xz
"""


class SummarizeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_csv(self, content: str = COMPRESSION_CSV) -> Path:
        path = self.tmp_path / "compression_results.csv"
        path.write_text(content, encoding="utf-8")
        return path

    def test_summarizes_each_language_algorithm_and_metric(self) -> None:
        rows = read_results(self.write_csv())
        summary = summarize(rows)

        self.assertEqual(len(summary), 12)  # 3 grupos x 4 métricas
        self.assertEqual({row["language"] for row in summary}, {"en", "pt"})
        self.assertEqual({row["algorithm"] for row in summary}, {"gzip", "lzma2"})
        self.assertEqual(
            {row["metric"] for row in summary},
            {
                "original_size_bytes",
                "compressed_size_bytes",
                "size_reduction_percent",
                "compression_time_seconds",
            },
        )

    def test_means_are_unweighted(self) -> None:
        rows = read_results(self.write_csv())
        summary = {
            (row["language"], row["algorithm"], row["metric"]): row
            for row in summarize(rows)
        }

        english = summary[("en", "lzma2", "original_size_bytes")]
        self.assertEqual(english["files"], 2)
        self.assertEqual(english["mean"], 150.0)
        self.assertEqual(english["median"], 150.0)
        self.assertEqual(english["min"], 100.0)
        self.assertEqual(english["max"], 200.0)

        reduction = summary[("en", "lzma2", "size_reduction_percent")]
        self.assertEqual(reduction["mean"], 50.0)
        self.assertEqual(reduction["median"], 50.0)

    def test_totals_only_for_additive_metrics(self) -> None:
        rows = read_results(self.write_csv())
        summary = {
            (row["language"], row["algorithm"], row["metric"]): row
            for row in summarize(rows)
        }

        self.assertEqual(
            summary[("en", "lzma2", "original_size_bytes")]["total"], 300.0
        )
        self.assertEqual(
            summary[("en", "lzma2", "compressed_size_bytes")]["total"], 160.0
        )
        self.assertEqual(
            summary[("en", "lzma2", "compression_time_seconds")]["total"], 0.4
        )
        self.assertEqual(
            summary[("en", "lzma2", "size_reduction_percent")]["total"], ""
        )

    def test_language_names(self) -> None:
        rows = read_results(self.write_csv())
        summary = summarize(rows)

        self.assertEqual(
            {row["language"]: row["language_name"] for row in summary},
            {"en": "English", "pt": "Portuguese"},
        )

    def test_detects_language_from_original_filename(self) -> None:
        row = {"original_file": "Corpus/UD_Spanish-A/es_a-ud-dev.txt"}
        self.assertEqual(detect_language(row), "es")

    def test_detects_language_from_corpus_as_fallback(self) -> None:
        row = {"original_file": "sample.txt", "corpus": "UD_Portuguese-A"}
        self.assertEqual(detect_language(row), "pt")

    def test_unknown_language_raises(self) -> None:
        with self.assertRaises(ValueError):
            _ = detect_language({"original_file": "sample.txt", "corpus": "Sample"})

    def test_missing_column_raises(self) -> None:
        path = self.write_csv(
            "original_file,algorithm,original_size_bytes\nCorpus/UD_English-A/en_a-ud-dev.txt,gzip,100\n"
        )
        with self.assertRaises(ValueError):
            read_results(path)


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_csv(self, content: str = COMPRESSION_CSV) -> Path:
        path = self.tmp_path / "compression_results.csv"
        _ = path.write_text(content, encoding="utf-8")
        return path

    def test_writes_summary_csv(self) -> None:
        source = self.write_csv()
        output = self.tmp_path / "results" / "compression-language-statistics.csv"

        exit_code = main(["--input", str(source), "--output", str(output), "--quiet"])

        self.assertEqual(exit_code, 0)
        with output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]["language_name"], "English")
        self.assertEqual(rows[0]["algorithm"], "lzma2")
        self.assertEqual(rows[0]["metric"], "original_size_bytes")

    def test_split_filter(self) -> None:
        source = self.write_csv()
        output = self.tmp_path / "results" / "compression-language-statistics.csv"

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
        original_sizes = {
            (row["language"], row["algorithm"]): row
            for row in rows
            if row["metric"] == "original_size_bytes"
        }
        self.assertEqual(
            set(original_sizes), {("en", "gzip"), ("en", "lzma2"), ("pt", "lzma2")}
        )
        self.assertTrue(all(row["files"] == "1" for row in original_sizes.values()))

    def test_algorithm_filter(self) -> None:
        source = self.write_csv()
        output = self.tmp_path / "results" / "compression-language-statistics.csv"

        exit_code = main(
            [
                "--input",
                str(source),
                "--output",
                str(output),
                "--algorithm",
                "gzip",
                "--quiet",
            ]
        )

        self.assertEqual(exit_code, 0)
        with output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(len(rows), 4)
        self.assertEqual({row["language"] for row in rows}, {"en"})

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
