<h1 align="center">Detexiv</h1>

<p align="center">
  <i>Track down the right paper.</i>
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Made with Python" src="https://img.shields.io/badge/Made%20with-Python-purple"></a>
  <a href="LICENSE"><img alt="License Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-green"></a>
</p>

Detexiv is an open-source search engine for research papers that everyone can run. Choose the categories of [arXiv](https://arxiv.org) that you care about. Detexiv collects their papers, keeps them up to date, and shows the evidence for every result.

> [!NOTE]
> Detexiv is in early development. There is no release and no public site yet.

## Features

Planned for the first release:

- **Self-hosting** with Docker Compose, without accounts or API keys
- **Any arXiv category:** information retrieval (cs.IR) and natural language processing (cs.CL) are only the default
- **Keyword search** over titles, abstracts, and authors, with quotes for exact phrases
- **Evidence for every result:** a matching passage, the words of the query that the paper contains, and those that are missing
- **Filters** by category and year, with results sorted by relevance or by newest
- **Automatic updates** that make new papers searchable within a day of arXiv publishing their metadata
- **Direct lookup** by arXiv ID or link

## Acknowledgements

Paper metadata comes from arXiv, which offers it under CC0 1.0. Detexiv does not host papers and links to arXiv instead.

Thank you to arXiv for use of its open access interoperability. This service was not reviewed or approved by, nor does it necessarily express or reflect the policies or opinions of, arXiv.
