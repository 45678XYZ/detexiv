import json
import shutil

import numpy as np
import polars as pl
import pytest
from django.core.management import CommandError, call_command

from detexiv.evaluation import collection, litsearch, results
from detexiv.evaluation.management.commands import evaluate
from detexiv.search import meaning, query

# The search finds the first paper only by its meaning, and the second one only by the
# words of its abstract.
PAPERS = {
    1: {"title": "Query expansion", "abstract": "We add words."},
    2: {
        "title": "Speech recognition",
        "abstract": "We write down what people say on the radio, and answer one query.",
    },
    3: {"title": "Machine translation", "abstract": "From German to English."},
}
QUESTIONS = [
    {"question": "Who makes search terms longer?", "kind": "specific", "papers": [1]},
    {"question": "What are queries like?", "kind": "broad", "papers": [2, 3]},
]


@pytest.fixture
def benchmark(opensearch, monkeypatch, tmp_path):
    """Three papers, two questions, and no recorded results."""
    monkeypatch.setattr(litsearch, "load_papers", lambda folder: PAPERS)
    monkeypatch.setattr(litsearch, "load_questions", lambda folder: QUESTIONS)
    monkeypatch.setattr(results, "FOLDER", tmp_path)
    monkeypatch.setattr(collection, "FOLDER", tmp_path)
    results.save([], [], notice="")


def test_evaluation_records_scores_and_positions(
    benchmark, opensearch, settings, tmp_path
):
    call_command("evaluate", record="Only an example")

    assert results.load_rankings() == [
        {
            "name": query.RANKING,
            "description": "Only an example",
            "specific": 100.0,
            "broad": 50.0,
            "all": 75.0,
        }
    ]
    assert results.load_questions() == [
        {
            "question": "Who makes search terms longer?",
            "kind": "specific",
            "papers": [{"id": 1, "title": "Query expansion", "position": 1}],
        },
        {
            "question": "What are queries like?",
            "kind": "broad",
            "papers": [
                {"id": 2, "title": "Speech recognition", "position": 2},
                {"id": 3, "title": "Machine translation", "position": None},
            ],
        },
    ]
    assert "Attribution License" in (tmp_path / "questions.json").read_text("utf-8")
    assert not opensearch.indices.get(index=f"{settings.SEARCH_INDEX}*")


def test_evaluation_passes_with_the_recorded_results(benchmark, capsys):
    call_command("evaluate", record="Only an example")

    call_command("evaluate")

    assert "75.0% for all questions" in capsys.readouterr().out


@pytest.mark.parametrize("record", [None, "Another one"])
@pytest.mark.parametrize(
    ("name", "value"), [("FIELDS", ["title"]), ("MIN_SIMILARITY", 0.9)]
)
def test_changed_rankings_need_a_new_name(benchmark, monkeypatch, name, value, record):
    call_command("evaluate", record="Only an example")
    recorded = results.load_rankings()
    monkeypatch.setattr(query, name, value)

    with pytest.raises(CommandError, match="the ranking has changed"):
        call_command("evaluate", record=record)

    assert results.load_rankings() == recorded


def test_vectors_are_only_computed_once(benchmark, monkeypatch):
    read_paper = meaning.Model.read_paper
    titles = []

    def read(self, title, abstract):
        titles.append(title)
        return read_paper(self, title, abstract)

    monkeypatch.setattr(meaning.Model, "read_paper", read)

    call_command("evaluate", record="Only an example")
    assert len(titles) == 3
    call_command("evaluate")
    assert len(titles) == 4  # to see whether the model still gives the same vectors


def test_interrupted_computations_start_again(benchmark, monkeypatch, tmp_path):
    def stop(file, vectors):
        file.write(b"incomplete")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(np, "save", stop)
        with pytest.raises(KeyboardInterrupt):
            call_command("evaluate", record="Only an example")

    call_command("evaluate", record="Only an example")


def test_changed_vectors_need_a_new_name(benchmark, monkeypatch):
    call_command("evaluate", record="Only an example")
    monkeypatch.setattr(
        meaning.Model, "read_paper", lambda self, title, _: self.read(title)
    )

    with pytest.raises(CommandError, match="not the vectors of mdbr-leaf-ir-1"):
        call_command("evaluate")

    monkeypatch.setattr(meaning, "NAME", "another name")
    monkeypatch.setattr(evaluate, "RANKING", "another ranking")
    call_command("evaluate", record="Only titles")


def test_new_rankings_must_be_recorded(benchmark, monkeypatch):
    call_command("evaluate", record="Only an example")
    monkeypatch.setattr(evaluate, "RANKING", "new")

    with pytest.raises(CommandError, match="--record"):
        call_command("evaluate")
    call_command("evaluate", record="The same with another name")

    names = [ranking["name"] for ranking in results.load_rankings()]
    assert names == [query.RANKING, "new"]


@pytest.mark.parametrize("record", [None, "Only titles"])
def test_new_rankings_must_not_be_worse(benchmark, monkeypatch, record):
    call_command("evaluate", record="Only an example")
    recorded = results.load_rankings()
    monkeypatch.setattr(evaluate, "RANKING", "new")
    monkeypatch.setattr(query, "FIELDS", ["title"])

    with pytest.raises(CommandError, match="was better, with 75.0%"):
        call_command("evaluate", record=record)

    assert results.load_rankings() == recorded


