import polars as pl
import pytest
from django.core.management import CommandError, call_command

from detexiv.evaluation import litsearch, results
from detexiv.evaluation.management.commands import evaluate
from detexiv.search import query

PAPERS = {
    1: {"title": "Query expansion", "abstract": "We add words."},
    2: {"title": "Search logs", "abstract": "How people change a query."},
    3: {"title": "Machine translation", "abstract": "From German to English."},
}
QUESTIONS = [
    {"question": "Who expands a query?", "kind": "specific", "papers": [1]},
    {"question": "What are queries like?", "kind": "broad", "papers": [2, 3]},
]


@pytest.fixture
def benchmark(opensearch, monkeypatch, tmp_path):
    """Three papers, two questions, and no recorded results."""
    monkeypatch.setattr(litsearch, "load_papers", lambda folder: PAPERS)
    monkeypatch.setattr(litsearch, "load_questions", lambda folder: QUESTIONS)
    monkeypatch.setattr(results, "FOLDER", tmp_path)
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
            "question": "Who expands a query?",
            "kind": "specific",
            "papers": [{"id": 1, "title": "Query expansion", "position": 1}],
        },
        {
            "question": "What are queries like?",
            "kind": "broad",
            "papers": [
                {"id": 2, "title": "Search logs", "position": 2},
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


@pytest.mark.parametrize("record", [None, "Only titles"])
def test_changed_rankings_need_a_new_name(benchmark, monkeypatch, record):
    call_command("evaluate", record="Only an example")
    recorded = results.load_rankings()
    monkeypatch.setattr(query, "FIELDS", ["title"])

    with pytest.raises(CommandError, match="a new name"):
        call_command("evaluate", record=record)

    assert results.load_rankings() == recorded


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


def test_benchmark_is_only_downloaded_once(monkeypatch, tmp_path):
    source = tmp_path / "source"
    questions = {"query": ["Who?"], "specificity": [1], "corpusids": [[7]], "more": [0]}
    source.joinpath("query").mkdir(parents=True)
    source.joinpath("corpus_clean").mkdir()
    pl.DataFrame(questions).write_parquet(source / "query/full-00000-of-00001.parquet")
    for number in range(6):
        paper = {"corpusid": [number], "title": ["A"], "abstract": ["B"], "more": [0]}
        file = source / f"corpus_clean/full-{number:05}-of-00006.parquet"
        pl.DataFrame(paper).write_parquet(file)
    monkeypatch.setattr(litsearch, "ADDRESS", source)

    for address in [source, "missing"]:
        monkeypatch.setattr(litsearch, "ADDRESS", address)
        folder = tmp_path / "new" / "folder"

        assert litsearch.load_questions(folder) == [
            {"question": "Who?", "kind": "specific", "papers": [7]}
        ]
        assert litsearch.load_papers(folder) == {
            number: {"title": "A", "abstract": "B"} for number in range(6)
        }


def test_recorded_results_belong_to_the_ranking_of_the_site():
    ranking = results.load_rankings()[-1]
    questions = results.load_questions()

    assert ranking["name"] == query.RANKING
    assert ranking["all"] == results.calculate_score(questions)
    assert len(questions) == 597
