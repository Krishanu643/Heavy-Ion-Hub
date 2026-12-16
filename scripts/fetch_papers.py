#!/usr/bin/env python3
"""
Heavy-Ion Physics Hub -- paper fetcher (arXiv + INSPIRE-HEP).

Usage
-----
  python scripts/fetch_papers.py                 # --daily (default): newest preprints, merge into data/
  python scripts/fetch_papers.py --backfill      # milestones + ALL matching arXiv papers of the last
                                                 # 20 years + top-cited per year from INSPIRE
  python scripts/fetch_papers.py --research     # only the RESEARCH_QUERIES (causality / stability /
                                                 # MHD theory) over the backfill years; much faster
  python scripts/fetch_papers.py --test          # small, cached run (good for development)
  python scripts/fetch_papers.py --relink-only   # NO network: re-tag + re-link existing data
                                                 # (run this after editing scripts/hic/config.py)
Options
  --no-cache       always hit the APIs (used in GitHub Actions)
  --years 2018-2024  restrict backfill years
  --prune          drop stored papers that no longer pass the relevance filter
  -v               verbose logging

Only the Python standard library is used. Settings live in scripts/hic/config.py.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hic import config  # noqa: E402
from hic.arxiv_api import ArxivSource, build_research_query  # noqa: E402
from hic.bibtex import make_bibtex  # noqa: E402
from hic.inspire_api import InspireSource  # noqa: E402
from hic.linking import link_all  # noqa: E402
from hic.net import PoliteClient  # noqa: E402
from hic.records import finalise, merge  # noqa: E402
from hic.store import build_meta, load_meta, load_papers, load_references, save  # noqa: E402
from hic.tagging import is_relevant, tag  # noqa: E402

log = logging.getLogger("hic")
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")
# Fields INSPIRE should not override when an arXiv record for the same paper exists
ARXIV_AUTHORITATIVE = ("title", "abstract", "primary_category", "categories", "submitted", "authors")


class Collector:
    """Accumulates freshly fetched records (keyed by id) before merging into the store."""

    def __init__(self):
        self.records: dict[str, dict] = {}
        self.refs: dict[str, list[str]] = {}
        self.research_only: set[str] = set()   # found only by config.RESEARCH_QUERIES
        self.main_ids: set[str] = set()        # found by a heavy-ion query

    def add(self, rec: dict, refs: list[str] | None = None, milestone: bool = False, research: bool | None = False):
        if milestone:
            rec["milestone"] = True
        pid = rec["id"]
        if research is True:
            if pid not in self.main_ids:
                self.research_only.add(pid)
        elif research is False:   # None = enrichment only: leave the flags alone
            self.main_ids.add(pid)
            self.research_only.discard(pid)
        if pid in self.records:
            old = self.records[pid]
            if "arxiv" in old.get("sources", []) and "inspire" in rec.get("sources", []):
                rec = {k: v for k, v in rec.items() if k not in ARXIV_AUTHORITATIVE}
            self.records[pid] = merge(old, rec)
        else:
            self.records[pid] = rec
        if refs:
            self.refs[pid] = refs


# --------------------------------------------------------------------------- steps
def fetch_arxiv_recent(arxiv: ArxivSource, col: Collector, days: int, page: int, max_results: int):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    for rec in arxiv.search_recent(since, page, max_results):
        col.add(rec)
    for spec in config.RESEARCH_QUERIES:
        for rec in arxiv.search_recent(since, page, max_results, search_query=build_research_query(spec)):
            col.add(rec, research=True)


def harvest_research_years(arxiv: ArxivSource, col: Collector, years: list[int], page: int):
    """All papers matching config.RESEARCH_QUERIES (kept later if relevant enough)."""
    for spec in config.RESEARCH_QUERIES:
        q = build_research_query(spec)
        n = 0
        for y in years:
            for rec in arxiv.harvest_period(f"{y}0101", f"{y}1231", page, search_query=q):
                col.add(rec, research=True)
                n += 1
        log.info("Research query '%s': %d candidates", spec["name"], n)


def harvest_arxiv_years(arxiv: ArxivSource, col: Collector, years: list[int], page: int):
    """Complete arXiv harvest, one date-sliced query per year."""
    for y in years:
        for rec in arxiv.harvest_period(f"{y}0101", f"{y}1231", page):
            col.add(rec)


def fetch_milestones(arxiv: ArxivSource, col: Collector):
    for rec in arxiv.fetch_ids(config.MILESTONE_ARXIV_IDS):
        col.add(rec, milestone=True)


def fetch_inspire_years(inspire: InspireSource, col: Collector, years: list[int], per_year: int, page: int):
    for y in years:
        q = InspireSource.heavy_ion_query(year=y)
        n = 0
        for rec, refs in inspire.search(q, size=page, max_results=per_year, sort="mostcited"):
            col.add(rec, refs)
            n += 1
        log.info("INSPIRE %d: %d records", y, n)


def fetch_inspire_recent(inspire: InspireSource, col: Collector, days: int, max_results: int = 100):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    for rec, refs in inspire.search(InspireSource.heavy_ion_query(since=since), max_results=max_results):
        col.add(rec, refs)


def enrich_with_inspire(inspire: InspireSource, col: Collector, store: dict, refresh_batch: int,
                        refresh_days: int, batch: int = 25):
    """Add DOI / journal / citations / references from INSPIRE for arXiv-only records,
    and re-check older unpublished papers for a newly assigned DOI."""
    need = [pid for pid, r in col.records.items()
            if r.get("arxiv_id") and "inspire" not in r.get("sources", [])]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=refresh_days)).strftime("%Y-%m-%d")
    stale = [p for p in store.values()
             if p.get("arxiv_id") and not p.get("doi") and p["id"] not in col.records
             and (p.get("doi_checked") or "") < cutoff]
    stale.sort(key=lambda p: p.get("doi_checked") or "")
    need += [p["id"] for p in stale[:refresh_batch]]
    log.info("INSPIRE enrichment for %d papers (%d DOI refreshes)", len(need), min(len(stale), refresh_batch))
    found = set()
    for i, (rec, refs) in enumerate(inspire.lookup_arxiv(need, batch=batch), 1):
        if i % 1000 == 0:
            log.info("INSPIRE enrichment: %d/%d", i, len(need))
        if rec["id"] not in col.records and rec["id"] in store:
            col.records[rec["id"]] = {"id": rec["id"]}  # placeholder so the update is merged
            col.records[rec["id"]]["sources"] = list(store[rec["id"]].get("sources", []))
            if "arxiv" in col.records[rec["id"]]["sources"]:
                rec = {k: v for k, v in rec.items() if k not in ARXIV_AUTHORITATIVE}
        col.add(rec, refs, research=None)
        found.add(rec["id"])
    for pid in need:
        if pid in col.records:
            col.records[pid]["doi_checked"] = TODAY


def process(store: dict, refs: dict, col: Collector | None, prune: bool) -> dict:
    added = updated = rejected = 0
    if col:
        for pid, rec in col.records.items():
            if pid in store:
                store[pid] = merge(store[pid], rec)
                updated += 1
            else:
                if pid in col.research_only:
                    rec["via_research"] = True
                if not rec.get("title") or not is_relevant(rec):
                    rejected += 1
                    continue
                rec["first_seen"] = TODAY
                store[pid] = rec
                added += 1
        for pid, r in col.refs.items():
            if pid in store:
                refs[pid] = r
    pruned = 0
    for pid in list(store):
        p = store[pid]
        tag(p)
        if prune and not is_relevant(p):
            del store[pid]
            pruned += 1
            continue
        p["bibtex"] = make_bibtex(p)
        finalise(p)
    link_all(store, refs)
    log.info("added=%d updated=%d rejected(irrelevant)=%d pruned=%d total=%d",
             added, updated, rejected, pruned, len(store))
    return {"added": added, "updated": updated, "rejected": rejected, "pruned": pruned}


# --------------------------------------------------------------------------- main
def parse_years(s: str) -> list[int]:
    if "-" in s:
        a, b = s.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--daily", action="store_true", help="fetch newest submissions (default)")
    mode.add_argument("--backfill", action="store_true", help="fetch historical + recent papers")
    mode.add_argument("--research", action="store_true", help="harvest only config.RESEARCH_QUERIES over the backfill years")
    mode.add_argument("--relink-only", action="store_true", help="no network: re-tag and re-link stored data")
    ap.add_argument("--test", action="store_true", help="small batch sizes, cache on")
    ap.add_argument("--no-cache", action="store_true", help="disable the local API response cache")
    ap.add_argument("--years", type=parse_years, help="backfill years, e.g. 2015-2024 or 2010,2015")
    ap.add_argument("--prune", action="store_true", help="drop stored papers failing the relevance filter")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")

    store = load_papers()
    refs = load_references()
    prev_meta = load_meta()
    log.info("Loaded %d stored papers", len(store))

    if args.relink_only:
        stats = process(store, refs, None, args.prune)
        save(store, refs, build_meta(store, prev_meta, "relink", stats))
        return 0

    D, B, T = dict(config.DAILY), dict(config.BACKFILL), config.TEST_OVERRIDES
    if args.test:
        D.update(lookback_days=T["lookback_days"], arxiv_max_results=T["arxiv_max_results"],
                 doi_refresh_batch=T["doi_refresh_batch"])
        B.update(years=T["years"], per_year=T["per_year"])
    if args.years:
        B["years"] = args.years

    client = PoliteClient(use_cache=not args.no_cache)
    arxiv, inspire = ArxivSource(client), InspireSource(client)
    col = Collector()
    run_mode = "backfill" if args.backfill else "research" if args.research else "daily"

    try:
        if args.backfill:
            log.info("Backfill years %d-%d", min(B["years"]), max(B["years"]))
            fetch_milestones(arxiv, col)
            harvest_arxiv_years(arxiv, col, B["years"], B["arxiv_page_size"])
            fetch_inspire_years(inspire, col, B["years"], B["per_year"], B["inspire_page_size"])
            harvest_research_years(arxiv, col, B["years"], B["arxiv_page_size"])
        elif args.research:
            log.info("Research harvest years %d-%d", min(B["years"]), max(B["years"]))
            harvest_research_years(arxiv, col, B["years"], B["arxiv_page_size"])
        else:
            fetch_arxiv_recent(arxiv, col, D["lookback_days"], D["arxiv_page_size"], D["arxiv_max_results"])
            fetch_inspire_recent(inspire, col, D["lookback_days"])
        enrich_with_inspire(inspire, col, store, D["doi_refresh_batch"], D["doi_refresh_min_days"],
                            batch=B["enrich_batch"])
    except Exception:  # keep whatever was collected; never wipe existing data
        log.exception("Fetching failed part-way; merging what was collected so far")

    stats = process(store, refs, col, args.prune)
    stats.update(requests_network=client.stats["network"], requests_cached=client.stats["cache"])
    save(store, refs, build_meta(store, prev_meta, run_mode, stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
