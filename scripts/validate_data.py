#!/usr/bin/env python3
"""
Sanity-check the data files the website loads.

  python scripts/validate_data.py                # structural checks (offline, fast; used in CI)
  python scripts/validate_data.py --check-links  # also verify starter-guide arXiv IDs / DOIs via INSPIRE

Exit code is non-zero if any ERROR is found (warnings do not fail).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hic import config  # noqa: E402

errors: list[str] = []
warnings: list[str] = []
REQUIRED = ["id", "title", "authors", "submitted", "type", "urls", "bibtex", "related_papers"]
TYPES = {"theory", "experiment", "phenomenology", "review"}


def check_papers():
    data = json.loads(config.PAPERS_FILE.read_text(encoding="utf-8"))
    papers = data["papers"]
    ids = [p["id"] for p in papers]
    if len(ids) != len(set(ids)):
        errors.append("duplicate paper ids in papers.json")
    idset = set(ids)
    for p in papers:
        for f in REQUIRED:
            if f not in p:
                errors.append(f"{p.get('id')}: missing field '{f}'")
        if p.get("type") not in TYPES:
            errors.append(f"{p['id']}: bad type {p.get('type')}")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", p.get("submitted", "")):
            warnings.append(f"{p['id']}: odd submitted date '{p.get('submitted')}'")
        if p.get("doi") and not p["urls"].get("doi", "").startswith("https://doi.org/10."):
            errors.append(f"{p['id']}: DOI link malformed")
        if p.get("arxiv_id") and not p["urls"].get("pdf"):
            errors.append(f"{p['id']}: missing PDF url")
        for r in p.get("related_papers", []):
            if r["id"] not in idset:
                errors.append(f"{p['id']}: related paper {r['id']} not in dataset")
            elif r["id"] == p["id"]:
                errors.append(f"{p['id']}: links to itself")
    n_link = sum(1 for p in papers if p.get("related_papers"))
    print(f"papers.json: {len(papers)} papers, {sum(1 for p in papers if p.get('doi'))} with DOI, "
          f"{n_link} with theory/experiment links")


def iter_guide_entries(guide):
    for step in guide.get("learning_path", []):
        yield from step.get("resources", [])
    yield from guide.get("reviews", [])
    yield from guide.get("textbooks", [])
    yield from guide.get("software", {}).get("pipeline", [])
    yield from guide.get("software", {}).get("frameworks", [])


def check_guide(check_links: bool):
    guide = json.loads((config.DATA_DIR / "starter_guide.json").read_text(encoding="utf-8"))
    entries = list(iter_guide_entries(guide))
    for e in entries:
        if not (e.get("title") or e.get("name")):
            errors.append(f"starter_guide: entry without title: {e}")
        if e.get("doi") and not e["doi"].startswith("10."):
            errors.append(f"starter_guide: bad DOI {e['doi']}")
        if e.get("github") and not e["github"].startswith("https://github.com/"):
            errors.append(f"starter_guide: bad GitHub URL {e['github']}")
    print(f"starter_guide.json: {len(entries)} entries")
    if not check_links:
        return
    from hic.inspire_api import InspireSource
    from hic.net import PoliteClient
    inspire = InspireSource(PoliteClient(use_cache=True))
    ids = sorted({e["arxiv"] for e in entries if e.get("arxiv")})
    found = {rec["arxiv_id"]: rec for rec, _ in inspire.lookup_arxiv(ids)}
    for e in entries:
        a = e.get("arxiv")
        if not a:
            continue
        rec = found.get(a)
        if not rec:
            errors.append(f"arXiv {a} not found on INSPIRE")
            continue
        ratio = difflib.SequenceMatcher(None, (e.get("title") or e.get("name", "")).lower()[:60], rec["title"].lower()[:60]).ratio()
        if not e.get("title"):
            ratio = 1.0  # software entries are named after the code, not the paper
        status = "ok " if ratio > 0.6 else "?? "
        if ratio <= 0.6:
            warnings.append(f"arXiv {a}: title differs -> INSPIRE has '{rec['title']}'")
        if e.get("doi") and rec.get("doi") and e["doi"].lower() != rec["doi"].lower():
            warnings.append(f"arXiv {a}: DOI {e['doi']} but INSPIRE says {rec['doi']}")
        print(f"  {status}{a:18s} {rec['title'][:70]}  doi={rec.get('doi') or '-'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-links", action="store_true")
    args = ap.parse_args()
    check_papers()
    check_guide(args.check_links)
    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
