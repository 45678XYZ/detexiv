"""Turn the TeX in titles, abstracts, and author names into plain text."""

import re

from pylatexenc import latex2text, latexwalker
from pylatexenc.latex2text import MacroTextSpec
from pylatexenc.macrospec import std_macro

# TeX gives these characters a meaning. Where they are plain text, a private character
# takes their place during the conversion.
STAND_INS = {ord(char): chr(0xE000 + i) for i, char in enumerate("%&#~$")}
STAND_INS_BACK = {ord(stand_in): char for char, stand_in in STAND_INS.items()}

PERCENT_AND_SIMILAR = re.compile(r"(?<!\\)[%&#]")

# "Figure~1" uses the tilde as a space. After a space or a bracket it means "about".
TILDE = re.compile(r"(?<![\w.,;:)}\]\\])~")

# Dollar signs enclose formulas, but also stand for money. When a number follows, these
# are Pandoc's rules, which tell "$5$ to $10$" from "$5 to $10".
FORMULA_CHAR = r"(?:\\.|[^$\\])"
DOLLAR = re.compile(
    rf"""
      \\.
    | \$\$ {FORMULA_CHAR}+ \$\$
    | \$ (?!\s?\d) {FORMULA_CHAR}+ \$
    | \$ {FORMULA_CHAR}+ (?<!\s) \$ (?!\d)
    | (?P<money> \$)
    """,
    re.VERBOSE,
)

# Commands for single letters end with a space that is not part of the word: "\L ukasz".
LETTER = re.compile(r"(\\(?:aa|AA|ae|AE|oe|OE|ss|[oOlLij])) ")

# Commands that only change how text looks. They disappear, and their content stays.
FORMATTING = """
    em it sl sc bf tt rm sf cal
    itshape slshape scshape bfseries ttfamily rmfamily sffamily
    textsf texttt textmd textup mbox url
    mathbf mathit mathsf mathtt mathcal mathbb mathfrak mathscr
    left right
""".split()

# What readers never see: names of commands, and the arguments of some of them.
MARKUP = re.compile(r"\\(?:href|cite\w*|begin|end)\{[^}]*\}|\\[a-zA-Z]+|\\.|[{}]")
MAX_LOST_LETTERS = 0.05


def make_parser_context():
    context = latexwalker.get_default_latex_context_db()
    two_arguments = [std_macro(name, False, 2) for name in ("href", "tfrac", "dfrac")]
    context.add_context_category("detexiv", macros=two_arguments, prepend=True)
    return context


def make_converter():
    context = latex2text.get_default_latex_context_db()
    rules = [MacroTextSpec(name, discard=False) for name in FORMATTING]
    rules += [
        MacroTextSpec("href", "%(2)s"),
        MacroTextSpec("tfrac", "%s/%s"),
        MacroTextSpec("dfrac", "%s/%s"),
        MacroTextSpec("over", "/"),
        MacroTextSpec("-", discard=True),
    ]
    context.add_context_category("detexiv", macros=rules, prepend=True)
    context.set_unknown_macro_spec(MacroTextSpec("", convert_unknown))
    return latex2text.LatexNodes2Text(
        latex_context=context,
        math_mode="text",
        # TeX drops the space in "\log n", but "logn" is hard to read as plain text.
        strict_latex_spaces={
            "between-macro-and-chars": False,
            "between-latex-constructs": True,
        },
    )


def convert_unknown(node):
    r"""Convert a command that is not part of TeX.

    Authors leave their own commands in abstracts. Without content, such as \oursys, it
    stands for a name, and the name of the command is close to it. With content, such as
    \term{support verb}, it is formatting.
    """
    following = node.parsing_state.s[node.pos + node.len :]
    has_content = following.startswith("{") and not following.startswith("{}")
    if has_content or not node.macroname.isalpha():
        return ""
    return node.macroname + node.macro_post_space


parser_context = make_parser_context()
converter = make_converter()


def clean_text(text):
    """Return the text without TeX, and whether that worked.

    If it did not work, the text is the original one.
    """
    original = join_lines(text)
    if not re.search(r"[\\$]", original):
        return original, True
    try:
        cleaned = convert(original)
    except Exception:  # pylatexenc raises many kinds of errors for broken TeX
        return original, False
    expected = count_letters(MARKUP.sub("", original))
    if count_letters(cleaned) < (1 - MAX_LOST_LETTERS) * expected:
        return original, False
    return cleaned, True


def convert(text):
    text = PERCENT_AND_SIMILAR.sub(use_stand_in, text)
    text = TILDE.sub(use_stand_in, text)
    text = DOLLAR.sub(lambda m: use_stand_in(m) if m["money"] else m[0], text)
    text = LETTER.sub(r"\1{}", text)
    text = converter.latex_to_text(text, latex_context=parser_context)
    # Readers of an abstract cannot look up what was cited.
    text = text.replace("<cit.>", "[...]")
    return join_lines(text.translate(STAND_INS_BACK))


def use_stand_in(match):
    return match[0].translate(STAND_INS)


def join_lines(text):
    return " ".join(text.split())


def count_letters(text):
    return sum(char.isalpha() for char in text)


def split_authors(text):
    """Return the names in an author line, without affiliations."""
    text, _ = clean_text(text)
    previous = None
    while text != previous:  # affiliations can contain further parentheses
        previous, text = text, re.sub(r"\(([^()]*)\)", remove_parentheses, text)
    names = re.split(r"[,;:&]|\band\b", text)
    return [name for name in map(join_lines, names) if name]


def remove_parentheses(match):
    """Turn an affiliation into a comma and a nickname into a space.

    Some lines have no comma after an affiliation: "Ann Lee (U. Geneva) Bo Chen". But a
    nickname is in the middle of a name: "Shyong (Tony) K. Lam".
    """
    words = match[1].split()
    return " " if len(words) == 1 and words[0].istitle() else ","
