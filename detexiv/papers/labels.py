"""Find out where a paper was accepted or published, and where its code and data are.

Authors tell arXiv in their own words, such as "8 pages. Accepted at SIGIR 2026. Code:
https://github.com/...". These rules find the words that matter. Nobody has checked what
they say, so the site shows them as they are.
"""

import re

from .cleaning import ADDRESS

# A dot after these does not end a statement, and neither does one after an initial.
ABBREVIATIONS = set(
    """
    Proc Procs Conf Int Intl Symp Trans Jour Lett Rev Bull Ann Annu Adv Arch Mag Ser
    Vol Vols No Nos Nr Iss pp pg ed eds Ed Eds Ch Sec Sect Fig Figs Eq al vs etc ca cf
    Acad Amer Am Anal Appl Artif Assoc Astron Astrophys Biol Bioinf Chem Cogn Combin
    Comm Commun Comp Comput Electron Eng Eur Found Geom Hum Inf Inform Intell Knowl Lang
    Learn Lect Linguist Mach Manag Math Mech Med Mod Mon Nat Natl Neurosci Not Nucl Oper
    Optim Phil Philos Phys Probab Process Psychol Res Retr Roy Sci Sel Soc Softw Spec
    Stat Statist Surv Syst Tech Technol Theor Theoret Top Univ Dept Inst Inter
    St Dr Prof Mr Mrs Ms
    Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec
    """.split()
)
BREAK = re.compile(
    r"[.!?]\s+(?=[^a-z\s]|v\d|arXiv)|\s*[;|•]\s*|\s+[-–—]+\s+(?!\d{4}\b)"
)

# Words that lead to an address: "Project page and code: https://..."
ADDRESS_WITH_WORDS = re.compile(
    rf"""
    (?: \b (?: code | codes | data | datasets? | models? | demos? | videos? | github
             | repository | project | pages? | website | webpage | homepage | link
             | details | more | available | released | and | is | are | at | on | here
             | see | our | the ) \b [\s:,/&-]* )*
    {ADDRESS.pattern}
    """,
    re.IGNORECASE | re.VERBOSE,
)

