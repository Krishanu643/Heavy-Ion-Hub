"""Read / write the JSON data files.

Layout (sharded by submission year so the archive can grow to tens of thousands
of papers without one giant file):

  data/store/<year>.json   FULL records (abstract, BibTeX, link reasons, ...).
                           The pipeline's master copy; the website loads one of
                           these only when a user opens an abstract/BibTeX/links.
  data/index/<year>.json   LIGHT records (title, authors, tags, links...) that the
                           website loads at start-up for filtering and search.
  data/meta.json           filter definitions, counts, shard list, timestamps.
  data/references.json     INSPIRE reference lists (pipeline only, not deployed).

Each shard is a JSON array with one paper per line, so git diffs stay small.
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import config

log = logging.getLogger("hic.store")

# Fields copied into the light index loaded by the website at start-up.
# (Add a field here if js/app.js needs it for filtering or on the card face.)
INDEX_FIELDS = [
    "id", "arxiv_id", "inspire_id", "title", "authors", "author_count", "collaborations",
    "submitted", "primary_category", "doi", "journal_ref", "citation_count", "type",
    "experiments", "mentioned_experiments", "facilities", "subfields", "systems", "energies",
    "milestone", "first_seen", "research", "research_topics",
]
INDEX_MAX_AUTHORS = 4


def shard_key(p: dict) -> str:
    y = (p.get("submitted") or "")[:4]
    return y if y.isdigit() else "undated"


def _load(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SystemExit(f"Corrupt JSON in {path}: {e}. Fix or delete it before re-running.")
    return default


def load_papers() -> dict[str, dict]:
    papers: dict[str, dict] = {}
    if config.STORE_DIR.exists():
        for f in sorted(config.STORE_DIR.glob("*.json")):
            for p in _load(f, []):
                papers[p["id"]] = p
    if not papers and config.LEGACY_PAPERS_FILE.exists():  # one-time migration from data/papers.json
        log.info("Migrating legacy %s to sharded store", config.LEGACY_PAPERS_FILE)
        for p in _load(config.LEGACY_PAPERS_FILE, {}).get("papers", []):
            papers[p["id"]] = p
    return papers


def load_references() -> dict[str, list[str]]:
    return _load(config.REFERENCES_FILE, {})


def load_meta() -> dict:
    return _load(config.META_FILE, {})


def _write_text(path, text: str) -> bool:
    """Atomic write; returns True if the content changed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)  # atomic: the site never sees a half-written file
    return True


def _lines_json(items: list) -> str:
    body = ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in items)
    return "[\n" + body + "\n]\n"


def light_record(p: dict) -> dict:
    r = {k: p[k] for k in INDEX_FIELDS if p.get(k) not in (None, "", [], False)}
    if r.get("authors"):
        r["authors"] = r["authors"][:INDEX_MAX_AUTHORS]
    r["author_count"] = max(p.get("author_count") or 0, len(p.get("authors") or []))
    rel = p.get("related_papers") or []
    if rel:
        r["related_papers"] = [{"id": x["id"], "score": x["score"], "year": x.get("year")} for x in rel]
    return r


def save(papers: dict[str, dict], refs: dict[str, list[str]], meta: dict) -> None:
    shards: dict[str, list] = defaultdict(list)
    for p in papers.values():
        shards[shard_key(p)].append(p)
    changed = 0
    for key, items in shards.items():
        items.sort(key=lambda p: (p.get("submitted", ""), p["id"]), reverse=True)
        changed += _write_text(config.STORE_DIR / f"{key}.json", _lines_json(items))
        changed += _write_text(config.INDEX_DIR / f"{key}.json", _lines_json([light_record(p) for p in items]))
    # remove shards that became empty (e.g. after --prune)
    for d in (config.STORE_DIR, config.INDEX_DIR):
        for f in d.glob("*.json"):
            if f.stem not in shards:
                f.unlink()
    meta["shards"] = sorted(({"year": k, "count": len(v)} for k, v in shards.items()),
                            key=lambda s: s["year"], reverse=True)
    _write_text(config.REFERENCES_FILE,
                json.dumps({k: v for k, v in sorted(refs.items()) if k in papers}, separators=(",", ":")))
    _write_text(config.META_FILE, json.dumps(meta, ensure_ascii=False, indent=1))
    if config.LEGACY_PAPERS_FILE.exists():
        config.LEGACY_PAPERS_FILE.unlink()
    log.info("Saved %d papers in %d year shards (%d files changed)", len(papers), len(shards), changed)


def build_meta(papers: dict[str, dict], previous: dict, mode: str, stats: dict) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    vals = list(papers.values())
    count = lambda key: Counter(x for p in vals for x in p.get(key, []))
    fac_c, sub_c = count("facilities"), count("subfields")
    exp_c = Counter(x for p in vals for x in set(p.get("experiments", [])) | set(p.get("mentioned_experiments", [])))
    meta = {
        "generated_at": now,
        "last_daily_update": previous.get("last_daily_update"),
        "last_backfill": previous.get("last_backfill"),
        "latest_submission": max((p.get("submitted", "") for p in vals), default=""),
        "oldest_submission": min((p.get("submitted", "") for p in vals if p.get("submitted")), default=""),
        "total_papers": len(vals),
        "counts_by_type": dict(Counter(p["type"] for p in vals)),
        "with_doi": sum(1 for p in vals if p.get("doi")),
        "with_links": sum(1 for p in vals if p.get("related_papers")),
        # Filter definitions: edit config.py, the website picks them up from here.
        "facilities": [{"key": k, "label": v["label"], "count": fac_c.get(k, 0)}
                       for k, v in config.FACILITIES.items()],
        "experiments": [{"key": k, "label": k, "count": exp_c.get(k, 0)} for k in config.EXPERIMENT_FILTERS],
        "subfields": [{"key": k, "label": v["label"], "count": sub_c.get(k, 0)}
                      for k, v in config.SUBFIELDS.items()],
        "observables": {k: v[0] for k, v in config.OBSERVABLES.items()},
        # "Relevance to my research" bar (config.RESEARCH / RESEARCH_TOPICS)
        "research": {"label": config.RESEARCH["label"],
                     "topics": {k: v["label"] for k, v in config.RESEARCH_TOPICS.items()},
                     "histogram": [sum(1 for p in vals if lo <= (p.get("research") or 0) < lo + 25 or (lo == 75 and p.get("research") == 100))
                                   for lo in (0, 25, 50, 75)]},
        "last_run": {"mode": mode, "at": now, **stats},
    }
    if mode == "daily":
        meta["last_daily_update"] = now
    elif mode == "backfill":
        meta["last_backfill"] = now
    return meta
