"""Turn the TeX in titles, abstracts, and author names into plain text."""

import re

from pylatexenc import latex2text, latexwalker
from pylatexenc.latex2text import MacroTextSpec
from pylatexenc.macrospec import std_macro

# Many abstracts have ``double'' and `single' quotes like these, even without other TeX.
# An apostrophe within a word does not end them, and neither does an accent, as in \"o.
DOUBLE_QUOTES = re.compile(
    r"""
    `` \s* ( (?: \\. | (?! ``) [^\\"] )+? )
    (?: \s* '' (?! ') | (?<! \s) " (?! \w) )
    """,
    re.VERBOSE,
)
SINGLE_QUOTES = re.compile(
    r"""
    (?<! [^\s(\[{“"/–—-] )  # at the start of the text, or after one of these
    ` (?! \s) ( (?: \\. | [^\\`] )+? ) ' (?! \w)
    """,
    re.VERBOSE,
)

# TeX gives these characters a meaning. Where they are plain text, a private character
# takes their place during the conversion. So it does for primes in formulas, which are
# not quotes.
STAND_INS = {ord(char): chr(0xE000 + i) for i, char in enumerate("%&#~$-'")}
STAND_INS_BACK = {ord(stand_in): char for char, stand_in in STAND_INS.items()}

# Web addresses, which must not change. Authors put a backslash before some characters.
ESCAPED = r"\\([%&#~$_])"
ADDRESS = re.compile(rf"(?:https?://|www\.)(?:{ESCAPED}|[^\s\\{{}}$])+")

PERCENT_AND_SIMILAR = re.compile(r"(?<!\\)[%&#]")

# "Figure~1" uses the tilde as a space. After a space or a bracket it means "about".
TILDE = re.compile(r"(?<![\w.,;:)}\]\\$'\"’”])~")

# Many texts have such a space, but no other TeX. There, the tilde has other meanings
# after a number or a single letter, as in "5~10" and "x~N(0,1)", and before "=" or "0",
# as in "F1~=0.9" and "AUC~0.8".
SPACE = re.compile(
    rf"(?P<address>{ADDRESS.pattern})|(?:(?<=[^\W\d_]{{2}})|(?<=[.,;:)\]]))~(?![=0])"
)

# Dollar signs enclose formulas, but also stand for money. When a number follows, these
# are Pandoc's rules, which tell "$5$ to $10$" from "$5 to $10".
FORMULA_CHAR = r"(?:\\.|[^$\\])"
DOLLAR = re.compile(
    rf"""
      \\.
    | \$\$ {FORMULA_CHAR}+ \$\$
    | \$ (?!\s?\d) {FORMULA_CHAR}+ \$
    | \$ {FORMULA_CHAR}+ (?<![\s(\[]) \$ (?!\d)
    | (?P<money> \$)
    """,
    re.VERBOSE,
)

# Commands for single letters end with a space that is not part of the word: "\L ukasz".
LETTER = re.compile(r"(\\(?:aa|AA|ae|AE|oe|OE|ss|[oOlLij])) ")

# Plain text needs parentheses where TeX has braces: "n^{1+x}" is not "n^1+x".
OPERATOR = r"[-+*/=,\s]"
EXPONENT = re.compile(rf"([_^])\{{([^{{}}]+{OPERATOR}[^{{}}]*)\}}")
FRACTIONS = "frac tfrac dfrac cfrac sfrac nicefrac".split()

# Commands that only change how text looks. They disappear, and their content stays.
FORMATTING = """
    em it sl sc bf tt rm sf cal
    itshape slshape scshape bfseries ttfamily rmfamily sffamily
    textsf texttt textmd textup mbox url
    mathbf mathit mathsf mathtt mathcal mathbb mathfrak mathscr
    left right big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr Biggl Biggr
    displaystyle textstyle limits nolimits
    small noindent xspace
""".split()

# Readers of an abstract cannot look up what was cited.
CITATIONS = """
    cite citet citep citealt citealp citeauthor citeyear citeyearpar Citet Citep
""".split()

# Other commands that pylatexenc does not know or converts in a less useful way.
REPLACEMENTS = {
    "-": "",
    "label": "",
    "operatorname": "%(2)s",
    "textsuperscript": "^%s",
    "binom": "binom(%s, %s)",
    "over": "/",
    "colon": ":",
    "ne": "≠",
    "textless": "<",
    "textgreater": ">",
    "checkmark": "✓",
    "euro": "€",
}

