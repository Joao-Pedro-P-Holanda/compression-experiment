"""
Esse script é responsável por extrair estatísticas gerais de um corpus
usando o pacote conllu

As estatísticas extraídas são:
- Type-Token Ratio: razão entre a quantidade de FORMs únicas e a quantidade de
  palavras do texto
- Variação Morfológica média: para cada LEMA, a quantidade de variações na tupla
  de valores (Gender, Number, Mood, Person, Tense, VerbForm, Voice).
  Como um lema reúne todas as suas formas flexionadas, a tupla de features de
  cada forma entra no mesmo conjunto: a variação de um lema é a quantidade de
  tuplas distintas observadas em todas as suas formas. A métrica mede a
  riqueza morfológica da inflexão.
  Essa métrica só se aplica aos tokens com upos: ADJ, NOUN, VERB, AUX, DET,
  NUM, PART e PRON. Tokens NUM entram somente quando NumForm=Word. O restante
  deve ser excluído da contagem
- Tamanho médio das palavras: quantidade média de letras para as palavras no texto.
  Tokens NUM com NumForm diferente de Word não entram no tamanho das palavras
- Quantidade de palavras: número de palavras no texto

Tokens NUM excluídos do tamanho das palavras e da variação morfológica
continuam contando normalmente para a quantidade de palavras e o TTR.

A contagem de tokens vem do stats.xml oficial do corpus: o `<tokens>` do split
correspondente menos a quantidade de tokens de pontuação, que é contada a
partir do arquivo CoNLL-U.

Tokens multi-palavra (MWT) contam como uma única palavra, usando o próprio FORM.
Para a métrica morfológica, cada subtoken mantém a sua própria tupla de features,
ligada ao FORM da própria subtoken; as tuplas não são combinadas.
"""

import argparse
import csv
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import conllu
from conllu.models import Token

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS_DIR = PROJECT_ROOT / "Corpus"
DEFAULT_OUTPUT = PROJECT_ROOT / "results" / "text-statistics.csv"
DEFAULT_VARIATIONS_DIR = PROJECT_ROOT / "results" / "variations"

MORPHOLOGY_FEATURES = (
    "Gender",
    "Number",
    "Mood",
    "Person",
    "Tense",
    "VerbForm",
    "Voice",
)
MORPHOLOGY_UPOS = frozenset(
    {"ADJ", "NOUN", "VERB", "AUX", "DET", "NUM", "PART", "PRON"}
)

CSV_FIELDS = (
    "corpus",
    "language",
    "split",
    "word_count",
    "mean_word_length",
    "min_word_length",
    "max_word_length",
    "type_token_ratio",
    "mean_lemma_morphological_variation",
    "min_lemma_morphological_variation",
    "max_lemma_morphological_variation",
)

FeatureTuple = tuple[str | None, ...]


class CorpusStatsError(RuntimeError):
    """As estatísticas oficiais do corpus (stats.xml) não puderam ser lidas."""


def display_path(path: Path) -> str:
    """Mostra o caminho relativo à raiz do projeto quando possível."""
    try:
        return path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


@dataclass(frozen=True)
class MultiWordDisagreement:
    """As subtokens de um token multi-palavra discordam sobre uma feature."""

    source: Path
    sentence_id: str | None
    form: str
    feature: str
    values: tuple[str, ...]
    subtokens: tuple[Token, ...]

    @property
    def message(self) -> str:
        sentence = f" da sentenca '{self.sentence_id}'" if self.sentence_id else ""
        details = ", ".join(
            f"'{subtoken['form']}' ({self.feature}={((subtoken.get('feats') or {}).get(self.feature))})"
            for subtoken in self.subtokens
        )
        return f"""
            Valores conflitantes para a feature '{self.feature}' no token
            multi-palavra '{self.form}'{sentence} em
            {display_path(self.source)}: 
            {" != ".join(repr(value) for value in self.values)}
            (subtokens: {details})
            """

    def __str__(self) -> str:
        return self.message


