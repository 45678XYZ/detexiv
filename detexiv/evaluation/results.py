"""The recorded results of the search on the benchmark, which the site shows.

They consist of the scores of every ranking so far and, for the latest one, the
positions of the right papers for each question.
"""

import json
from pathlib import Path
from statistics import fmean

FOLDER = Path(__file__).parent

# According to its authors, at most 5 papers of the benchmark fit a specific question,
# and at most 20 fit a broad one. They expect the right papers among as many results.
FIRST_RESULTS = {"specific": 5, "broad": 20}


def find_missing(question: dict) -> list[dict]:
    """Return the right papers that are not among the first results."""
    last = FIRST_RESULTS[question["kind"]]
    return [
        paper
        for paper in question["papers"]
        if paper["position"] is None or paper["position"] > last
    ]


def calculate_score(questions: list[dict]) -> float:
    """Return the percentage of the right papers that are among the first results.

    Every question counts the same, no matter how many right papers it has.
    """
    missing = fmean(len(find_missing(each)) / len(each["papers"]) for each in questions)
    return round(100 * (1 - missing), 1)


def have_changed(questions: list[dict]) -> bool:
    """Return whether these results are others than the recorded ones.

    Processors do not round numbers in the same way, which can swap papers that are
    almost equally similar to a question. So up to 2% of the papers can be one or two
    places away from where they were.
    """
    new, old = (
        {
            (question["question"], paper["id"]): paper["position"] or float("inf")
            for question in each
            for paper in question["papers"]
        }
        for each in (questions, load_questions())
    )
    moved = [key for key in old if new.get(key) != old[key]]
    return (
        new.keys() != old.keys()
        or len(moved) > len(old) / 50
        or any(abs(new[key] - old[key]) > 2 for key in moved)
    )


def load_rankings() -> list[dict]:
    return json.loads((FOLDER / "rankings.json").read_text("utf-8"))


def load_questions() -> list[dict]:
    return json.loads((FOLDER / "questions.json").read_text("utf-8"))["questions"]


def save(rankings: list[dict], questions: list[dict], notice: str) -> None:
    write("rankings.json", rankings)
    write("questions.json", {"notice": notice, "questions": questions})


def write(name, content):
    text = json.dumps(content, ensure_ascii=False, indent=2)
    (FOLDER / name).write_text(f"{text}\n", "utf-8")