ACCEPTED = re.compile(
    r"""
    \b (?: accepted
         | (?:to|will|shall) \s+ (?:also\s+|soon\s+)? appear
         | (?:in\s+press | (?<!is\s)forthcoming) (?= \s+ (?:in|at|with) | \W* $ )
         | camera[-\s]?ready ) \b
    """,
    re.IGNORECASE | re.VERBOSE,
)
PUBLISHED = re.compile(
    r"""
    \b (?: published \s+ (?:in|at|by|as|online)
         | published \s+ version | version \s+ published
         | proceedings \s+ (?:of|for) | proc\. \s+ of
         | presented \s+ (?:at|in|to) ) \b
      | \b (?: appear(?:s|ed) \s+ (?:in|at)
           | (?:paper|poster|talk|tutorial) \s+ (?:at|from|for) ) \s+ (?:the\s+|an?\s+)?
        (?! (?:app|fig|sec|table|eq|chapter|v\d) ) (?-i:[A-Z\d“"])
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Many statements are only a name, such as "NeurIPS 2026 (Oral)" or "4th Workshop on
# Parsing". It has to come first, because other statements mention venues too.
YEAR = r"(?:19[89]|20[0-4])\d"
# What can stand around the capital letters of a name, such as "SlavNLP-2025"
SMALL = r"(?:[^\WA-Z]|[&/@+-])*"
NAMED = re.compile(
    rf"""
    (?: (?: [A-Z\d“"‘'(] [^\s,;:]*
          | in | at | @ | on | of | for | the | an? | and | & | to | as | with
          | main | long | short | full | regular | poster | oral | demo | student
          | paper | version | track | session | workshop | conference | proceedings )
        [:,]? \s+ ){{0,14}}
    (?:
        \(? (?!COVID|PhD|MSc) (?: {SMALL} [A-Z] {SMALL} [A-Z] [\w&/@+-]* (?<!\d)
                                | (?i:interspeech|coling|emnlp|naacl|sigir) ) \)?
        (?: (?:\s+\(?[A-Z][a-z]+\)?|:?\s+\(?(?i:findings)\)?){{0,3}} ,? \s* {YEAR}
          | \s? ['’-] (?:\d\d|{YEAR}) | (?<=[A-Z]{{3}}) \d\d ) \b
      | {YEAR} \s+ [A-Z]{{2}} .* (?:Findings|Workshop|Conference|Proceedings)
      | Findings \s+ of \s+ [A-Z]
      | (?i: conference | workshop | symposium | congress | colloquium | journal
           | transactions | letters | magazine | proceedings | proc\. | lecture\s+notes
           | annual\s+meeting )
        (?! \s+ (?:version|paper|format|style) ) (?= .* (?: \d | \b (?:of|on) \b ) )
    )
    """,
    re.VERBOSE,
)

# Everything in a statement counts, so this also covers "submitted and rejected". Only
# an acceptance is stronger: "submitted to and accepted by".
OPEN = re.compile(
    r"""
    \b (?: (?:re)?submi\w+
         | under \s+ (?:[\w-]+\s+){0,2} (?:peer-)? (?:review|consideration|revision)
         | in \s+ (?:peer\s+)? (?-i:review) (?!\s+of) | in \s+ preparation
         | prepared \s+ for | intended \s+ for ) \b
    """,
    re.IGNORECASE | re.VERBOSE,
)
REJECTED = re.compile(
    r"""
    \b (?: reject\w* | withdr\w+
         | (?:not|never) \s+ (?:\w+\s+)? (?:accepted|published|appear)
         | (?:if|until|once|when|upon) \s+ (?:\w+\s+){0,3} (?:accepted|published) ) \b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# The length and the format of a paper, which many authors write next to the venue
DETAIL = re.compile(
    r"""
      \b (?: \d* \s* (?:pages?|pp|pgs?|p) | (?:figure|fig|table|reference|column|word)s?
           | appendi\w+ | supplement\w* | pdf | dvi | kb | mb ) \b
    | tex\b | latex | \.(?:sty|cls|bst|bib|e?ps|tar|gz) \b | postscript | uuencoded
    | compressed | zipped
    """,
    re.IGNORECASE | re.VERBOSE,
)

# These DOIs do not mean a publication. They belong to archives, such as arXiv, Zenodo,
# SSRN, bioRxiv, figshare, and OSF, or are part of a template for papers. In front of a
# letter, 10.1101 belongs to journals.
OTHER_DOI = re.compile(
    r"""
      10\.(?: 48550 | 5281 | 2139 | 1101(?=/\d) | 64898 | 6084 | 17605 | 312[1-3]\d
           | 21203 | 20944 | 26434 | 36227 | 13140 )/
    | 10\.\d+/(?: 0{7} | n{7} | x{7} )\.
    """,
    re.IGNORECASE | re.VERBOSE,
)

# On these sites, people share code, models, and data. The DOIs are from Zenodo,
# figshare, and OSF.
SHARING_SITE = r"""
    (?: [\w-]+\. )*
    (?: github\.com | gitlab\.[\w.-]+ | bitbucket\.org | codeberg\.org | pypi\.org
      | sourceforge\.net | huggingface\.co (?!/papers) | kaggle\.com | 4open\.science
      | zenodo\.org | osf\.io | figshare\.com | doi\.org/10\.(?:5281|6084|17605) )/
"""
LINK = re.compile(
    rf"""
    (?: (?: https?:// )? \b (?P<shares> {SHARING_SITE} ) | https?://(?=\w) | www\. )
    (?: (?!https?://) [^\s\\{{}}$<>"”] )+
    """,
    re.IGNORECASE | re.VERBOSE,
)
# At other addresses, there is only code or data if the words before them say so.
CODE_OR_DATA = re.compile(
    r"""
    \b (?: codes? | codebase | software | implementation | toolkit | open[-\s]source
         | data | datasets? | corpus | corpora | benchmark
         | models | weights | checkpoints ) \b
    [^.;]{0,80} $
    """,
    re.IGNORECASE | re.VERBOSE,
)


def find_venue(comments, journal_ref="", dois=""):
    """Return the words that say where a paper was accepted or published.

    They are empty if nothing says so.
    """
    if journal_ref:
        return journal_ref
    text = ADDRESS_WITH_WORDS.sub(" ; ", comments)
    statements = [trim(statement) for statement in split(text)]
    found = [
        statement
        for says_so in (is_accepted, is_published, is_name)
        for statement in statements
        if says_so(statement)
    ]
    found += [f"DOI {doi}" for doi in dois.split() if not OTHER_DOI.match(doi)]
    # Some only say "Author accepted manuscript", and something else names the venue.
    return max(found, key=has_name, default="")


def find_links(text):
    """Return the web addresses of code and data, each after a short name for it."""
    links = {}
    for match in LINK.finditer(text):
        if match["shares"] or CODE_OR_DATA.search(text, 0, match.start()):
            address = match[0].rstrip(".,;:!?'’)]*")
            name = re.sub(r"^(https?://)?(www\.)?|/$", "", address)
            links[name] = address if "://" in address else f"https://{address}"
    return [*links.items()]


def is_accepted(statement):
    return ACCEPTED.search(statement) and not REJECTED.search(statement)


def is_published(statement):
    return PUBLISHED.search(statement) and not is_open(statement)


def is_name(statement):
    return NAMED.match(statement) and not is_open(statement)


def is_open(statement):
    return OPEN.search(statement) or REJECTED.search(statement)


def has_name(statement):
    pattern = rf"[A-Z]\w*[A-Z]|\b(?:in|at|by|for|to|of)\b.*[A-Z]|{YEAR}"
    return bool(re.search(pattern, statement))


def split(text):
    """Split comments into statements."""
    start = 0
    for match in BREAK.finditer(text):
        word = re.search(r"\w*$", text[start : match.start()])[0]
        if match[0][0] == "." and (word in ABBREVIATIONS or len(word) == 1):
            continue
        yield text[start : match.start()]
        start = match.end()
    yield text[start:]


def trim(statement):
    """Remove the length of the paper and similar details from both ends."""
    parts = re.split(r",\s*(?![^()]*\))", statement)
    while parts and is_detail(parts[0]):
        parts.pop(0)
    while parts and is_detail(parts[-1]):
        parts.pop()
    return ", ".join(parts).strip(" .,:&*(")


def is_detail(part):
    if re.fullmatch(r"\W*\d{,3}\W*", part):  # but not a year
        return True
    about_venue = ACCEPTED.search(part) or PUBLISHED.search(part) or NAMED.match(part)
    return DETAIL.search(part) and not about_venue
