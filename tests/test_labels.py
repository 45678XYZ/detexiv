"""Most examples come from real arXiv records."""

import re
import time

import pytest

from detexiv.papers.labels import find_links, find_venue


@pytest.mark.parametrize(
    "marked",
    [
        # Accepted
        "8 pages, «accepted to AAAI 2018»",
        "«AAAI 2027 camera-ready»",
        "«Phys. Rev. D (in press)»",
        "gzipped, uuencoded Postscript file, «to appear in ACL'96»",
        "9 pages, «submitted and accepted in Damor2012 conference»: www.uninova.pt/a",
        # Published or presented
        "9+1 pages, «published at COLING 2016»",
        "«7 pages in Proc. of COLING2005»",
        "«This paper appeared in the 1994 International NLG workshop»",
        "«Poster at the NAACL 2021 Visually Grounded Interaction Workshop». 4 pages",
        # Only a name
        "11 pages, «in SIGMOD 2010»",
        "«NeurIPS 2026 (Oral)», 30 pages, 21 figures",
        "«WWW'21 Demo»",
        "«WSDM'2024 Oral»",
        "«ACL2021»; 9 pages",
        "5 pages, «interspeech 2017»",
        "«ACL-IJCNLP Demo Track 2021»",
        "«Findings of ACL - 2021», 9 pages",
        "«Findings of emnlp 2023»",
        "24 pages, 12 figures, «ACL findings 2023»",
        "«EMNLP: Findings 2023»",
        "«2023 EMNLP Findings»",
        "«BlackboxNLP @ EMNLP 2023»",
        "«2nd Workshop on Social Media Mining for Health»",
        "«Association for Computational Linguistics (ACL), 2016»",
        "12 figures, «Content-based Multimedia Information Access, RIAO 2000»",
        "6, «ACL 2017»",
        "«International Journal of Computer Applications (0975 - 8887) Volume 15»",
        # Where a statement starts and ends
        "«To appear in Proc. 13th Int. Conf. on Machine Learning, Aug. 1996». See also",
        "«Accepted at IEEE Trans. Pattern Anal. Mach. Intell., 2026». Final version",
        "«To appear in Bock, H. and W. Polasek (eds.) Data Analysis». Final version",
        "«Accepted at WSDM 2027 (Short Paper)». Code: https://github.com/jdding/old",
        "«ICML 2021». Code & data available at https://github.com/michiyasunaga/bifi",
        "15 pages, 3 figures, «CWMT2017». arXiv admin note: text overlap with others",
        # The name of the venue matters most.
        "Author Accepted Manuscript. «Published in IEEE INFOCOM 2026»",
        "Accepted manuscript. «Published in Scientific Reports»",
        "«Presented at NeurIPS 2026». v2: camera-ready version, revised",
        "34 pages, 6 figures, «published version»",
        # Then, an acceptance says most, and a name alone says least.
        "«Accepted for publication at EMNLP». See ACL Anthology for published version",
        "LaTeX (colap.sty for COLING-96); «to appear in Proceedings of COLING-96»",
        "LaTeX (aclap.sty for ACL-96); «Proceedings of ACL-96 Santa Cruz, USA»",
    ],
)
def test_comments_say_where_a_paper_was_published(marked):
    before, venue, after = re.split("[«»]", marked)

    assert find_venue(before + venue + after) == venue


@pytest.mark.parametrize(
    "comments",
    [
        "",
        "12 pages, 7 figures, uses llncs.cls",
        "18 pages, 9 figures. Comments are welcome",
        "Submitted to the 2017 IEEE Speech Recognition Workshop (ASRU 2017)",
        "15 pages, 7 figures, under review as a conference paper at ICLR 2018",
        "ICLR 2026 under double-blind review",
        "Accepted at ACL 2026 but withdrawn by the authors",
        "submitted to 13 conferences in 2006, and strongly rejected by 12 of them",
        "Under consideration in Theory and Practice of Logic Programming (TPLP)",
        "Preprint. The code will be released if the paper is accepted",
        "PhD Thesis, 2017",
        "10 pages, COVID-19 dataset. In December 2020, we added more papers",
        "Corrected an error that appeared in Table 1 of the first version",
        "Data for the workshop: https://sigir.org/sigir2026/workshop",
    ],
)
def test_other_comments_do_not_count_as_publications(comments):
    assert find_venue(comments) == ""


