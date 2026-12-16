# Heavy-Ion Physics Hub

A static, auto-updating website that aggregates heavy-ion physics papers daily from
**arXiv** and **INSPIRE-HEP**. It classifies each paper as Theory / Experiment /
Phenomenology / Review, **links theory papers to the experimental measurements they
describe (and vice versa)**, and includes a "Start Here" learning path for newcomers.

- No server and no build step: plain HTML/CSS/JS plus JSON data files.
- The Python pipeline uses only the standard library (Python ≥ 3.10).
- A GitHub Action fetches new papers Tuesday–Saturday at 02:30 UTC and deploys to GitHub Pages.

---

## Project layout

```
index.html                  page shell (Feed, Paper, Start Here, About views + footer)
css/style.css               all styling; colours are CSS variables at the top
js/app.js                   all front-end logic (filters, cards, links drawer, guide)
data/
  store/<year>.json         full paper records, one file per year (generated; master copy)
  index/<year>.json         light records per year that the site loads at start-up (generated)
  meta.json                 filter definitions, counts, year list, timestamps (generated)
  references.json           INSPIRE reference lists, used for linking (generated, not deployed)
  starter_guide.json        "Start Here" content (EDIT BY HAND)
scripts/
  fetch_papers.py           entry point: --daily / --backfill / --relink-only / --test
  validate_data.py          sanity checks (+ --check-links to verify guide arXiv IDs/DOIs)
  hic/
    config.py               <<< ALL SETTINGS: search terms, tags, facilities, linking weights
    arxiv_api.py            arXiv Atom API client/parser
    inspire_api.py          INSPIRE-HEP REST client/parser
    tagging.py              relevance filter, feature extraction, classification
    linking.py              Theory <-> Experiment linking engine
    records.py              paper schema + merge logic
    bibtex.py               BibTeX generation
    store.py                JSON read/write + meta.json
    net.py                  rate-limited HTTP client with local cache
.github/workflows/daily_update.yml   schedule, commit, deploy
```

---

## Run locally

```bash
python3 scripts/fetch_papers.py --test        # small cached fetch (development)
python3 -m http.server 8000                   # then open http://localhost:8000
```

The site must be served over HTTP. Opening `index.html` directly (`file://`) blocks the data loading.

### Pipeline modes

| Command | What it does |
|---|---|
| `fetch_papers.py` / `--daily` | arXiv submissions from the last 5 days, plus INSPIRE recent records. Merges into `data/` (never deletes). Also re-checks up to 150 unpublished papers for new DOIs/journal refs. |
| `--backfill` | Milestone papers, **every** matching arXiv paper of the last 20 years, and the 100 most-cited heavy-ion papers per year from INSPIRE, all enriched with DOI/journal/citations. ~17k papers; takes about an hour. |
| `--backfill --years 2000-2005` | Backfill only those years (e.g. to extend the archive further back). |
| `--research` | Harvests only `RESEARCH_QUERIES` (causality / stability / MHD theory, also from `gr-qc`, `hep-th`, `astro-ph.HE`, …) over the backfill years. Takes about 10 minutes. The daily run and `--backfill` include these queries automatically. |
| `--relink-only` | **No network.** Re-tags, re-classifies and re-links stored papers. Run this after editing `config.py`. |
| `--prune` | Also delete stored papers that no longer pass the relevance filter. |
| `--test` | Smaller batch sizes (combine with `--daily` or `--backfill`). |
| `--no-cache` | Skip the local response cache in `.cache/` (CI uses this). |

API etiquette is enforced in `net.py`: ≥ 3.5 s between arXiv requests, ≥ 1 s between INSPIRE
requests, retries with back-off on 429/5xx, and responses cached for 20 h during development.

---

## Deploy to GitHub Pages (one time)

1. Create a GitHub repository and push this folder:
   ```bash
   git init && git add . && git commit -m "Initial commit"
   git branch -M main
   git remote add origin https://github.com/Krishanu643/Heavy-Ion-Hub.git
   git push -u origin main
   ```
2. In the repo, go to **Settings → Pages → Source: GitHub Actions**.
3. Go to **Settings → Actions → General → Workflow permissions: Read and write**.
4. In the **Actions** tab, open **Daily update & deploy** and click **Run workflow** (mode `daily`).

After that the site updates itself. Pushing code changes also redeploys.
Manual modes in *Run workflow*: `daily`, `backfill`, `relink` (after config edits) and `deploy-only`.

---

## How to update things later

