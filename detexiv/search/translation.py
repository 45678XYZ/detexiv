"""Translate questions into English, the language of the papers.

Two files list technical terms and common words in Chinese with their English names.
That is enough for keywords. For whole sentences, there is a translation model. It often
does not know technical terms, so it gets those in English. The model runs in a server
of its own, which is optional, because it needs 1.5 GB of memory.
"""

import logging
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from string import ascii_lowercase, ascii_uppercase
from threading import BoundedSemaphore

import requests
from opencc import OpenCC

from .meaning import can_read
from .query import PHRASE

TERMS = "chinese_terms.txt"
WORDS = "chinese_words.txt"

PROMPT = (
    "Translate the following search for research papers into English. Note that you "
    "should only output the translated result without any additional explanation:\n\n"
)
MAX_TOKENS = 100  # about 450 characters, which is more than the site searches for
TIMEOUT = 15  # seconds

CHINESE = re.compile("[㐀-鿿]+")
CHINESE_OR_NOT = re.compile("[㐀-鿿]+|[^㐀-鿿]+")
QUOTES = re.compile('["“”„]')
JAPANESE = re.compile("[ぁ-ゖァ-ヺ]")
# Chinese has no spaces, but these characters show where words begin and end. Any other
# single character can be a part of a longer word that the files do not know.
SEPARATORS = "的之了嗎呢吧啊是和與及或而但也都在於對用以把將被從到由"
# Words with the same meaning, most of them from Taiwan and from mainland China. A term
# in the files also stands for the same term with the other words. If a word contains
# another one, it comes first.
SAME_WORDS = """
    網路|網絡 資料|數據 資訊|信息 語意|語義 文字|文本 文件|文檔 句子|語句|文句 字元|字符
    搜尋|搜索 辨識|識別 偵測|檢測 擷取|抽取|提取|萃取 探勘|挖掘 斷詞|分詞 相依|依存
    影像|圖像 視訊|視頻|影片 回饋|反饋 智慧|智能 使用者|用戶 提示詞|提示 品質|質量
    類神經|神經 深層|深度 遞迴|遞歸 摺積|卷積 強化學習|增強學習 微調|精調 多模態|多模式
    演算法|算法 程式碼|代碼 函式|函數 最佳化|優化 平行|並行 線上|在線 即時|實時
    軟體|軟件 硬體|硬件
""".split()
WORD = re.compile(r"[^\W_][\w.+#&@%'’/-]*")  # such as "C#" and "R&D"
SMALL_LETTERS = str.maketrans(ascii_uppercase, ascii_lowercase)

get_converter = cache(OpenCC)

# A translation takes seconds. If every thread of the site waited for one, nobody else
# could search.
free_places = BoundedSemaphore(2)

logger = logging.getLogger(__name__)


@dataclass
class Translation:
    text: str
    # Parts of the question that nothing could translate
    left_out: list[str] = field(default_factory=list)


def translate(question: str, server: str = "") -> Translation | None:
    """Return a question in English, or None if nothing can translate it.

    "server" is the address of the translation model, if there is one.
    """
    text = name_terms(question)
    if server and not can_read(text) and (answer := ask(server, text)):
        return Translation(answer)
    return look_up(question)


def name_terms(question):
    """Return a question with technical terms in English.

    The rest of a Chinese question gets simplified characters, because the model
    understands those better.
    """
    if not is_chinese(question):
        return question
    terms = read(TERMS)
    text = "".join(
        f" {english} " if make_comparable(part) in terms else simplify(part, english)
        for part, english in split(question)
    )
    return " ".join(text.split())


def simplify(part, english):
    """Return a part of a question with simplified characters.

    If the files know a word of mainland China with the same meaning, this returns that
    word. Without this condition, "指標" would become a pointer instead of a metric.
    """
    word = get_converter("tw2sp").convert(part)
    if english and read_both().get(word) == english:
        return word
    return get_converter("t2s").convert(part)