def test_unusual_comments_do_not_take_long():
    start = time.perf_counter()

    find_venue("A" * 1000)

    assert time.perf_counter() - start < 1


def test_journal_reference_comes_before_comments_and_doi():
    doi = "10.1145/3862868.3871080"

    assert find_venue("Accepted at KDD 2027", "KDD '27, 1-9", doi) == "KDD '27, 1-9"
    assert find_venue("Accepted at KDD 2027", "", doi) == "Accepted at KDD 2027"
    assert find_venue("9 pages", "", doi) == "DOI 10.1145/3862868.3871080"
    assert find_venue("Accepted version", "", doi) == "DOI 10.1145/3862868.3871080"
    assert find_venue("accepted to sigir 2027", "", doi) == "accepted to sigir 2027"


@pytest.mark.parametrize(
    "doi",
    [
        "10.48550/arXiv.2510.25401",
        "10.5281/zenodo.25417645",
        "10.31234/osf.io/abcde",
        "10.1101/2020.03.22.20041079",
        "10.64898/2026.12.10.26370174",
        "10.1145/0000000.0000000",
        "10.1145/nnnnnnn.nnnnnnn",
    ],
)
def test_dois_of_archives_and_templates_do_not_count(doi):
    assert find_venue("", "", doi) == ""
    assert find_venue("", "", f"{doi} 10.1002/asi.21062") == "DOI 10.1002/asi.21062"


@pytest.mark.parametrize(
    "doi", ["10.1101/gr.107524.110", "10.1097/00000542-200001000-00001"]
)
def test_similar_dois_of_journals_count(doi):
    assert find_venue("", "", doi) == f"DOI {doi}"


@pytest.mark.parametrize(
    ("text", "address"),
    [
        # Sites for sharing need no explanation.
        ("Project at https://github.com/DeepXiv/sdk", "https://github.com/DeepXiv/sdk"),
        ("(www.github.com/sameearif/UQA).", "https://www.github.com/sameearif/UQA"),
        ("on https: //github.com/a/b.git.", "https://github.com/a/b.git"),
        ("https://github.com/a/bhttps://github.com/a/b.", "https://github.com/a/b"),
        (
            "Posterior chains: https://doi.org/10.5281/zenodo.23349618",
            "https://doi.org/10.5281/zenodo.23349618",
        ),
        (
            "gitlab.clarin-pl.eu/syntactic-tools/combo",
            "https://gitlab.clarin-pl.eu/syntactic-tools/combo",
        ),
        # Other sites do.
        ("Code, data and page: https://a.github.io/b/.", "https://a.github.io/b/"),
        (
            "The code of OSLOM is freely available at http://www.oslom.org",
            "http://www.oslom.org",
        ),
        (
            "implemented in a freely downloadable software (http://a.org/resources),",
            "http://a.org/resources",
        ),
    ],
)
def test_links_lead_to_code_and_data(text, address):
    assert [link for _, link in find_links(text)] == [address]


@pytest.mark.parametrize(
    "text",
    [
        "Project page: https://jackswl.github.io/honeycomb",
        "related work available at http://purl.org/peter.turney/",
        "The code will follow. See https://openreview.net/forum?id=PTf4tPbIbN",
        "Code: github.com, video: https://youtu.be/Gm6T0QaaskU",
        "https://huggingface.co/papers/2612.21959",
        "The code will be available at https://...",
        "We decode at www.example.org",
    ],
)
def test_other_links_do_not_count(text):
    assert find_links(text) == []


def test_every_link_appears_once_and_has_a_short_name():
    text = (
        "Code: https://github.com/a/b, model: https://huggingface.co/a/b/ ; We release "
        "our code at www.github.com/a/b/."
    )

    assert [name for name, _ in find_links(text)] == [
        "github.com/a/b",
        "huggingface.co/a/b",
    ]
