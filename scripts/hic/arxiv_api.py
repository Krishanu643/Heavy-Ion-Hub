"""arXiv Atom API client and parser."""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from . import config
from .net import PoliteClient
from .records import clean_text, empty_record, normalise_arxiv_id

log = logging.getLogger("hic.arxiv")

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
}


def build_search_query(phrases=None, categories=None) -> str:
    phrases = phrases or config.ARXIV_SEARCH_PHRASES
    categories = categories or config.ARXIV_CATEGORIES
    cats = " OR ".join(f"cat:{c}" for c in categories)
    terms = " OR ".join(f'abs:"{p}"' for p in phrases)
    return f"({cats}) AND ({terms})"


def build_research_query(spec: dict) -> str:
    """One config.RESEARCH_QUERIES entry -> (cats) AND (group1 OR ...) AND (group2 OR ...)."""
    cats = " OR ".join(f"cat:{c}" for c in spec["categories"])
    groups = " AND ".join("(" + " OR ".join(f'abs:"{p}"' for p in g) + ")" for g in spec["all_of"])
    return f"({cats}) AND {groups}"


def parse_feed(xml_text: str) -> tuple[list[dict], int]:
    root = ET.fromstring(xml_text)
    total_el = root.find("opensearch:totalResults", NS)
    total = int(total_el.text) if total_el is not None and total_el.text else 0
    records = []
    for entry in root.findall("atom:entry", NS):
        rec = parse_entry(entry)
        if rec:
            records.append(rec)
    return records, total


def parse_entry(entry: ET.Element) -> dict | None:
    id_url = (entry.findtext("atom:id", default="", namespaces=NS) or "").strip()
    m = re.search(r"arxiv\.org/abs/(.+)$", id_url)
    if not m:
        return None  # error entries have no abs URL
    full_id = m.group(1)
    arxiv_id, version = normalise_arxiv_id(full_id, keep_version=True)

    rec = empty_record()
    rec["id"] = arxiv_id
    rec["arxiv_id"] = arxiv_id
    rec["version"] = version
    rec["title"] = clean_text(entry.findtext("atom:title", default="", namespaces=NS))
    rec["abstract"] = clean_text(entry.findtext("atom:summary", default="", namespaces=NS))
    authors = [clean_text(a.findtext("atom:name", default="", namespaces=NS))
               for a in entry.findall("atom:author", NS)]
    rec["authors"] = [a for a in authors if a]
    rec["author_count"] = len(rec["authors"])
    rec["submitted"] = (entry.findtext("atom:published", default="", namespaces=NS) or "")[:10]
    rec["updated"] = (entry.findtext("atom:updated", default="", namespaces=NS) or "")[:10]
    prim = entry.find("arxiv:primary_category", NS)
    rec["primary_category"] = prim.get("term") if prim is not None else ""
    rec["categories"] = [c.get("term") for c in entry.findall("atom:category", NS) if c.get("term")]

    doi = (entry.findtext("arxiv:doi", default="", namespaces=NS) or "").strip()
    if doi:
        rec["doi"] = doi.split()[0]
    jref = clean_text(entry.findtext("arxiv:journal_ref", default="", namespaces=NS))
    if jref:
        rec["journal_ref"] = jref
    comment = clean_text(entry.findtext("arxiv:comment", default="", namespaces=NS))
    if comment:
        rec["comment"] = comment[:300]
    rec["sources"] = ["arxiv"]
    return rec


class ArxivSource:
    def __init__(self, client: PoliteClient):
        self.client = client

    def _query(self, params: dict) -> tuple[list[dict], int]:
        for attempt in range(3):
            body = self.client.get(config.ARXIV_API, params)
            records, total = parse_feed(body)
            # arXiv occasionally answers with an empty page although results exist.
            if records or total == 0 or params.get("start", 0) >= total:
                return records, total
            log.warning("Empty arXiv page (total=%s); retrying", total)
            self.client.invalidate(config.ARXIV_API, params)
            time.sleep(5)
        return [], 0

    def search_recent(self, since: datetime, page_size: int, max_results: int,
                      search_query: str | None = None) -> list[dict]:
        """Newest matching submissions, paginated until older than ``since``."""
        q = search_query or build_search_query()
        out: list[dict] = []
        start = 0
        since_str = since.strftime("%Y-%m-%d")
        while start < max_results:
            params = {"search_query": q, "start": start, "max_results": page_size,
                      "sortBy": "submittedDate", "sortOrder": "descending"}
            records, total = self._query(params)
            if not records:
                break
            out.extend(r for r in records if r["submitted"] >= since_str)
            log.info("arXiv: %d/%d fetched (oldest on page %s)", start + len(records), total,
                     records[-1]["submitted"])
            if records[-1]["submitted"] < since_str or start + page_size >= total:
                break
            start += page_size
        return out

    def harvest_period(self, start: str, end: str, page_size: int = 500,
                       search_query: str | None = None) -> list[dict]:
        """ALL matching papers submitted between start and end (YYYYMMDD, inclusive)."""
        q = f"{search_query or build_search_query()} AND submittedDate:[{start}0000 TO {end}2359]"
        out: list[dict] = []
        start_idx = 0
        while True:
            params = {"search_query": q, "start": start_idx, "max_results": page_size,
                      "sortBy": "submittedDate", "sortOrder": "ascending"}
            records, total = self._query(params)
            out.extend(records)
            start_idx += page_size
            if not records or start_idx >= total:
                break
        log.info("arXiv %s-%s: %d papers", start, end, len(out))
        return out

    def fetch_ids(self, ids: list[str], batch: int = 50) -> list[dict]:
        out = []
        for i in range(0, len(ids), batch):
            chunk = ids[i:i + batch]
            params = {"id_list": ",".join(chunk), "max_results": len(chunk)}
            records, _ = self._query(params)
            out.extend(records)
        return out


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