# The arguments of commands that the parser of pylatexenc does not know.
ARGUMENTS = {
    "tfrac": "{{",
    "dfrac": "{{",
    "cfrac": "{{",
    "sfrac": "{{",
    "binom": "{{",
    "href": "{{",
    "operatorname": "*{",
    "textsuperscript": "{",
}

# What readers never see: names of commands, and the arguments of some of them.
MARKUP = re.compile(
    r"\\(?:cite\w*|label|begin|end)(?:\[[^\]]*\])*\{[^}]*\}"
    r"|\\href\{([^}]*)\}(?=\{\1\})"  # a link whose text is its address
    r"|\\[a-zA-Z]+|\\.|[{}]"
)
MAX_LOST_LETTERS = 0.05


def make_parser_context():
    context = latexwalker.get_default_latex_context_db()
    macros = [std_macro(name, arguments) for name, arguments in ARGUMENTS.items()]
    context.add_context_category("detexiv", macros=macros, prepend=True)
    return context


def make_converter():
    context = latex2text.get_default_latex_context_db()
    macros = [
        *(MacroTextSpec(name, discard=False) for name in FORMATTING),
        *(MacroTextSpec(name, "[...]") for name in CITATIONS),
        *(MacroTextSpec(name, convert_fraction) for name in FRACTIONS),
        MacroTextSpec("href", convert_link),
        *(MacroTextSpec(name, text) for name, text in REPLACEMENTS.items()),
    ]
    context.add_context_category("detexiv", macros=macros, prepend=True)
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


def convert_arguments(node, l2tobj):
    return [l2tobj.nodelist_to_text([part]) for part in node.nodeargd.argnlist]


def convert_fraction(node, l2tobj):
    return "/".join(
        f"({part})" if re.search(OPERATOR, part) else part
        for part in convert_arguments(node, l2tobj)
    )


def convert_link(node, l2tobj):
    address, text = convert_arguments(node, l2tobj)
    return text if text == address else f"{text} ({address})"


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

    If it did not work, the text still contains TeX.
    """
    text = convert_quotes(join_lines(text))
    if not re.search(r"[\\$]", text):
        return SPACE.sub(lambda match: match["address"] or " ", text), True
    original = text.translate(STAND_INS_BACK)
    try:
        cleaned = convert(text)
    except Exception:  # pylatexenc raises many kinds of errors for broken TeX
        return original, False
    expected = count_letters(MARKUP.sub("", original))
    if count_letters(cleaned) < (1 - MAX_LOST_LETTERS) * expected:
        return original, False
    return cleaned, True


def convert_quotes(text):
    text = DOLLAR.sub(protect_primes, text)
    text = DOUBLE_QUOTES.sub(r"“\1”", text)
    return SINGLE_QUOTES.sub(r"‘\1’", text)


def convert(text):
    text = ADDRESS.sub(protect_address, text)
    text = PERCENT_AND_SIMILAR.sub(use_stand_in, text)
    text = TILDE.sub(use_stand_in, text)
    text = DOLLAR.sub(lambda m: use_stand_in(m) if m["money"] else m[0], text)
    text = LETTER.sub(r"\1{}", text)
    text = EXPONENT.sub(r"\1(\2)", text)
    text = converter.latex_to_text(text, latex_context=parser_context)
    return join_lines(text.translate(STAND_INS_BACK))


def protect_primes(match):
    return re.sub(r"(?<!\\)'", use_stand_in, match[0])


def protect_address(match):
    return re.sub(ESCAPED, r"\1", match[0]).translate(STAND_INS)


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
    # The name of a group at the start can contain "and", so it ends at the colon.
    group = re.match(r"[^,;:]+:|", text)[0]
    names = re.split(r"[,;:&]|\band\b", text.removeprefix(group))
    names = [group.rstrip(":"), *names]
    return [name for name in map(join_lines, names) if name]


def remove_parentheses(match):
    """Turn an affiliation into a comma and a nickname into a space.

    Some lines have no comma after an affiliation: "Ann Lee (U. Geneva) Bo Chen". But a
    nickname is in the middle of a name: "Shyong (Tony) K. Lam".
    """
    words = match[1].split()
    return " " if len(words) == 1 and words[0].istitle() else ","