@pytest.mark.parametrize(
    "kind, positions, score",
    [
        ("specific", [5], 100),
        ("specific", [6], 0),
        ("broad", [20], 100),
        ("broad", [21], 0),
        ("broad", [None], 0),
        ("broad", [1, 21, None], 33.3),
    ],
)
def test_score_is_the_share_of_right_papers_among_the_first_results(
    kind, positions, score
):
    papers = [{"position": position} for position in positions]

    assert results.calculate_score([{"kind": kind, "papers": papers}]) == score


def test_a_few_papers_can_have_another_position():
    def answer(*positions):
        papers = [{"id": n, "position": each} for n, each in enumerate(positions)]
        return [{"question": "Who?", "kind": "broad", "papers": papers}]

    recorded = answer(*[7] * 100)

    assert not results.have_changed(answer(*[7] * 98, 8, 5), recorded)
    assert results.have_changed(answer(*[7] * 97, 8, 7, 8, 6), recorded)
    assert results.have_changed(answer(*[7] * 97, 8, 8, 8), recorded)
    assert results.have_changed(answer(*[7] * 99, 4), recorded)
    assert results.have_changed(answer(*[7] * 99, None), recorded)
    assert results.have_changed(answer(*[7] * 99), recorded)


@pytest.fixture
def source(monkeypatch, tmp_path):
    """The files that LitSearch offers, but with one question and six papers."""
    folder = tmp_path / "source"
    folder.joinpath("query").mkdir(parents=True)
    folder.joinpath("corpus_clean").mkdir()
    questions = {"query": ["Who?"], "specificity": [1], "corpusids": [[7]], "more": [0]}
    pl.DataFrame(questions).write_parquet(folder / "query/full-00000-of-00001.parquet")
    for number in range(6):
        paper = {"corpusid": [number], "title": ["A"], "abstract": ["B"], "more": [0]}
        file = folder / f"corpus_clean/full-{number:05}-of-00006.parquet"
        pl.DataFrame(paper).write_parquet(file)
    monkeypatch.setattr(litsearch, "ADDRESS", folder)
    return folder


def test_benchmark_is_only_downloaded_once(source, tmp_path):
    folder = tmp_path / "new" / "folder"
    questions = litsearch.load_questions(folder)
    papers = litsearch.load_papers(folder)
    shutil.rmtree(source)

    assert questions == [{"question": "Who?", "kind": "specific", "papers": [7]}]
    assert papers == {number: {"title": "A", "abstract": "B"} for number in range(6)}
    assert litsearch.load_questions(folder) == questions
    assert litsearch.load_papers(folder) == papers


def test_interrupted_downloads_start_again(source, monkeypatch, tmp_path):
    def stop(table, file):
        file.write_bytes(b"incomplete")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(pl.DataFrame, "write_parquet", stop)
        with pytest.raises(KeyboardInterrupt):
            litsearch.load_questions(tmp_path)

    assert len(litsearch.load_questions(tmp_path)) == 1


def test_recorded_results_belong_to_the_ranking_of_the_site():
    ranking = results.load_rankings()[-1]
    questions = results.load_questions()

    assert ranking["name"] == query.RANKING
    assert ranking["all"] == results.calculate_score(questions)
    assert len(questions) == 597


def test_page_shows_scores_and_questions_with_missing_papers(
    client, monkeypatch, tmp_path
):
    monkeypatch.setattr(results, "FOLDER", tmp_path)
    scores = {"specific": 50.0, "broad": 100.0, "all": 66.7}
    results.save(
        [
            {"name": "old", "description": "First try", **scores},
            {"name": "new", "description": "Second try", **scores},
        ],
        [
            {
                "question": "Is this found?",
                "kind": "specific",
                "papers": [{"id": 1, "title": "Found", "position": 5}],
            },
            {
                "question": "Is <this> late & hidden?",
                "kind": "specific",
                "papers": [
                    {"id": 2, "title": "Late", "position": 6},
                    {"id": 3, "title": "", "position": None},
                ],
            },
            {
                "question": "Is this broad?",
                "kind": "broad",
                "papers": [{"id": 4, "title": "Also found", "position": 20}],
            },
        ],
        notice="",
    )
    title = {
        "chinese": "",
        "english": "",
        "source": "",
        "id": 5,
        "positions": {"lists": 1},
    }
    (tmp_path / "chinese_titles.json").write_text(json.dumps({"titles": [title]}))

    response = client.get("/evaluation")

    assert response.status_code == 200
    assert not response.cookies
    text = " ".join(response.text.split())
    assert "Second try" in text.partition("new, used now")[0]
    assert "First try" in text.partition("new, used now")[2]
    assert "1 of 2 specific questions" in text
    assert "0 of 1 broad questions" in text
    assert 'href="/search?q=Is%20%3Cthis%3E%20late%20%26%20hidden%3F"' in text
    assert "Is &lt;this&gt; late &amp; hidden?" in text
    assert 'CorpusID:2">Late</a>, in position 6 ' in text
    assert 'CorpusID:3">a paper without a title</a>, not in the first 200 ' in text
    assert "found?" not in text