class MultiWordFeatureConflict(ValueError):
    """As subtokens de um token multi-palavra discordam sobre uma feature."""

    def __init__(self, disagreement: MultiWordDisagreement) -> None:
        self.disagreement = disagreement
        self.source = disagreement.source
        self.sentence_id = disagreement.sentence_id
        self.form = disagreement.form
        self.feature = disagreement.feature
        self.values = disagreement.values
        self.subtokens = disagreement.subtokens
        super().__init__(disagreement.message)


@dataclass(frozen=True)
class CorpusStatistics:
    corpus: str
    language: str
    split: str
    word_count: int
    mean_word_length: float
    min_word_length: int
    max_word_length: int
    type_token_ratio: float
    mean_lemma_morphological_variation: float
    min_lemma_morphological_variation: int
    max_lemma_morphological_variation: int

    def as_row(self) -> dict[str, str | int | float]:
        return {
            "corpus": self.corpus,
            "language": self.language,
            "split": self.split,
            "word_count": self.word_count,
            "mean_word_length": round(self.mean_word_length, 6),
            "min_word_length": self.min_word_length,
            "max_word_length": self.max_word_length,
            "type_token_ratio": round(self.type_token_ratio, 6),
            "mean_lemma_morphological_variation": round(
                self.mean_lemma_morphological_variation, 6
            ),
            "min_lemma_morphological_variation": self.min_lemma_morphological_variation,
            "max_lemma_morphological_variation": self.max_lemma_morphological_variation,
        }


@dataclass(frozen=True)
class MorphologyHistograms:
    """
    Distribuição da variação morfológica dos LEMAs do corpus.

    Cada chave é a variação de um lema e o valor é a quantidade de lemas com
    essa variação. Serve para reconstruir a distribuição completa sem guardar
    os lemas.
    """

    by_lemma: Counter[int]

    def mean(self) -> float:
        """Média da variação dos lemas."""
        total = sum(self.by_lemma.values())
        if not total:
            return 0.0
        return sum(variation * count for variation, count in self.by_lemma.items()) / total

    def minimum(self) -> int:
        """Menor variação entre os lemas."""
        return min(self.by_lemma) if self.by_lemma else 0

    def maximum(self) -> int:
        """Maior variação entre os lemas."""
        return max(self.by_lemma) if self.by_lemma else 0


@dataclass(frozen=True)
class FileAnalysis:
    """Resultado da análise de um arquivo CoNLL-U."""

    statistics: CorpusStatistics
    disagreements: tuple[MultiWordDisagreement, ...]
    variations: dict[str, set[str]]
    morphology: MorphologyHistograms


def is_multiword(token: Token) -> bool:
    """Um token multi-palavra tem o id no formato ``(inicio, '-', fim)``."""
    token_id = token["id"]
    return isinstance(token_id, tuple) and token_id[1] == "-"


def multiword_subtokens(tokens: list[Token], token: Token) -> list[Token]:
    """Retorna as subtokens (ids inteiros) cobertas por um token multi-palavra."""
    start, _, end = token["id"]
    return [
        candidate
        for candidate in tokens
        if isinstance(candidate["id"], int) and start <= candidate["id"] <= end
    ]


def multiword_covered_ids(tokens: list[Token]) -> set[int]:
    """Ids das subtokens que pertencem a algum token multi-palavra da frase."""
    covered: set[int] = set()
    for token in tokens:
        if not is_multiword(token):
            continue
        start, _, end = token["id"]
        covered.update(range(start, end + 1))
    return covered


def feature_tuple(feats: dict[str, str | None] | None) -> FeatureTuple:
    """Converte FEATS em uma tupla fixa com as features consideradas."""
    feats = feats or {}
    return tuple(feats.get(feature) for feature in MORPHOLOGY_FEATURES)


