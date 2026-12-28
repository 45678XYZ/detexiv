"""Questions in Chinese become English ones."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
import requests
from requests.utils import select_proxy

from detexiv.search import translation
from detexiv.search.meaning import can_read
from detexiv.search.translation import (
    CHINESE,
    PROMPT,
    Translation,
    look_up,
    make_comparable,
    read_both,
    translate,
    vary,
)

SERVER = "http://translator:8080"


class FakeModel:
    """A translation model that gives a prepared answer, or raises an exception."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    def send(self, session, request, proxies, **kwargs):
        assert select_proxy(request.url, proxies) is None
        self.requests.append((request.method, request.url, json.loads(request.body)))
        if isinstance(self.answer, Exception):
            raise self.answer
        response = requests.Response()
        response.status_code, response._content = self.answer
        return response

    @property
    def texts(self):
        """The texts to translate, without the prompt."""
        messages = [body["messages"][0]["content"] for _, _, body in self.requests]
        assert all(message.startswith(PROMPT) for message in messages)
        return [message.removeprefix(PROMPT) for message in messages]


@pytest.fixture
def fake_model(monkeypatch):
    """Call this with the answer: a text, an exception, or a status and content."""

    def start(answer):
        if isinstance(answer, str):
            content = {"choices": [{"message": {"content": answer}}]}
            answer = 200, json.dumps(content).encode()
        fake = FakeModel(answer)
        monkeypatch.setattr(
            requests.Session, "send", lambda *args, **kwargs: fake.send(*args, **kwargs)
        )
        return fake

    return start


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("檢索增強生成", "retrieval-augmented generation"),
        ("检索增强生成", "retrieval-augmented generation"),
        ("資訊檢索", "information retrieval"),
        ("信息检索", "information retrieval"),
        ("機器翻譯 機器學習", "machine translation machine learning"),
        ("ＢＥＲＴ 微調", "BERT fine-tuning"),
        ("KV快取、kv緩存", "key-value cache"),
        ("如何評估推薦系統的公平性？", "evaluation recommender system fairness"),
        ("用 GPT-4o 和 C++ 做摘要", "GPT-4o C++ summarization"),
        ("冷啟動問題的“對比學習”", 'cold-start problem "contrastive learning"'),
        ('"dense retrieval"、檢索和"的"', '"dense retrieval" retrieval'),
        ("“沒有標註的訓練資料”", "without annotation training data"),
        ('檢索 "檢索"、檢索 "！"', 'retrieval "retrieval"'),
        ("word to word 對齊", "word to word alignment"),
        ("機器翻譯・語音辨識", "machine translation speech recognition"),
        ("C# 與 R&D 的文件檢索", "C# R&D document retrieval"),
        ("詩的情感分析", "poem sentiment analysis"),
        # The files only have these terms with words of Taiwan.
        ("图卷积神经网络", "graph convolutional network"),
        ("數據挖掘的遺傳算法", "data mining genetic algorithm"),
        ("数据转文本", "data-to-text generation"),
        # These do not contain "了解", "常識", "區分", "大模型", and "地理".
        ("為了解決幻覺的異常識別", "hallucination anomaly detection"),
        ("方言的地區分布", "dialect region distribution"),
        ("擴大模型", "expansion model"),
        ("更好地理解方言", "understanding dialect"),
        # Single characters are words if they are not next to unknown ones.
        ("我要找方言", "dialect"),
    ],
)
def test_files_translate_chinese(question, text):
    assert look_up(question) == Translation(text)


@pytest.mark.parametrize(
    ("question", "text", "left_out"),
    [
        ("推薦龍貓與獨角獸的電影", "recommendation movie", ["龍貓", "獨角獸"]),
        ("龍貓BERT模型", "BERT model", ["龍貓"]),
        ("用有機化學做檢索", "chemistry retrieval", ["有機"]),
        ("俄語 перевод 檢索", "Russian retrieval", ["перевод"]),
        # Stainless steel, although the files know the word "不"
        ("不鏽鋼的瑕疵檢測", "defect detection", ["不鏽鋼"]),
        # This does not contain "醫學".
        ("中醫學院", "traditional Chinese medicine", ["學院"]),
        ("𠮷 檢索", "retrieval", ["𠮷"]),
    ],
)
def test_files_tell_which_parts_they_do_not_know(question, text, left_out):
    assert look_up(question) == Translation(text, left_out)


@pytest.mark.parametrize(
    "question", ["龍貓", "不平等", "機械翻訳とは", "기계 번역", "перевод"]
)
def test_some_questions_have_no_translation_without_the_model(question):
    assert translate(question) is None


