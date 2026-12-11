"""Read / write the JSON data files consumed by the website."""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone

from . import config

log = logging.getLogger("hic.store")


def _load(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SystemExit(f"Corrupt JSON in {path}: {e}. Fix or delete it before re-running.")
    return default


def load_papers() -> dict[str, dict]:
    data = _load(config.PAPERS_FILE, {"papers": []})
    return {p["id"]: p for p in data.get("papers", [])}


def load_references() -> dict[str, list[str]]:
    return _load(config.REFERENCES_FILE, {})


def load_meta() -> dict:
    return _load(config.META_FILE, {})


def _write(path, obj, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    if compact:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    else:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)  # atomic: the site never sees a half-written file


def save(papers: dict[str, dict], refs: dict[str, list[str]], meta: dict) -> None:
    ordered = sorted(papers.values(), key=lambda p: (p.get("submitted", ""), p["id"]), reverse=True)
    _write(config.PAPERS_FILE, {"generated_at": meta["generated_at"], "count": len(ordered),
                                "papers": ordered}, compact=False)
    _write(config.REFERENCES_FILE, {k: v for k, v in refs.items() if k in papers}, compact=True)
    _write(config.META_FILE, meta)
    log.info("Saved %d papers to %s", len(ordered), config.PAPERS_FILE)


def build_meta(papers: dict[str, dict], previous: dict, mode: str, stats: dict) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    vals = list(papers.values())
    count = lambda key: Counter(x for p in vals for x in p.get(key, []))
    fac_c, sub_c, exp_c = count("facilities"), count("subfields"), count("experiments")
    meta = {
        "generated_at": now,
        "last_daily_update": previous.get("last_daily_update"),
        "last_backfill": previous.get("last_backfill"),
        "latest_submission": max((p.get("submitted", "") for p in vals), default=""),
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
        "last_run": {"mode": mode, "at": now, **stats},
    }
    if mode == "daily":
        meta["last_daily_update"] = now
    elif mode == "backfill":
        meta["last_backfill"] = now
    return meta