| I want to… | Edit | Then |
|---|---|---|
| Catch more or fewer papers | `ARXIV_SEARCH_PHRASES`, `RELEVANCE_PATTERNS`, `RELEVANCE_THRESHOLD` in `scripts/hic/config.py` | `fetch_papers.py --relink-only --prune` (re-filters stored data) |
| Add an experiment (e.g. ePIC, MPD) | `EXPERIMENTS` (+ `EXPERIMENT_FILTERS` to show a button) | `--relink-only` |
| Add a facility filter button | `FACILITIES` | `--relink-only` (the button appears automatically) |
| Add or rename a subfield tag | `SUBFIELDS` | `--relink-only` |
| Teach the linker a new observable | `OBSERVABLES` (label + regex) | `--relink-only` |
| Make links stricter or looser | `LINKING` (`min_score`, weights, `max_links`) | `--relink-only` |
| Change the "relevance to my research" bar | `RESEARCH_TOPICS` (topic regexes + weights, `core` flag), `RESEARCH` (`scale`, `cap_without_core`, label), `RESEARCH_AUTHORS` in `config.py`; bar colours/levels in `CONFIG.research` (`js/app.js`) and `--rel-*` in `css/style.css` | `--relink-only` |
| Collect more papers on my research topics | `RESEARCH_QUERIES` (categories + phrase groups) and `RESEARCH["keep_threshold"]` | `fetch_papers.py --research` |
| Change Theory/Experiment rules | `EXPERIMENTAL_CATEGORIES`, `REVIEW_PATTERN`, … in `config.py`; logic in `tagging.classify` | `--relink-only` |
| Add a landmark paper | `MILESTONE_ARXIV_IDS` | `--backfill --years <its year>` |
| Cover more years | `BACKFILL["years"]` in `config.py` (default: last 20 years) | `--backfill --years 2000-2005` |
| Edit the learning path, reviews, textbooks, software | `data/starter_guide.json` | `validate_data.py --check-links` |
| Change the update schedule | `cron:` line in `.github/workflows/daily_update.yml` | commit |
| Change colours or layout | CSS variables at the top of `css/style.css` | refresh |
| Change page size, "NEW" badge rules, type buttons | `CONFIG` at the top of `js/app.js` | refresh |
| Show a new paper field on cards | add it in `records.py` / `tagging.tag`, render it in `cardHTML()` in `js/app.js` | `--relink-only` |

Always finish with `python3 scripts/validate_data.py`. CI runs it too and refuses to deploy broken data.

---

## How classification and linking work

**Classification** (`tagging.classify`, first matching rule wins):
1. **Review**: INSPIRE document type review/lectures/book, review words in the title, or a review journal.
2. **Experiment**: authored by a collaboration, primary category `nucl-ex`/`hep-ex`, or a large author list.
3. **Theory**: primary category `nucl-th`/`hep-th` (also `hep-ph` without explicit data comparison).
4. **Phenomenology**: `hep-ph` papers whose abstract explicitly compares to data.

**Linking** (`linking.py`): each paper gets feature sets: observables, collision systems,
beam energies, experiments and subfields. Every theory-like/experiment pair that shares an
observable, or where one cites the other on INSPIRE, is scored:

```
score = 3·#observables + 2·#systems + 2·#energies (with a shared system)
      + 1.5·[theory mentions the experiment] + 0.5·#subfields
      + 6·[one cites the other] + 4·5·Jaccard(reference lists)
```

The top 6 counterparts with score ≥ 6 are stored in `related_papers`, with human-readable
`reasons` that the website shows in the "Linked papers" drawer.

**Relevance to my research** (`tagging.research_relevance`): each topic in `RESEARCH_TOPICS`
adds `weight × 2` if it matches the title, or `weight × 1` if it matches the abstract. Then

```
percent = 100 · (1 − exp(−raw / RESEARCH["scale"]))      # capped at 35 % if no "core" topic (hydro/MHD) matched
```

The website shows this as a bar on every card, with filters for ≥ 25/50/75 % and a
"Most relevant" sort. Hovering over a bar lists the matched topics. Papers from `RESEARCH_QUERIES`
that are not about heavy ions are kept only if they score at least `RESEARCH["keep_threshold"]`.

---

## How the data is stored and loaded

The archive is split by submission year so it can grow without one huge file.
- `data/store/<year>.json` holds full records. It's the pipeline's master copy, and the site fetches a year's file only when someone opens an abstract, copies BibTeX or opens the links drawer.
- `data/index/<year>.json` holds slim records (no abstract or BibTeX). The site loads the two newest years first, renders immediately, then streams the older years in the background ("loading archive 5/21 years…").
- Which fields go into the index is set by `INDEX_FIELDS` in `scripts/hic/store.py`.

Every shard has one paper per line, so the daily git commits stay small.

## Data schema (one entry in `data/store/<year>.json`)

```jsonc
{
  "id": "1701.06657",              // arXiv ID, or "inspire:<recid>" if no arXiv
  "title": "...", "authors": ["..."], "author_count": 347,
  "collaborations": ["STAR"], "abstract": "...",
  "submitted": "2017-01-23", "primary_category": "nucl-ex", "categories": [...],
  "doi": "10.1038/nature23004", "journal_ref": "Nature 548 (2017) 62",
  "inspire_id": "1510474", "texkey": "STAR:2017ckg", "citation_count": 1172,
  "urls": { "abs": "...", "pdf": "...", "doi": "...", "inspire": "...", "bibtex": "..." },
  "bibtex": "@article{...}",
  "type": "experiment", "type_reason": "authored by STAR collaboration",
  "experiments": ["STAR"], "facilities": ["RHIC"], "subfields": ["hydro", "spin"],
  "observables": ["lambda_pol", "spin_align"], "systems": [], "energies": [],
  "related_papers": [{ "id": "...", "score": 15.4, "reasons": ["..."] }],
  "research": 72, "research_topics": ["mhd", "causality", "rel_hydro"],   // relevance-to-my-research bar
  "milestone": true, "first_seen": "2026-12-11", "doi_checked": "2026-12-11"
}
```

---

## Acknowledgements

Thank you to arXiv for use of its open access interoperability.
Metadata is also provided by [INSPIRE-HEP](https://inspirehep.net) under CC0.
