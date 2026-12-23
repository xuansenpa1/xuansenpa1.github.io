
<h1 align="center">
AcadHomepage
</h1>

<div align="center">

[![](https://img.shields.io/github/stars/RayeRen/acad-homepage.github.io)](https://github.com/RayeRen/acad-homepage.github.io)
[![](https://img.shields.io/github/forks/RayeRen/acad-homepage.github.io)](https://github.com/RayeRen/acad-homepage.github.io)
[![](https://img.shields.io/github/issues/RayeRen/acad-homepage.github.io)](https://github.com/RayeRen/acad-homepage.github.io)
[![](https://img.shields.io/github/license/RayeRen/acad-homepage.github.io)](https://github.com/RayeRen/acad-homepage.github.io/blob/main/LICENSE)  | [中文文档](./docs/README-zh.md) 
</div>

<p align="center">A Modern and Responsive Academic Personal Homepage</p>

<p align="center">
    <br>
    <img src="docs/screenshot.png" width="100%"/>
    <br>
</p>

Some examples:
- [Demo Page](https://rayeren.github.io/acad-homepage.github.io/)
- [Personal Homepage of the author](https://rayeren.github.io/)

## Key Features
- **Curated publication and news layout**: publication and news entries keep their hand-written homepage formatting without per-paper citation suffixes.
- **Support Google analytics**: you can trace the traffics of your homepage by easy configuration.
- **Responsive**: this homepage automatically adjust for different screen sizes and viewports.
- **Beautiful and Simple Design**: this homepage is beautiful and simple, which is very suitable for academic personal homepage.
- **SEO**: search Engine Optimization (SEO) helps search engines find the information you publish on your homepage easily, then rank it against similar websites.

## Quick Start

1. Fork this REPO and rename to `USERNAME.github.io`, where `USERNAME` is your github USERNAME.
1. **Sync Google Scholar Data** runs daily at 03:37 UTC (11:37 Hong Kong) and via Actions → Run workflow. It is configured for this profile and branch-based Pages on main. Forks must change PROFILE, AUTHOR, the exclusion list, site.author.name and the seed catalog before enabling it.
    - News and Publications are rendered from `_data/papers.json`. Keep complete authors in byline order, the arXiv ID, and an optional GitHub code URL. For a confirmed venue set both `venue` (e.g. `Findings of EMNLP, 2026`) and `accepted` (YYYY-MM). Run `python google_scholar_crawler/main.py --sort-only` after manual edits. News lists accepted papers before preprints, newest first within each group; publications sort by first authorship, acceptance, byline rank, then recency.
    - Each live run checks the public Scholar profile and independently searches the latest 50 arXiv CS results for the full name. Both paths require one exact Yuxuan Liu and at least three distinct, exact coauthor names from owner-confirmed papers. Automatic additions (`auto_added: true`) never expand that trusted set. The sync never deletes existing papers or downgrades acceptances; explicit acceptance dates default to the month first observed.
    - Review held IDs under Actions → Sync Google Scholar Data → run summary. To confirm a paper with fewer known collaborators, use Run workflow on main → `approve_arxiv` with one unversioned numeric ID. The same input on an automatically added paper confirms its collaborators for future runs. Ambiguous names, conflicting records and non-arXiv works need manual review. No action means no approval.
    - Google may refuse automated traffic. On 403, 429 or verification, the job preserves Scholar stats and continues arXiv discovery and acceptance checks. If both sources fail it stops without publishing. Scholar-only statistics cannot be inferred from arXiv. Install `google_scholar_crawler/requirements.txt` with Python 3.12 for local sync. To import a complete saved public profile run `python google_scholar_crawler/main.py --snapshot /path/to/profile.html`. Review and push only the changed catalog. Never commit HTML or session data.
1. Generate favicon using [favicon-generator](https://redketchup.io/favicon-generator) and download all generated files to `REPO/images`.
1. Modify the configuration of your homepage `_config.yml`:
    1. `title`: the title of your homepage
    1. `description`: the description of your homepage
    1. `repository`: USER_NAME/REPO_NAME  
    1. `google_analytics_id` (optional): google analytics ID
    1. SEO Related keys (optional): get these keys from search engine consoles (e.g. Google, Bing and Baidu) and paste here.
    1. `author`: the author information of this homepage, including some other websites, emails, city and univeristy.
    1. More configuration details are described in the comments.
1. Add your homepage content in `_pages/about.md`.
    1. You can use html+markdown syntax just same as jekyll.
1. Your page will be published at `https://USERNAME.github.io`.

## Debug Locally

1. Clone your REPO to local using `git clone`.
1. Install Jekyll building environment, including `Ruby`, `RubyGems`, `GCC` and `Make` following [the installation guide](https://jekyllrb.com/docs/installation/#requirements).
1. Run `bash run_server.sh` to start Jekyll livereload server.
1. Open http://127.0.0.1:4000 in your browser.
1. If you change the source code of the website, the livereload server will automatically refresh.
1. When you finish the modification of your homepage, `commit` your changings and `push` to your remote REPO using `git` command.

# Acknowledges

- AcadHomepage incorporates Font Awesome, which is distributed under the terms of the SIL OFL 1.1 and MIT License.
- AcadHomepage is influenced by the github repo [mmistakes/minimal-mistakes](https://github.com/mmistakes/minimal-mistakes), which is distributed under the MIT License.
- AcadHomepage is influenced by the github repo [academicpages/academicpages.github.io](https://github.com/academicpages/academicpages.github.io), which is distributed under the MIT License.
