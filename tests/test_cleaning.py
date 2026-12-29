"""Most examples come from real arXiv records."""

import pytest

from detexiv.papers import cleaning
from detexiv.papers.cleaning import clean_text, split_authors


@pytest.mark.parametrize(
    "text",
    [
        "Targets are blocked across three H&M windows with fixed catalogs",
        "IG-Search adds only ~6.4% to per-step training time",
        "Store a function f: U ->{0,1}^r that has specified values",
        "based on the society`s different needs and the users' queries",
        "Run `pip install x` or `pip install y`, and don't stop",
        "We call `foo()`, and the users' own code",
        'the ``unfinished quote. They said "yes" and left',
        "with 5~10 examples, where x~N(0,1), MCC~=0.7, and AUC~0.8",
        "see https://a.org/~b/c~d and https://b.org/c/#:~:text=An%20Example",
    ],
)
def test_text_without_tex_stays_the_same(text):
    assert clean_text(text) == (text, True)


@pytest.mark.parametrize(
    ("original", "cleaned"),
    [
        ("the ``focus of attention'' mechanism", "the “focus of attention” mechanism"),
        ('Focus on ``only" and ``Not"', "Focus on “only” and “Not”"),
        ("Nosofsky's `Context Model' (GCM)", "Nosofsky's ‘Context Model’ (GCM)"),
        (
            'translation~(NMT), e.g.~for SemEval~2012 and~"others"',
            'translation (NMT), e.g. for SemEval 2012 and "others"',
        ),
        ("say `we don't know', or", "say ‘we don't know’, or"),
        ("they ``call it `a cut' ''.", "they “call it ‘a cut’”."),
        ("```One' or two'' and ``not `three'''", "“‘One’ or two” and “not ‘three’”"),
        (r"a `caf\'{e}' or ``M\"uller'' in \emph{B}", "a ‘café’ or “Müller” in B"),
        (r"\`a la carte, `$n$' and ``10\%''", "à la carte, ‘n’ and “10%”"),
        (r"``$f''(x)$ is convex'', not $f'$", "“f''(x) is convex”, not f'"),
        (r"``BERT''~\cite{a} and `AI'~\cite{b}", "“BERT” [...] and ‘AI’ [...]"),
        (r"a caff\`e in the users' \emph{own} way", "a caffè in the users' own way"),
    ],
)
def test_quotes_become_typographic(original, cleaned):
    assert clean_text(original) == (cleaned, True)


@pytest.mark.parametrize(
    ("original", "cleaned"),
    [
        # Characters that TeX gives a meaning
        (r"R&D at 5% of \textbf{all} C# users", "R&D at 5% of all C# users"),
        (r"for only $32.41, about $60\times$ less", "for only $32.41, about 60× less"),
        (r"from $5.26\%$ to $2.99\%$", "from 5.26% to 2.99%"),
        (r"$\times$3.9--6.4 fewer LLM calls", "×3.9–6.4 fewer LLM calls"),
        (r"between $5M and $10M, or \$7M", "between $5M and $10M, or $7M"),
        (r"rules cut \emph{recall} by ~40 points", "rules cut recall by ~40 points"),
        (r"score on business~A, for $k$~items", "score on business A, for k items"),
        # Accents and math
        (r"M\'etodos de Selecci\'on", "Métodos de Selección"),
        (r"\L ukasz J{\o}rgensen, Dumlup{\i}nar", "Łukasz Jørgensen, Dumlupınar"),
        (r"$\Omega((1-\tfrac{\log k}{w}) k)$", "Ω((1-(log k)/w) k)"),
        (r"$n^{1+1/c}$, not $10^{-3}$ or $J_{prod}$", "n^(1+1/c), not 10^-3 or J_prod"),
        (r"a novel method Suffix-\sigma that", "a novel method Suffix-σ that"),
        (r"$\mathcal{F}$ and $\mathbf{x}\in\mathbb{R}^d$", "F and x∈R^d"),
        (r"$\left(a \ne b\right)$ with p \textless 0.05", "(a ≠ b) with p < 0.05"),
        # Formatting and links
        (r"decreases {\em interest} in {\sc pos}", "decreases interest in pos"),
        (r"website -- \texttt{digg.com} -- for", "website – digg.com – for"),
        (
            r"word \hbox{co-occurrence} probabilities",
            "word co-occurrence probabilities",
        ),
        (r"{\em free-indexation\/}, the", "free-indexation, the"),
        (r"See \href{https://a.org}{our site}", "See our site (https://a.org)"),
        (r"\href{http://a.org/~b/c_d}{http://a.org/~b/c_d}", "http://a.org/~b/c_d"),
        (
            r"\emph{Code}: https://a.org/x--y~z\_1?a&b",
            "Code: https://a.org/x--y~z_1?a&b",
        ),
        (r"Code: \url{https://a.org/~x_y}", "Code: https://a.org/~x_y"),
        (
            r"uses the PALAVRAS parser \citep{Bick2000}.",
            "uses the PALAVRAS parser [...].",
        ),
        # Commands that the authors defined themselves
        (
            r"we propose \oursys, an on-disk system",
            "we propose oursys, an on-disk system",
        ),
        (r"\oursys{} is a \term{support verb}", "oursys is a support verb"),
    ],
)
def test_tex_becomes_plain_text(original, cleaned):
    assert clean_text(original) == (cleaned, True)


