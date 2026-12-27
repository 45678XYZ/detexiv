import polars as pl

from detexiv.evaluation import litsearch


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