def test_model_gets_technical_terms_in_english(fake_model):
    model = fake_model("Do totoros use\nretrieval-augmented generation? ")

    result = translate("龍貓會使用檢索增強生成的軟體嗎？", SERVER)

    assert result.text == "Do totoros use retrieval-augmented generation?"
    assert result.left_out == []
    [(method, url, _)] = model.requests
    assert (method, url) == ("POST", "http://translator:8080/v1/chat/completions")
    # The rest is in simplified characters, with the words of mainland China.
    assert model.texts == ["龙猫会使用 retrieval-augmented generation 的软件吗?"]


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("龍貓生成語言的能力", "龙猫生成语言的能力"),  # contains no "成語"
        ("哪個指標有用？", "哪个指标有用?"),  # OpenCC would write "指针"
        ("行程規劃", "行程规划"),  # OpenCC would write "进程"
    ],
)
def test_model_gets_other_words_with_the_same_meaning(fake_model, question, text):
    model = fake_model("something in English")

    translate(question, SERVER)

    assert model.texts == [text]


def test_questions_do_not_go_to_a_proxy(fake_model, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.org")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.example.org")
    model = fake_model("Do totoros dream?")

    assert translate("龍貓會作夢嗎？", SERVER).text == "Do totoros dream?"
    assert len(model.requests) == 1


@pytest.mark.parametrize(
    "answer", ['Do "totoros" dream?', "Do “totoros” dream?", 'Do ""totoros"" dream?']
)
def test_quotes_of_the_model_do_not_become_exact_phrases(fake_model, answer):
    fake_model(answer)

    assert translate("「龍貓」會作夢嗎？", SERVER).text == "Do totoros dream?"
    assert translate('"龍貓"會作夢嗎？', SERVER).text == answer


@pytest.mark.parametrize("question", ["機械翻訳とは", "기계 번역", "перевод"])
def test_model_also_gets_questions_in_other_languages(fake_model, question):
    model = fake_model("machine translation")

    assert translate(question, SERVER).text == "machine translation"
    assert model.texts == [question]


def test_model_is_only_needed_if_there_are_other_words_than_technical_terms(fake_model):
    model = fake_model("How can I train without annotations?")

    assert translate("BERT、語言模型", SERVER) == Translation("BERT language model")
    assert model.requests == []
    assert translate("沒有標註時如何訓練？", SERVER) == Translation(
        "How can I train without annotations?"
    )


@pytest.mark.parametrize(
    "answer",
    [
        requests.ConnectionError("no route for 龍貓"),
        requests.ReadTimeout("no answer for 龍貓"),
        (503, b'{"error": {"message": "Loading model"}}'),
        (200, b"<html>"),
        (200, b"[]"),
        (200, b'{"choices": []}'),
        (200, b'{"choices": [{"message": {"content": null}}]}'),
        "",
        "翻譯龍貓",
    ],
)
def test_files_help_if_the_model_does_not(fake_model, caplog, answer):
    model = fake_model(answer)

    result = translate("龍貓的情感分析", SERVER)

    assert result == Translation("sentiment analysis", ["龍貓"])
    assert len(model.requests) == 1
    assert "龍貓" not in caplog.text


def test_only_a_few_threads_wait_for_the_model(fake_model, monkeypatch, caplog):
    model = fake_model("Do totoros have feelings?")
    everyone = Barrier(3)  # both threads that wait for an answer, and this test
    send = model.send

    def wait(*args, **kwargs):
        everyone.wait(timeout=10)
        everyone.wait(timeout=10)
        return send(*args, **kwargs)

    monkeypatch.setattr(model, "send", wait)

    with ThreadPoolExecutor(2) as pool:
        slow = [pool.submit(translate, "龍貓的情感分析", SERVER) for _ in range(2)]
        everyone.wait(timeout=10)
        third = translate("龍貓的情感分析", SERVER)
        everyone.wait(timeout=10)

    assert third.text == "sentiment analysis"
    assert "Too many translations" in caplog.text
    assert {each.result().text for each in slow} == {"Do totoros have feelings?"}
    monkeypatch.setattr(model, "send", send)
    assert translate("龍貓的情感分析", SERVER).text == "Do totoros have feelings?"


def test_files_have_every_term_once():
    names = defaultdict(set)
    for file in translation.TERMS, translation.WORDS:
        text = Path(translation.__file__).with_name(file).read_text("utf-8")
        for line in text.splitlines():
            if line and not line.startswith("#"):
                english, chinese = line.split("=")
                assert can_read(english)
                for term in chinese.strip().split("|"):
                    assert CHINESE.search(term)
                    for same_term in vary(term):
                        names[make_comparable(same_term)].add((english.strip(), file))

    assert {term: each for term, each in names.items() if len(each) > 1} == {}
    assert read_both() == {term: english for term, [(english, _)] in names.items()}