def look_up(question: str) -> Translation | None:
    """Translate the parts of a Chinese question that the two files know."""
    if not is_chinese(question):
        return None
    words, left_out = [], []
    for place, section in enumerate(PHRASE.split(question)):
        is_in_quotes = place % 2
        known = []
        for part, english in split(section):
            if english is None:
                for word in WORD.findall(part):
                    (known if can_read(word) else left_out).append(word)
            elif english and english not in (known if is_in_quotes else words + known):
                known.append(english)
        # Of a phrase with several names, nobody knows the exact words in English.
        if is_in_quotes and known and (len(known) == 1 or not CHINESE.search(section)):
            known = [f'"{" ".join(known)}"']
        words += known
    return Translation(" ".join(words), left_out) if words else None


def is_chinese(text):
    return bool(CHINESE.search(text)) and not JAPANESE.search(text)


def split(question) -> Iterator[tuple[str, str | None]]:
    """Yield the parts of a question, with English names for those that files have."""
    question = unicodedata.normalize("NFKC", question)
    text = make_comparable(question)
    names = read_both()
    end = 0
    for start, next_end in [*find_words(text, names), (len(text), len(text))]:
        for part in CHINESE_OR_NOT.findall(question[end:start]):
            yield part, None
        if start < next_end:
            yield question[start:next_end], names[text[start:next_end]]
        end = next_end


def find_words(text, names):
    """Return the places of known words in a Chinese text.

    There can be several ways to split a text. The best one leaves out the fewest
    characters. If ways are equal in this, the one with the fewest unknown parts is
    better, then the one with the fewest parts, and then the one whose first parts are
    longer.
    """
    longest = max(map(len, names))
    separators = make_comparable(SEPARATORS)
    # The best way to split each beginning of the text: how many characters it leaves
    # out, the number of unknown parts and of all parts, and the places of known words
    ways = [(0, 0, 0, [])]
    for end in range(1, len(text) + 1):
        options = []
        for start in range(end - 1, max(0, end - longest) - 1, -1):
            left_out, unknown, parts, words = ways[start]
            part = text[start:end]
            if part in names:
                # A single character can belong to a word that is not in the files.
                left_out += len(part) == 1 and part not in separators
                words = [*words, (start, end)]
            elif CHINESE_OR_NOT.fullmatch(part):
                left_out += len(part)
                unknown += 1
            else:
                continue
            options.append((left_out, unknown, parts + 1, words))
        ways.append(min(options, key=lambda way: way[:3]))
    return ways[-1][3]


@cache
def read_both():
    """Return the English names of all technical terms and common words."""
    return read(WORDS) | read(TERMS)


@cache
def read(file):
    """Return a dictionary from the Chinese terms in a file to their English names."""
    names = {}
    text = Path(__file__).with_name(file).read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        english, _, chinese = line.partition("=")
        for term in filter(None, chinese.strip().split("|")):
            for same_term in vary(term):
                names[make_comparable(same_term)] = english.strip()
    return names


def vary(term):
    """Return a term with all words that have the same meaning."""
    terms = [term]
    for group in SAME_WORDS:
        words = group.split("|")
        if found := next((word for word in words if word in term), None):
            terms = [each.replace(found, word) for each in terms for word in words]
    return terms


def make_comparable(text):
    """Return a text with simplified characters and small letters.

    It has as many characters as before, because each one is converted separately.
    """
    characters = map(get_converter("t2s").convert, text)
    return "".join(characters).translate(SMALL_LETTERS)


def ask(server, text):
    """Return a translation by the model, or None if it is not available right now."""
    if not free_places.acquire(blocking=False):
        logger.warning("Too many translations at the same time")
        return None
    try:
        with requests.Session() as session:
            session.trust_env = False  # Questions must not go to a proxy.
            response = session.post(
                f"{server}/v1/chat/completions",
                json={
                    "messages": [{"role": "user", "content": PROMPT + text}],
                    "max_tokens": MAX_TOKENS,
                    "temperature": 0,  # always the same answer to the same question
                },
                timeout=TIMEOUT,
            )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"]
        answer = " ".join(answer.split())
    except (requests.RequestException, LookupError, TypeError, AttributeError) as error:
        # The message could contain the question, which must not appear in logs.
        logger.error("Translation failed: %s", type(error).__name__)
        return None
    finally:
        free_places.release()
    if not PHRASE.search(text):
        # Papers do not have to contain a phrase only because the model quotes it.
        answer = QUOTES.sub("", answer)
    return answer if can_read(answer) else None