def is_ignored_numeral(token: Token) -> bool:
    """Indica um NUM que não deve entrar no tamanho nem na morfologia."""
    if token.get("upos") != "NUM":
        return False
    feats = token.get("feats") or {}
    return feats.get("NumForm") != "Word"


def is_morphology_token(token: Token) -> bool:
    """Indica se o token entra na análise da variação morfológica."""
    return token.get("upos") in MORPHOLOGY_UPOS and not is_ignored_numeral(token)


def find_disagreements(
    token: Token,
    subtokens: list[Token],
    *,
    source: Path,
    sentence_id: str | None,
) -> list[MultiWordDisagreement]:
    """
    Procura features em que as subtokens de um token multi-palavra discordam.

    As tuplas de features não são combinadas, portanto a discordância não
    afeta as métricas; ela é apenas reportada como aviso.
    """
    values_by_feature: dict[str, list[str]] = defaultdict(list)
    for subtoken in subtokens:
        feats = subtoken.get("feats") or {}
        for feature in MORPHOLOGY_FEATURES:
            value = feats.get(feature)
            if value is None or value in values_by_feature[feature]:
                continue
            values_by_feature[feature].append(value)

    return [
        MultiWordDisagreement(
            source=source,
            sentence_id=sentence_id,
            form=token["form"],
            feature=feature,
            values=tuple(values),
            subtokens=tuple(subtokens),
        )
        for feature, values in values_by_feature.items()
        if len(values) > 1
    ]


def read_token_count(corpus_dir: Path, split: str) -> int:
    """
    Lê a contagem oficial de tokens do split no ``stats.xml`` do corpus.

    O ``<tokens>`` conta os tokens de superfície (um token multi-palavra conta
    como um) incluindo a pontuação.
    """
    stats_path = corpus_dir / "stats.xml"
    if not stats_path.is_file():
        raise CorpusStatsError(f"stats.xml não encontrado em {corpus_dir}")

    try:
        root = ET.parse(stats_path).getroot()
    except ET.ParseError as error:
        raise CorpusStatsError(
            f"stats.xml inválido em {corpus_dir}: {error}"
        ) from error

    size = root.find("size")
    entry = size.find(split) if size is not None else None
    if entry is None:
        raise CorpusStatsError(
            f"stats.xml de {corpus_dir} não tem entrada para o split '{split}'"
        )

    tokens = entry.findtext("tokens")
    if tokens is None:
        raise CorpusStatsError(
            f"stats.xml de {corpus_dir} não tem '<tokens>' para o split '{split}'"
        )
    return int(tokens)


