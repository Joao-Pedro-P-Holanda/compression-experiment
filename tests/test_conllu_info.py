"""Testes para a extração de estatísticas CoNLL-U."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from compression_experiment.conllu_info import (
    CorpusStatsError,
    MultiWordFeatureConflict,
    compute_statistics,
    main,
)

SIMPLE_CORPUS = """\
# sent_id = 1
# text = Word Words Multi .
1\tWord\tword\tNOUN\t_\tNumber=Sing\t0\troot\t_\t_
2\tWords\tword\tNOUN\t_\tNumber=Plur\t1\tobj\t_\t_
3\t.\t.\tPUNCT\t_\t_\t1\tpunct\t_\t_
4-5\tMulti\tmulti\t_\t_\t_\t_\t_\t_\t_
4\tMulti\tmulti\tADJ\t_\tGender=Masc|Number=Sing\t_\t_\t_\t_
5\tword\tword\tNOUN\t_\tGender=Masc|Number=Sing\t_\t_\t_\t_
6.1\tempty\t_\t_\t_\t_\t_\t_\t_\t_
"""

VARIATION_CORPUS = """\
# sent_id = 1
1\tWord\tword\tNOUN\t_\tNumber=Sing\t0\troot\t_\t_
2\tWord\tword\tNOUN\t_\tNumber=Plur\t1\tobj\t_\t_
"""

NUMERAL_CORPUS = """\
# sent_id = 1
1\tWord\tword\tNOUN\t_\tNumber=Sing\t0\troot\t_\t_
2\t123456789\t123456789\tNUM\t_\tNumForm=Digit|NumType=Card\t1\tobj\t_\t_
3\ttwenty\ttwenty\tNUM\t_\tNumType=Card\t2\tobj\t_\t_
4\tthree\tthree\tNUM\t_\tNumForm=Word|NumType=Card\t3\tobj\t_\t_
5\tWord\tword\tNOUN\t_\tNumber=Sing\t1\tobj\t_\t_
6\t.\t.\tPUNCT\t_\t_\t5\tpunct\t_\t_
"""

NUMERAL_MWT_CORPUS = """\
# sent_id = 1
1-2\t123abc\t123abc\t_\t_\t_\t_\t_\t_\t_\t_
1\t123\t123\tNUM\t_\tNumForm=Digit|NumType=Card\t_\t_\t_\t_
2\tabc\tabc\tNOUN\t_\tNumber=Sing\t_\t_\t_\t_
"""

CONFLICTING_CORPUS = """\
# sent_id = 1
4-5\tMulti\tmulti\t_\t_\t_\t_\t_\t_\t_
4\tMulti\tmulti\tADJ\t_\tGender=Masc\t_\t_\t_\t_
5\tword\tword\tNOUN\t_\tGender=Fem\t_\t_\t_\t_
"""

# O corpus tem 4 tokens de superfície no split "dev" ("Word", "Words", "."
# e o multi-palavra "Multi"), conforme a contagem oficial do UD.
STATS_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<treebank>
  <size>
    <total><sentences>1</sentences><tokens>4</tokens><words>5</words><fused>1</fused></total>
    <dev><sentences>1</sentences><tokens>4</tokens><words>5</words><fused>1</fused></dev>
    <test><sentences>1</sentences><tokens>4</tokens><words>5</words><fused>1</fused></test>
    <train><sentences>1</sentences><tokens>4</tokens><words>5</words><fused>1</fused></train>
  </size>
</treebank>
"""

NUMERAL_STATS_XML = STATS_XML.replace("<tokens>4</tokens>", "<tokens>6</tokens>")


class ComputeStatisticsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write_corpus(
        self, name: str, content: str, stats: str | None = STATS_XML
    ) -> Path:
        corpus = self.tmp_path / "UD_English-Sample"
        corpus.mkdir(parents=True, exist_ok=True)
        path = corpus / name
        path.write_text(content, encoding="utf-8")
        if stats is not None:
            (corpus / "stats.xml").write_text(stats, encoding="utf-8")
        return path

    def test_counts_words_ignoring_punctuation_and_empty_nodes(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        # Tokens 1 e 2 + o token multi-palavra 4-5 (contado uma vez).
        self.assertEqual(stats.word_count, 3)
        self.assertEqual(stats.corpus, "en_sample-ud-dev")
        self.assertEqual(stats.language, "en")
        self.assertEqual(stats.split, "dev")

    def test_word_count_comes_from_stats_xml_minus_punctuation(self) -> None:
        # O stats.xml declara 4 tokens de superfície; 1 deles é pontuação.
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        self.assertEqual(stats.word_count, 4 - 1)

    def test_missing_stats_xml_raises(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS, stats=None)
        with self.assertRaises(CorpusStatsError):
            _ = compute_statistics(path)

    def test_missing_split_in_stats_xml_raises(self) -> None:
        stats_xml = STATS_XML.replace(
            "<dev><sentences>1</sentences><tokens>4</tokens><words>5</words><fused>1</fused></dev>",
            "",
        )
        path = self.write_corpus(
            "en_sample-ud-dev.conllu", SIMPLE_CORPUS, stats=stats_xml
        )
        with self.assertRaises(CorpusStatsError):
            _ = compute_statistics(path)

    def test_mean_word_length_uses_multiword_form(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        # Formas: "Word" (4), "Words" (5) e "Multi" (5).
        self.assertAlmostEqual(stats.mean_word_length, 14 / 3, places=6)

    def test_min_and_max_word_length(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        self.assertEqual(stats.min_word_length, 4)
        self.assertEqual(stats.max_word_length, 5)

    def test_type_token_ratio_uses_unique_forms(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        self.assertAlmostEqual(stats.type_token_ratio, 1.0, places=6)

    def test_non_word_numerals_are_excluded_from_word_length(self) -> None:
        path = self.write_corpus(
            "en_sample-ud-dev.conllu", NUMERAL_CORPUS, stats=NUMERAL_STATS_XML
        )
        stats = compute_statistics(path).statistics

        # "123456789" e "twenty" são NUM sem NumForm=Word. Apenas "Word" e
        # "three" entram no tamanho das palavras.
        self.assertAlmostEqual(stats.mean_word_length, 13 / 3, places=6)
        self.assertEqual(stats.min_word_length, 4)
        self.assertEqual(stats.max_word_length, 5)

    def test_non_word_numerals_are_excluded_from_morphology(self) -> None:
        path = self.write_corpus(
            "en_sample-ud-dev.conllu", NUMERAL_CORPUS, stats=NUMERAL_STATS_XML
        )
        analysis = compute_statistics(path)

        self.assertAlmostEqual(
            analysis.statistics.mean_lemma_morphological_variation, 1.0, places=6
        )
        self.assertEqual(analysis.statistics.min_lemma_morphological_variation, 1)
        self.assertEqual(analysis.statistics.max_lemma_morphological_variation, 1)
        self.assertEqual(
            analysis.variations,
            {"three": {"three"}, "word": {"Word"}},
        )

    def test_non_word_numeral_subtokens_are_excluded_from_morphology(self) -> None:
        path = self.write_corpus(
            "en_sample-ud-dev.conllu",
            NUMERAL_MWT_CORPUS,
            stats=STATS_XML.replace("<tokens>4</tokens>", "<tokens>1</tokens>"),
        )
        analysis = compute_statistics(path)

        # O subtoken NUM não entra na morfologia, mas o subtoken NOUN entra.
        self.assertEqual(analysis.variations, {"abc": {"abc"}})
        self.assertAlmostEqual(
            analysis.statistics.mean_lemma_morphological_variation, 1.0, places=6
        )

    def test_non_word_numerals_remain_in_word_count_and_ttr(self) -> None:
        path = self.write_corpus(
            "en_sample-ud-dev.conllu", NUMERAL_CORPUS, stats=NUMERAL_STATS_XML
        )
        stats = compute_statistics(path).statistics

        # Os seis tokens de superfície menos a pontuação dão cinco palavras.
        # As quatro FORMs únicas incluem os dois numerais.
        self.assertEqual(stats.word_count, 5)
        self.assertAlmostEqual(stats.type_token_ratio, 0.8, places=6)

    def test_morphological_variation_counts_distinct_tuples(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        # Cada LEMA tem a sua própria variação: "word" reúne três tuplas
        # distintas e "multi" uma, logo a média do corpus é 2.
        self.assertAlmostEqual(stats.mean_lemma_morphological_variation, 2.0, places=6)

    def test_min_and_max_lemma_morphological_variation(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        stats = compute_statistics(path).statistics

        self.assertEqual(stats.min_lemma_morphological_variation, 1)
        self.assertEqual(stats.max_lemma_morphological_variation, 3)

    def test_morphological_variation_detects_multiple_tuples(self) -> None:
        path = self.write_corpus("en_sample-ud-test.conllu", VARIATION_CORPUS)
        stats = compute_statistics(path).statistics

        # O lema "word" tem duas tuplas distintas (Number=Sing e Number=Plur)
        # e é o único lema analisado.
        self.assertAlmostEqual(stats.mean_lemma_morphological_variation, 2.0, places=6)
        self.assertEqual(stats.min_lemma_morphological_variation, 2)
        self.assertEqual(stats.max_lemma_morphological_variation, 2)

    def test_morphology_histograms_match_the_corpus_statistics(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        analysis = compute_statistics(path)

        # Dois lemas: um com variação 1 e outro com variação 3.
        self.assertEqual(analysis.morphology.by_lemma, {1: 1, 3: 1})
        self.assertAlmostEqual(analysis.morphology.mean(), 2.0, places=6)
        self.assertEqual(analysis.morphology.minimum(), 1)
        self.assertEqual(analysis.morphology.maximum(), 3)

    def test_subtokens_keep_their_own_forms_in_morphology(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        analysis = compute_statistics(path)

        # "word" só aparece como subtoken do multi-palavra: entra na análise
        # morfológica, mas não conta como palavra.
        self.assertEqual(analysis.statistics.word_count, 3)
        self.assertAlmostEqual(
            analysis.statistics.mean_lemma_morphological_variation, 2.0, places=6
        )

    def test_variations_group_forms_by_lemma(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        analysis = compute_statistics(path)

        # O lema "word" reúne as formas "Word", "Words" e a subtoken "word";
        # o lema "multi" reúne a subtoken "Multi". A pontuação fica de fora.
        self.assertEqual(
            analysis.variations,
            {
                "multi": {"Multi"},
                "word": {"Word", "Words", "word"},
            },
        )

    def test_variations_skip_tokens_outside_the_morphology_upos(self) -> None:
        path = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        analysis = compute_statistics(path)

        self.assertNotIn(".", analysis.variations)
        self.assertNotIn("_", analysis.variations)

    def test_conflicting_subtoken_features_are_reported(self) -> None:
        path = self.write_corpus("en_sample-ud-train.conllu", CONFLICTING_CORPUS)
        analysis = compute_statistics(path)

        self.assertEqual(len(analysis.disagreements), 1)
        disagreement = analysis.disagreements[0]
        self.assertEqual(disagreement.feature, "Gender")
        self.assertEqual(disagreement.form, "Multi")
        self.assertEqual(disagreement.values, ("Masc", "Fem"))

    def test_conflicting_subtoken_features_do_not_change_metrics(self) -> None:
        # O corpus tem um único token de superfície ("Multi").
        path = self.write_corpus(
            "en_sample-ud-train.conllu",
            CONFLICTING_CORPUS,
            stats=STATS_XML.replace("<tokens>4</tokens>", "<tokens>1</tokens>"),
        )
        analysis = compute_statistics(path)

        # O multi-palavra conta como uma palavra e cada subtoken entra na
        # análise morfológica com a sua própria tupla.
        self.assertEqual(analysis.statistics.word_count, 1)
        self.assertAlmostEqual(
            analysis.statistics.mean_lemma_morphological_variation, 1.0, places=6
        )


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.output = self.tmp_path / "results" / "text-statistics.csv"
        self.variations_dir = self.tmp_path / "results" / "variations"

    def write_corpus(
        self, name: str, content: str, stats: str | None = STATS_XML
    ) -> Path:
        corpus = self.tmp_path / "Corpus" / "UD_English-Sample"
        corpus.mkdir(parents=True, exist_ok=True)
        path = corpus / name
        path.write_text(content, encoding="utf-8")
        if stats is not None:
            (corpus / "stats.xml").write_text(stats, encoding="utf-8")
        return path

    def run_main(self, *extra: str) -> int:
        """Roda o script isolado do diretório de resultados do projeto."""
        return main(
            [
                "--corpus-dir",
                str(self.tmp_path / "Corpus"),
                "--output",
                str(self.output),
                "--variations-dir",
                str(self.variations_dir),
                *extra,
            ]
        )

    def test_writes_csv_with_header_and_rows(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)

        exit_code = self.run_main()

        self.assertEqual(exit_code, 0)
        with self.output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["corpus"], "en_sample-ud-dev")
        self.assertEqual(rows[0]["word_count"], "3")
        self.assertEqual(rows[0]["min_word_length"], "4")
        self.assertEqual(rows[0]["max_word_length"], "5")
        self.assertEqual(rows[0]["min_lemma_morphological_variation"], "1")
        self.assertEqual(rows[0]["max_lemma_morphological_variation"], "3")

    def test_writes_variations_file_per_corpus(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)

        exit_code = self.run_main()

        self.assertEqual(exit_code, 0)
        variations_file = self.variations_dir / "en_sample-ud-dev.json"
        self.assertTrue(variations_file.is_file())
        data = json.loads(variations_file.read_text(encoding="utf-8"))
        self.assertEqual(data, {"multi": ["Multi"], "word": ["Word", "Words", "word"]})

    def test_no_variations_option_skips_the_files(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)

        exit_code = self.run_main("--no-variations")

        self.assertEqual(exit_code, 0)
        self.assertFalse(self.variations_dir.exists())

    def test_missing_stats_xml_returns_error(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS, stats=None)

        exit_code = self.run_main()

        self.assertEqual(exit_code, 2)

    def test_conflicting_file_is_included_and_reported(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)
        _ = self.write_corpus("en_sample-ud-train.conllu", CONFLICTING_CORPUS)

        exit_code = self.run_main()

        # O conflito é apenas um aviso: o arquivo entra no CSV.
        self.assertEqual(exit_code, 0)
        with self.output.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        self.assertEqual(
            sorted(row["corpus"] for row in rows),
            ["en_sample-ud-dev", "en_sample-ud-train"],
        )

    def test_strict_mode_aborts_on_conflict(self) -> None:
        _ = self.write_corpus("en_sample-ud-dev.conllu", SIMPLE_CORPUS)

        _ = self.write_corpus("en_sample-ud-train.conllu", CONFLICTING_CORPUS)

        with self.assertRaises(MultiWordFeatureConflict):
            self.run_main("--strict")


if __name__ == "__main__":
    unittest.main()
