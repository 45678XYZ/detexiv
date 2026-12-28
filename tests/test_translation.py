"""Questions in Chinese become English ones."""

from collections import defaultdict
from pathlib import Path

import pytest

from detexiv.search import translation
from detexiv.search.meaning import can_read
from detexiv.search.translation import CHINESE, Translation, look_up, make_comparable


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
        # This does not contain "了解" and "常識".
        ("為了解決幻覺的異常識別", "hallucination anomaly detection"),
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
        ("𠮷 檢索", "retrieval", ["𠮷"]),
    ],
)
def test_files_tell_which_parts_they_do_not_know(question, text, left_out):
    assert look_up(question) == Translation(text, left_out)


@pytest.mark.parametrize(
    "question", ["龍貓", "不平等", "機械翻訳とは", "기계 번역", "перевод"]
)
def test_some_questions_have_no_translation(question):
    assert look_up(question) is None


def test_files_have_one_name_for_every_term():
    names = defaultdict(set)
    files = translation.TERMS, translation.WORDS
    for file in files:
        text = Path(translation.__file__).with_name(file).read_text("utf-8")
        for line in text.splitlines():
            if line and not line.startswith("#"):
                english, chinese = line.split("=")
                assert can_read(english)
                for term in chinese.strip().split("|"):
                    assert CHINESE.search(term)
                    names[make_comparable(term)].add(english)

    assert {term: each for term, each in names.items() if len(each) > 1} == {}
    known = translation.read(files[0]) | translation.read(files[1])
    assert known == {term: each.pop().strip() for term, each in names.items()}