def compute_statistics(path: Path) -> FileAnalysis:
    """Calcula as estatísticas de um arquivo CoNLL-U."""
    split = path.stem.rsplit("-", 1)[-1]
    official_tokens = read_token_count(path.parent, split)

    forms: list[str] = []
    word_lengths: list[int] = []
    punctuation_count = 0
    morphology: dict[str, set[FeatureTuple]] = defaultdict(set)
    variations: dict[str, set[str]] = defaultdict(set)
    disagreements: list[MultiWordDisagreement] = []

    with path.open(encoding="utf-8") as corpus_file:
        for sentence in conllu.parse_incr(corpus_file):
            sentence_id = sentence.metadata.get("sent_id")
            tokens = list(sentence)
            covered_ids = multiword_covered_ids(tokens)

            for token in tokens:
                if is_multiword(token):
                    subtokens = multiword_subtokens(tokens, token)
                    disagreements.extend(
                        find_disagreements(
                            token,
                            subtokens,
                            source=path,
                            sentence_id=sentence_id,
                        )
                    )
                    if not subtokens or all(
                        subtoken["upos"] == "PUNCT" for subtoken in subtokens
                    ):
                        if subtokens:
                            # Um multi-palavra só de pontuação é um token de
                            # superfície de pontuação.
                            punctuation_count += 1
                        continue

                    # O token multi-palavra conta como uma única palavra.
                    forms.append(token["form"])
                    word_lengths.append(len(token["form"]))
                    # Cada subtoken mantém a sua própria tupla, ligada ao seu
                    # próprio FORM.
                    for subtoken in subtokens:
                        if is_morphology_token(subtoken):
                            morphology[subtoken["lemma"]].add(
                                feature_tuple(subtoken.get("feats"))
                            )
                            variations[subtoken["lemma"]].add(subtoken["form"])
                    continue

                token_id = token["id"]
                if not isinstance(token_id, int):
                    # Nós vazios (``15.1``) não são palavras.
                    continue
                if token_id in covered_ids:
                    # Subtokens de tokens multi-palavra não contam como palavras.
                    continue
                if token["upos"] == "PUNCT":
                    punctuation_count += 1
                    continue

                # Os numerais ignorados continuam nas FORMs para a contagem de
                # palavras e o TTR, mas não entram no tamanho das palavras.
                forms.append(token["form"])
                if not is_ignored_numeral(token):
                    word_lengths.append(len(token["form"]))
                if is_morphology_token(token):
                    morphology[token["lemma"]].add(feature_tuple(token.get("feats")))
                    variations[token["lemma"]].add(token["form"])

    # A contagem oficial de tokens do stats.xml inclui a pontuação, que é
    # removida para obter a quantidade de palavras.
    word_count = official_tokens - punctuation_count
    unique_forms = len(set(forms))
    type_token_ratio = unique_forms / word_count if word_count else 0.0
    mean_word_length = sum(word_lengths) / len(word_lengths) if word_lengths else 0.0
    min_word_length = min(word_lengths) if word_lengths else 0
    max_word_length = max(word_lengths) if word_lengths else 0

    variation_counts = [len(tuples) for tuples in morphology.values()]
    mean_lemma_morphological_variation = (
        sum(variation_counts) / len(variation_counts) if variation_counts else 0.0
    )
    min_lemma_morphological_variation = min(variation_counts) if variation_counts else 0
    max_lemma_morphological_variation = max(variation_counts) if variation_counts else 0

    statistics = CorpusStatistics(
        corpus=path.stem,
        language=path.name.split("_", 1)[0],
        split=path.stem.rsplit("-", 1)[-1],
        word_count=word_count,
        mean_word_length=mean_word_length,
        min_word_length=min_word_length,
        max_word_length=max_word_length,
        type_token_ratio=type_token_ratio,
        mean_lemma_morphological_variation=mean_lemma_morphological_variation,
        min_lemma_morphological_variation=min_lemma_morphological_variation,
        max_lemma_morphological_variation=max_lemma_morphological_variation,
    )
    return FileAnalysis(
        statistics=statistics,
        disagreements=tuple(disagreements),
        variations={lemma: set(forms) for lemma, forms in variations.items()},
        morphology=MorphologyHistograms(
            by_lemma=Counter(len(tuples) for tuples in morphology.values()),
        ),
    )


def find_corpus_files(corpus_dir: Path, split: str | None) -> list[Path]:
    """Localiza os arquivos CoNLL-U do corpus, opcionalmente filtrando o split."""
    files = []
    for path in sorted(corpus_dir.rglob("*.conllu")):
        if split and not path.name.endswith(f"-{split}.conllu"):
            continue
        files.append(path)
    return files


def write_variations(variations: dict[str, set[str]], output: Path) -> None:
    """
    Grava as variações morfológicas de um corpus em JSON.

    Cada linha do objeto JSON associa um lema às formas observadas para ele::

        {"ser": ["é", "são", "serão"]}
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    data = {lemma: sorted(forms) for lemma, forms in sorted(variations.items())}
    output.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def write_csv(rows: list[CorpusStatistics], output: Path) -> None:
    """Grava os resultados em CSV, sobrescrevendo o arquivo anterior."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.as_row())


DISAGREEMENT_CSV_FIELDS = (
    "file",
    "sentence_id",
    "form",
    "feature",
    "values",
    "subtokens",
)


