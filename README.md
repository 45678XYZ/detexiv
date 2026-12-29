<h1 align="center">Detexiv</h1>

<p align="center">
  <i>Track down the right paper.</i>
</p>

<p align="center">
  <a href="https://github.com/45678XYZ/detexiv/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/45678XYZ/detexiv?include_prereleases"></a>
  <a href="https://www.python.org/"><img alt="Made with Python" src="https://img.shields.io/badge/Made%20with-Python-purple"></a>
  <a href="LICENSE"><img alt="License Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-green"></a>
</p>

Detexiv is an open-source search engine for research papers that everyone can run. Choose the categories of [arXiv](https://arxiv.org) that you care about. Detexiv collects their papers, keeps them up to date, and shows the evidence for every result.

> [!NOTE]
> Detexiv is in early development. The current release is for testing, and later ones may need a new installation.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/search-dark.png">
    <img alt="The results for the question “verify scientific claims with evidence from papers”. Each paper has its venue, a link to its code or data, a matching passage, the words that it contains, those that are missing, and its place by meaning and by words." src="docs/images/search-light.png" width="800">
  </picture>
</p>

## Features

- **Self-hosting** with Docker Compose, without accounts or API keys
- **Any arXiv category:** information retrieval (cs.IR) and natural language processing (cs.CL) are only the default
- **Keyword search** over titles, abstracts, and authors, with quotes for exact phrases. If you enter the whole name of an author, their papers come first.
- **Search by meaning**, so that questions in English also find papers that use other words. A small language model does this on your own computer, which needs no graphics card.
- **Questions in Chinese:** Detexiv translates them into English, and shows the translation so that you can correct it. Without any setup, it knows many research terms. For whole sentences, you can add a translation model.
- **Evidence for every result:** a matching passage, the words of the query that the paper contains, those that are missing, and how far up the paper is by words and by meaning
- **Labels:** where a paper was accepted or published, in the words of its authors, and links to its code and data
- **Filters** by category, year, and label, with results sorted by relevance or by newest
- **Similar papers** on the page of each paper, so that one good paper leads to others
- **Automatic updates** that make new papers searchable within a day of arXiv publishing their metadata
- **Direct lookup** by arXiv ID or link
- **Measured quality:** a page shows how well the search does on the 597 questions of the benchmark [LitSearch](https://arxiv.org/abs/2407.18940) and on 144 paper titles in Chinese, and for which ones it misses papers

## Installation

You need [Docker](https://docs.docker.com/get-started/get-docker/) 25 or newer, 2 GB of free memory, and 10 GB of disk space. On Windows, run the commands in [WSL](https://learn.microsoft.com/windows/wsl/install).

1. Download the file `compose.yaml` to a new folder, and create the file `.env` with your settings and two random secrets:

   ```sh
   mkdir detexiv
   cd detexiv
   curl --fail --remote-name https://raw.githubusercontent.com/45678XYZ/detexiv/main/compose.yaml
   cat > .env <<EOF
   ARXIV_CATEGORIES=cs.IR,cs.CL
   DJANGO_SECRET_KEY=$(openssl rand -hex 32)
   POSTGRES_PASSWORD=$(openssl rand -hex 32)
   EOF
   ```

2. Open `.env`, and choose your [categories](https://arxiv.org/category_taxonomy).

3. Start Detexiv:

   ```sh
   docker compose up --detach --wait
   ```

4. Open <http://localhost>. Detexiv is now collecting papers, about 12,000 per minute. Each category is searchable as soon as it is complete. After that, Detexiv prepares the search by meaning, starting with the newest papers. This can take hours. Until then, it mostly searches by words. To see the progress:

   ```sh
   docker compose logs --follow updates
   ```

   After that, Detexiv looks for new papers twice a day. The home page shows when it last got them. If that was more than a day ago, the same command tells you why.

### Settings

After a change in `.env`, run `docker compose up --detach --wait` again.

| Setting | Default | Meaning |
|---|---|---|
| `ARXIV_CATEGORIES` | `cs.IR,cs.CL` | The arXiv categories to collect, separated by commas |
| `SITE_DOMAIN` | None | The domain name of a public site, such as `papers.example.org`. Detexiv then gets a certificate for HTTPS by itself. This needs ports 80 and 443. |
| `HTTP_PORT`, `HTTPS_PORT` | `80`, `443` | Other ports, if another program already uses these. With `127.0.0.1:8080`, only programs on the same computer can open the site. |
| `COMPOSE_PROFILES` | None | With `translator`, a translation model runs on your computer, so that people can ask whole questions in Chinese. It needs 1.5 GB more memory and 3 GB more disk space. If you remove this setting later, also run `docker compose rm --stop translator`. |
| `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD` | None | Random secrets. The database keeps its first password, so do not change this one later. |

### Updates

Read the [release notes](https://github.com/45678XYZ/detexiv/releases) first. Then run this in the same folder. Papers and settings stay.

```sh
curl --fail --remote-name https://raw.githubusercontent.com/45678XYZ/detexiv/main/compose.yaml
docker compose up --detach --wait
```

If the new version does not start, go back to the one before. Run the same commands, but write its number instead of `main`, such as `v0.1.0`.

To remove Detexiv with all its data, run `docker compose --profile translator down --volumes`.

## Acknowledgements

Paper metadata comes from arXiv, which offers it under CC0 1.0. Detexiv does not host papers and links to arXiv instead.

Search by meaning uses the model [mdbr-leaf-ir](https://huggingface.co/MongoDB/mdbr-leaf-ir) by MongoDB Research, which is available under the Apache License 2.0.

Questions in Chinese are translated with [OpenCC](https://github.com/BYVoid/OpenCC), which is available under the Apache License 2.0. The translation model that you can add is [Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) by Tencent, under the same license. It runs in [llama.cpp](https://github.com/ggml-org/llama.cpp), which is available under the MIT License.

The questions and scores on the page about search quality are based on [LitSearch](https://github.com/princeton-nlp/LitSearch), which is available under the [Open Data Commons Attribution License](https://opendatacommons.org/licenses/by/1-0/). The paper titles in Chinese come from the [ACL Anthology](https://aclanthology.org) and are available under the [Creative Commons Attribution License](https://creativecommons.org/licenses/by/4.0/).

Thank you to arXiv for use of its open access interoperability. This service was not reviewed or approved by, nor does it necessarily express or reflect the policies or opinions of, arXiv.