def test_line_breaks_become_spaces():
    assert clean_text("  Two lines\n  of text\n") == ("Two lines of text", True)
    assert clean_text("Two \\emph{lines\n  of} text") == ("Two lines of text", True)


def test_broken_tex_stays_the_same():
    assert clean_text(r"See \href{https://a.org}") == (
        r"See \href{https://a.org}",
        False,
    )


@pytest.mark.parametrize(
    ("original", "converted"),
    [
        (r"\emph{Three} words left of six", "three words left"),
        (r"\href{https://a.org/long-name}{Two} words", "Two (https://a.org/long-name)"),
    ],
)
def test_text_stays_the_same_if_content_gets_lost(monkeypatch, original, converted):
    monkeypatch.setattr(cleaning, "convert", lambda text: converted)

    assert clean_text(original) == (original, False)


@pytest.mark.parametrize(
    ("line", "names"),
    [
        (
            r"Wolfram H\"opken, Matthias Fuchs and Maria Lexhagen",
            ["Wolfram Höpken", "Matthias Fuchs", "Maria Lexhagen"],
        ),
        (
            "Rajan M. Lukose (1), Lada A. Adamic (1 and 2) ((1) HP Labs, (2) PARC)",
            ["Rajan M. Lukose", "Lada A. Adamic"],
        ),
        (
            "German Rigau & Mariona Taule; Eneko Agirre",
            ["German Rigau", "Mariona Taule", "Eneko Agirre"],
        ),
        (
            "Andrei Mikheev (HCRC, Edinburgh University) Steven Finch (Thomson Labs)",
            ["Andrei Mikheev", "Steven Finch"],
        ),
        ("Ann Lee (MIT) Bo Chen (CMU)", ["Ann Lee", "Bo Chen"]),
        (
            "Gyorgy Fazekas, Geraint A.~Wiggins",
            ["Gyorgy Fazekas", "Geraint A. Wiggins"],
        ),
        ("Shyong (Tony) K. Lam, David M Pennock", ["Shyong K. Lam", "David M Pennock"]),
        ("Aleph Alpha: Moritz Althaus", ["Aleph Alpha", "Moritz Althaus"]),
        ("Ann Lee, Aleph Alpha: Bo Chen", ["Ann Lee", "Aleph Alpha", "Bo Chen"]),
        (
            "Network for Regional Language and Artificial Intelligence: Hans Boas and "
            "Magnus Breder Birkenes",
            [
                "Network for Regional Language and Artificial Intelligence",
                "Hans Boas",
                "Magnus Breder Birkenes",
            ],
        ),
        (
            "Leandro von Werra, Alexandra Birch",
            ["Leandro von Werra", "Alexandra Birch"],
        ),
    ],
)
def test_author_lines_become_lists(line, names):
    assert split_authors(line) == names