def write_disagreements_csv(rows: list[MultiWordDisagreement], output: Path) -> None:
    """Grava as discrepâncias entre subtokens em CSV."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=DISAGREEMENT_CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "file": display_path(row.source),
                    "sentence_id": row.sentence_id or "",
                    "form": row.form,
                    "feature": row.feature,
                    "values": json.dumps(list(row.values)),
                    "subtokens": json.dumps(
                        [
                            {
                                "form": subtoken["form"],
                                "upos": subtoken["upos"],
                                "feats": dict(subtoken.get("feats") or {}),
                            }
                            for subtoken in row.subtokens
                        ]
                    ),
                }
            )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Extrai estatísticas (TTR, variação morfológica, tamanho médio de "
            "palavra e quantidade de palavras) dos arquivos CoNLL-U do corpus."
        )
    )

    _ = parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=DEFAULT_CORPUS_DIR,
        help="diretório do corpus (padrão: %(default)s)",
    )

    _ = parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="arquivo CSV de saída (padrão: %(default)s)",
    )

    _ = parser.add_argument(
        "--split",
        choices=("dev", "test", "train"),
        help="processa apenas um split do corpus",
    )

    _ = parser.add_argument(
        "--strict",
        action="store_true",
        help="interrompe a execução no primeiro conflito de features",
    )

    _ = parser.add_argument(
        "--disagreements-csv",
        type=Path,
        help="CSV opcional com todas as discrepâncias entre subtokens",
    )

    _ = parser.add_argument(
        "--variations-dir",
        type=Path,
        default=DEFAULT_VARIATIONS_DIR,
        help="diretório dos arquivos de variações morfológicas (padrão: %(default)s)",
    )

    _ = parser.add_argument(
        "--no-variations",
        action="store_true",
        help="não grava os arquivos de variações morfológicas",
    )

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    corpus_dir = args.corpus_dir.resolve()
    output = args.output.resolve()

    if not corpus_dir.is_dir():
        print(f"Diretório do corpus não encontrado: {corpus_dir}", file=sys.stderr)
        return 2

    corpus_files = find_corpus_files(corpus_dir, args.split)
    if not corpus_files:
        print(f"Nenhum arquivo .conllu encontrado em {corpus_dir}", file=sys.stderr)
        return 2

    statistics: list[CorpusStatistics] = []
    disagreements: list[MultiWordDisagreement] = []
    files_with_disagreements = 0
    variations_dir = args.variations_dir.resolve()

    for path in corpus_files:
        try:
            analysis = compute_statistics(path)
        except CorpusStatsError as error:
            print(f"ERRO: {error}", file=sys.stderr)
            return 2
        statistics.append(analysis.statistics)

        if not args.no_variations:
            write_variations(analysis.variations, variations_dir / f"{path.stem}.json")

        if not analysis.disagreements:
            continue

        files_with_disagreements += 1
        disagreements.extend(analysis.disagreements)
        print(
            f"AVISO: {display_path(path)}: {len(analysis.disagreements)} "
            f"discrepância(s) entre subtokens de tokens multi-palavra "
            f"(ex.: {analysis.disagreements[0]})",
            file=sys.stderr,
        )

        if args.strict:
            raise MultiWordFeatureConflict(analysis.disagreements[0])

    write_csv(statistics, output)
    print(f"{len(statistics)} arquivos processados; resultados em {output}")

    if not args.no_variations:
        print(f"Variações morfológicas gravadas em {variations_dir}")

    if disagreements:
        print(
            f"Aviso: {len(disagreements)} discrepância(s) entre subtokens de "
            f"tokens multi-palavra em {files_with_disagreements} arquivo(s). "
            "As tuplas de features não são combinadas, então as métricas não "
            "são afetadas.",
            file=sys.stderr,
        )

    if args.disagreements_csv:
        write_disagreements_csv(disagreements, args.disagreements_csv.resolve())
        print(
            f"{len(disagreements)} discrepância(s) gravadas em "
            f"{args.disagreements_csv.resolve()}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
