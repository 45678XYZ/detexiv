import json
import re

import pytest
import requests
from django.core.management import CommandError, call_command

from detexiv.evaluation import collection, litsearch, results
from detexiv.evaluation.management.commands import evaluate_chinese
from detexiv.search.translation import Translation

SERVER = "http://127.0.0.1:8080"
PAPERS = {
    1: {"title": "Query expansion", "abstract": "We add words."},
    2: {
        "title": "寫下大家說的話",
        "abstract": "摘要 We write down what people say. 說話",
    },
    3: {"title": "Machine translation", "abstract": "From German to English."},
}
# The lists of words only know the first one. The other one needs the model.
TITLES = [
    {"chinese": "查詢擴展", "english": "Query expansion", "source": "a.org", "id": 1},
    {
        "chinese": "寫下大家說的話",
        "english": "Writing down",
        "source": "b.org",
        "id": 2,
    },
]


def write_titles(folder, titles):
    content = {"notice": "Written by the authors", "titles": titles}
    (folder / "chinese_titles.json").write_text(json.dumps(content), "utf-8")


@pytest.fixture
def titles(opensearch, monkeypatch, tmp_path):
    """Three papers, and two titles in Chinese without recorded results."""
    monkeypatch.setattr(litsearch, "load_papers", lambda folder: dict(PAPERS))
    monkeypatch.setattr(collection, "FOLDER", tmp_path)
    monkeypatch.setattr(results, "FOLDER", tmp_path)
    write_titles(tmp_path, [{**title, "positions": {}} for title in TITLES])


@pytest.fixture
def translator(monkeypatch):
    """A translation model that always gives the same answer."""

    def send(session, request, **kwargs):
        answer = {"choices": [{"message": {"content": "Writing what people say"}}]}
        response = requests.Response()
        response.status_code, response._content = 200, json.dumps(answer).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", send)


def test_papers_without_chinese_text_have_new_vectors(titles):
    papers = collection.Collection(print)

    papers.remove_chinese()

    assert papers.papers[2]["title"] == " "
    assert papers.papers[2]["abstract"] == "  We write down what people say.  "
    for paper, vector in zip(papers.papers.values(), papers.vectors, strict=True):
        assert vector @ papers.model.read_paper(**paper) > 0.9999


def get_positions():
    return [title["positions"] for title in results.load_chinese_titles()]


def test_command_records_positions(titles, translator, opensearch, settings, tmp_path):
    call_command("evaluate_chinese", translator=SERVER, record=True)

    assert get_positions() == [
        {"untranslated": None, "lists": 1, "english": 1, "model": 1},
        {"untranslated": None, "lists": None, "english": 1, "model": 1},
    ]
    content = json.loads((tmp_path / "chinese_titles.json").read_text("utf-8"))
    assert content["notice"] == "Written by the authors"
    assert not opensearch.indices.get(index=f"{settings.SEARCH_INDEX}*")


def test_command_passes_with_the_recorded_results(titles, translator, capsys):
    call_command("evaluate_chinese", translator=SERVER, record=True)
    recorded = results.load_chinese_titles()
    capsys.readouterr()

    call_command("evaluate_chinese")
    without_model = capsys.readouterr().out
    call_command("evaluate_chinese", translator=SERVER)
    with_model = capsys.readouterr().out

    assert "0.0% (untranslated)" in without_model
    assert "50.0% (lists)" in without_model
    assert "100.0% (english)" in without_model
    assert "(model)" not in without_model
    assert "100.0% (model)" in with_model
    assert results.load_chinese_titles() == recorded


def test_new_results_must_be_recorded(titles, translator, monkeypatch):
    call_command("evaluate_chinese", translator=SERVER, record=True)
    recorded = results.load_chinese_titles()
    translate = evaluate_chinese.translate
    monkeypatch.setattr(
        evaluate_chinese,
        "translate",
        lambda *args: translate(*args) or Translation("what people say"),
    )

    with pytest.raises(CommandError, match="Record them with --record"):
        call_command("evaluate_chinese")
    assert results.load_chinese_titles() == recorded

    call_command("evaluate_chinese", translator=SERVER, record=True)
    assert [positions["lists"] for positions in get_positions()] == [1, 1]


