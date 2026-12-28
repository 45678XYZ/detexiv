"""Translate questions from Chinese into English, the language of the papers.

Two files list technical terms and common words in Chinese with their English names.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from string import ascii_lowercase, ascii_uppercase

from opencc import OpenCC

from .meaning import can_read
from .query import PHRASE

TERMS = "chinese_terms.txt"
WORDS = "chinese_words.txt"

CHINESE = re.compile("[㐀-鿿]+")
CHINESE_OR_NOT = re.compile("[㐀-鿿]+|[^㐀-鿿]+")
JAPANESE = re.compile("[ぁ-ゖァ-ヺ]")
# Chinese has no spaces, but these characters show where words begin and end. Any other
# single character can be a part of a longer word that the files do not know.
SEPARATORS = "的之了嗎呢吧啊是和與及或而但也都在於對用以把將被從到由"
WORD = re.compile(r"[^\W_][\w.+-]*")
SMALL_LETTERS = str.maketrans(ascii_uppercase, ascii_lowercase)

get_converter = cache(OpenCC)


@dataclass
class Translation:
    text: str
    # Parts of the question that nothing could translate
    left_out: list[str] = field(default_factory=list)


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
    names, pattern = read_both()
    end = 0
    for found in pattern.finditer(make_comparable(question)):
        yield from split_rest(question[end : found.start()], names)
        end = found.end()
        yield question[found.start() : end], names[found[0]]
    yield from split_rest(question[end:], names)


def split_rest(text, names):
    """Yield the text between two terms, in single characters if the files know them."""
    for part in CHINESE_OR_NOT.findall(text):
        characters = make_comparable(part)
        if all(character in names for character in characters):
            yield from zip(part, map(names.get, characters), strict=True)
        else:
            yield part, None


@cache
def read_both():
    """Return the English names of all terms and words, and a pattern to find them."""
    names = read(WORDS) | read(TERMS)
    # Of all terms that start at the same place, this finds the longest one.
    longest_first = sorted(names, key=len, reverse=True)
    separators = make_comparable(SEPARATORS)
    terms = [term for term in longest_first if len(term) > 1 or term in separators]
    return names, re.compile("|".join(map(re.escape, terms)))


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
            names[make_comparable(term)] = english.strip()
    return names


def make_comparable(text):
    """Return a text with simplified characters and small letters.

    It has as many characters as before, because each one is converted separately.
    """
    characters = map(get_converter("t2s").convert, text)
    return "".join(characters).translate(SMALL_LETTERS)
