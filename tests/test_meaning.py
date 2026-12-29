"""The model for search by meaning, and the vectors that it gives."""

import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pytest
from django.conf import settings

from detexiv.search import meaning, model_files


@pytest.fixture(scope="module")
def model():
    return meaning.Model(settings.MODEL_FOLDER, exact=True)


def test_vectors_match_the_example_of_the_publisher(model):
    # From https://huggingface.co/MongoDB/mdbr-leaf-ir, with 256 numbers
    questions = ["What is machine learning?", "How does neural network training work?"]
    texts = [
        "Machine learning is a subset of artificial intelligence that focuses on "
        "algorithms that can learn from data.",
        "Neural networks are trained through backpropagation, adjusting weights to "
        "minimize prediction errors.",
    ]

    similarities = [
        model.read_question(question) @ model.read(text)
        for question in questions
        for text in texts
    ]

    assert similarities == pytest.approx([0.7136, 0.4989, 0.4567, 0.6022], abs=0.001)


def test_other_vectors_of_papers_need_another_name(model):
    """If this fails, change NAME in meaning.py, and then the numbers here."""
    title = "Reciprocal rank fusion"
    abstract = "We merge several rankings into one that is better than each of them."
    vector = model.read_paper(title, abstract)

    assert meaning.NAME == "mdbr-leaf-ir-1"
    assert vector.shape == (256,)
    assert vector[:4] == pytest.approx([0.0451, -0.0009, 0.1290, 0.0281], abs=0.0005)


def test_model_does_not_use_the_part_of_openvino_that_can_crash(model):
    operations = model.network.get_runtime_model().get_ops()
    types = {each.get_rt_info()["layerType"].astype(str) for each in operations}

    assert "FullyConnected" in types
    assert "Subgraph" not in types


def test_filling_up_texts_does_not_change_their_vectors(model, monkeypatch):
    monkeypatch.setattr(meaning, "LENGTH_STEP", 1)
    other = meaning.Model(settings.MODEL_FOLDER, exact=True)

    for number in 1, 40, 400:
        text = "word " * number
        assert len(model.tokenizer.encode(text).ids) % 32 == 0
        assert len(other.tokenizer.encode(text).ids) == number + 2
        assert model.read(text) == pytest.approx(other.read(text), abs=1e-5)


def test_long_abstracts_are_cut(model):
    # The model reads 512 tokens, and three of them are not part of the abstract.
    longest = model.read_paper("Title", "word " * 509)

    assert (model.read_paper("Title", "word " * 5000) == longest).all()
    assert (model.read_paper("Title", "word " * 508) != longest).any()


def test_papers_without_text_have_a_vector(model):
    assert model.read_paper("", "").shape == (256,)


@pytest.mark.parametrize(
    "question",
    [
        "naïve Bayes",
        "β-VAE with 5 µm",
        "🔥 C++ & “GPT-4”?",
        "2024",
        "Ångström Đỗ Łukasz Oʻzbek",
    ],
)
def test_questions_can_have_latin_and_greek_letters(model, question):
    assert model.read_question(question) is not None


@pytest.mark.parametrize(
    ("copied", "typed"),
    [("ℓ2 loss", "l2 loss"), ("𝛽-VAE", "β-VAE"), ("eﬃcient", "efficient")],
)
def test_special_letters_from_pdf_files_do_not_matter(model, copied, typed):
    assert (model.read_question(copied) == model.read_question(typed)).all()


@pytest.mark.parametrize(
    "question",
    ["密集检索", "如何改善 dense retrieval", "Плотный поиск", "كلمة", "검색", "ですか"],
)
def test_questions_in_other_scripts_have_no_vector(model, question):
    assert model.read_question(question) is None


def test_threads_can_share_the_model(model):
    texts = [f"{'some words ' * number} about topic {number}" for number in range(40)]
    alone = [model.read(text).tolist() for text in texts]

    with ThreadPoolExecutor(8) as pool:
        together = [vector.tolist() for vector in pool.map(model.read, texts)]

    assert together == [pytest.approx(vector, abs=1e-5) for vector in alone]


def test_threads_take_turns(model, monkeypatch):
    # Otherwise, they sometimes wait for each other forever.
    running = []

    class FakeRequest:
        def __init__(self):
            running.append(self)

        def infer(self, inputs):
            time.sleep(0.001)
            alone = running == [self]
            running.remove(self)
            return {"sentence_embedding": np.full((1, 768), alone)}

    network = SimpleNamespace(create_infer_request=FakeRequest)
    monkeypatch.setattr(model, "network", network)

    with ThreadPoolExecutor(8) as pool:
        vectors = list(pool.map(model.read, ["text"] * 40))

    assert all(vector.all() for vector in vectors)


def test_model_does_not_use_all_processors_of_large_computers(model):
    assert model.network.get_property("INFERENCE_NUM_THREADS") <= 4


@pytest.fixture
def source(monkeypatch, tmp_path):
    """A model that consists of two small files."""
    folder = tmp_path / "source"
    folder.joinpath("onnx").mkdir(parents=True)
    folder.joinpath("onnx/model").write_bytes(b"model")
    folder.joinpath("words").write_bytes(b"words")
    checksums = {
        "onnx/model": sha256(b"model").hexdigest(),
        "words": sha256(b"words").hexdigest(),
    }
    monkeypatch.setattr(model_files, "FILES", checksums)
    monkeypatch.setattr(model_files, "ADDRESS", folder.as_uri())
    return folder


def test_model_is_only_downloaded_if_files_are_missing_or_wrong(source, tmp_path):
    folder = tmp_path / "new" / "folder"

    model_files.download(folder)
    source.joinpath("onnx/model").unlink()
    folder.joinpath("words").write_bytes(b"wor")  # an incomplete download
    model_files.download(folder)

    assert folder.joinpath("model").read_bytes() == b"model"
    assert folder.joinpath("words").read_bytes() == b"words"


def test_downloads_with_the_wrong_checksum_are_refused(source, tmp_path):
    source.joinpath("words").write_bytes(b"something else")

    with pytest.raises(ValueError, match="words is not the file"):
        model_files.download(tmp_path / "folder")

    assert not tmp_path.joinpath("folder", "words").exists()