@pytest.mark.parametrize("options", [{}, {"translator": SERVER, "record": True}])
def test_results_must_not_get_worse(titles, translator, monkeypatch, options):
    call_command("evaluate_chinese", translator=SERVER, record=True)
    recorded = results.load_chinese_titles()
    monkeypatch.setattr(evaluate_chinese, "translate", lambda *args: None)

    with pytest.raises(CommandError, match="were better, with 50.0%"):
        call_command("evaluate_chinese", **options)

    assert results.load_chinese_titles() == recorded


def test_recording_needs_the_translation_model(titles):
    with pytest.raises(CommandError, match="--translator"):
        call_command("evaluate_chinese", record=True)

    assert get_positions() == [{}, {}]


@pytest.mark.parametrize(
    ("statuses", "error"),
    [
        ({"GET": 503}, requests.HTTPError),  # while it loads the model
        ({"GET": 200, "POST": 500}, AssertionError),
    ],
)
def test_translation_model_must_work(titles, monkeypatch, statuses, error):
    def send(session, request, **kwargs):
        response = requests.Response()
        response.status_code = statuses[request.method]
        return response

    monkeypatch.setattr(requests.Session, "send", send)

    with pytest.raises(error):
        call_command("evaluate_chinese", translator=SERVER, record=True)

    assert get_positions() == [{}, {}]


def test_recorded_titles_are_complete():
    titles = results.load_chinese_titles()
    content = (results.FOLDER / "chinese_titles.json").read_text("utf-8")

    assert f'"description": "{len(titles)} papers' in content
    assert "Attribution 4.0" in content
    for key in ["chinese", "english", "source", "id"]:
        assert len({title[key] for title in titles}) == len(titles)
    for title in titles:
        assert re.search("[一-鿿]", title["chinese"])
        assert not re.search("[一-鿿]", title["english"])
        # Older papers have a license that does not allow every use.
        assert re.fullmatch(
            r"https://aclanthology\.org/(O1[6-8]-|20(19|2\d)\.(ccl|ijclclp|rocling)-).+",
            title["source"],
        )
        assert title["positions"].keys() == {
            "untranslated",
            "lists",
            "model",
            "english",
        }


@pytest.mark.parametrize(
    ("server", "used", "missing"),
    [
        (
            "",
            "In every installation, used now",
            {"乙": 'b.org">Second</a>, in position 6 ', "丁": "not in the first 200 "},
        ),
        (SERVER, "Optional, used now", {"丙": "not in the first 200 "}),
    ],
)
def test_page_shows_the_results(
    client, monkeypatch, settings, tmp_path, server, used, missing
):
    settings.TRANSLATOR_URL = server
    monkeypatch.setattr(results, "FOLDER", tmp_path)
    results.save([], [], notice="")
    titles = [
        ("甲", "First", "a.org", [None, 5, 1, 1]),
        ("乙", "Second", "b.org", [None, 6, 1, 1]),
        ("丙", "Third", "c.org", [None, 1, None, 1]),
        ("丁", "Fourth", "d.org", [1, None, 1, 1]),
    ]
    ways = ["untranslated", "lists", "model", "english"]
    write_titles(
        tmp_path,
        [
            {
                "chinese": chinese,
                "english": english,
                "source": source,
                "id": id,
                "positions": dict(zip(ways, positions, strict=True)),
            }
            for id, (chinese, english, source, positions) in enumerate(titles)
        ],
    )

    text = " ".join(client.get("/evaluation").text.split())

    assert "searches for 4 papers" in text
    assert re.search("In every installation[^%]* 50.0%", text.replace("<td>", " "))
    assert re.search("Optional[^%]* 75.0%", text.replace("<td>", " "))
    assert re.search("No translation[^%]* 25.0%", text.replace("<td>", " "))
    assert re.search("titles in English[^%]* 100.0%", text.replace("<td>", " "))
    assert text.count("used now") == 1
    assert used in text
    assert f"{len(missing)} of 4 titles in Chinese" in text
    for chinese, *_ in titles:
        assert (f">{chinese}</a>" in text) == (chinese in missing)
    for chinese, explanation in missing.items():
        assert explanation in text.partition(f">{chinese}</a>")[2].partition("</li>")[0]
