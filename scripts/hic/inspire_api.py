"""INSPIRE-HEP REST API client and parser."""

from __future__ import annotations

import logging
import re

from . import config
from .net import PoliteClient
from .records import MAX_STORED_AUTHORS, clean_text, empty_record, normalise_arxiv_id

log = logging.getLogger("hic.inspire")

FIELDS = ",".join([
    "control_number", "titles", "abstracts", "authors.full_name", "author_count",
    "collaborations", "arxiv_eprints", "dois", "publication_info", "document_type",
    "citation_count", "earliest_date", "preprint_date", "texkeys", "references.record",
    "inspire_categories",
])


def _recid_from_ref(ref: str) -> str:
    m = re.search(r"/literature/(\d+)$", ref or "")
    return m.group(1) if m else ""


def format_journal_ref(pubs: list[dict]) -> str:
    for p in pubs or []:
        if not p.get("journal_title"):
            continue
        parts = [p["journal_title"]]
        if p.get("journal_volume"):
            parts.append(str(p["journal_volume"]))
        if p.get("year"):
            parts.append(f"({p['year']})")
        page = p.get("artid") or p.get("page_start")
        if page:
            parts.append(str(page))
        return " ".join(parts)
    return ""


def parse_hit(hit: dict) -> tuple[dict, list[str]]:
    """Return (record, list_of_reference_recids)."""
    md = hit.get("metadata", {})
    rec = empty_record()
    recid = str(md.get("control_number") or hit.get("id") or "")
    rec["inspire_id"] = recid
    eprints = md.get("arxiv_eprints") or []
    if eprints:
        rec["arxiv_id"] = normalise_arxiv_id(eprints[0].get("value", ""))
        cats = eprints[0].get("categories") or []
        rec["categories"] = cats
        rec["primary_category"] = cats[0] if cats else ""
    rec["id"] = rec["arxiv_id"] or f"inspire:{recid}"

    titles = md.get("titles") or []
    # prefer the arXiv title (keeps LaTeX consistent with arXiv records)
    t = next((x["title"] for x in titles if x.get("source") == "arXiv"), None) or (titles[0]["title"] if titles else "")
    rec["title"] = clean_text(t)
    abstracts = md.get("abstracts") or []
    a = next((x["value"] for x in abstracts if x.get("source") == "arXiv"), None) or (abstracts[0]["value"] if abstracts else "")
    rec["abstract"] = clean_text(a)

    authors = [clean_text(x.get("full_name")) for x in (md.get("authors") or [])[:MAX_STORED_AUTHORS + 1]]
    rec["authors"] = [_flip_name(x) for x in authors if x]
    rec["author_count"] = md.get("author_count") or len(rec["authors"])
    rec["collaborations"] = [c["value"] for c in (md.get("collaborations") or []) if c.get("value")]

    dois = md.get("dois") or []
    if dois:
        pub = next((d for d in dois if d.get("material") in (None, "publication")), dois[0])
        rec["doi"] = pub.get("value", "")
    rec["journal_ref"] = format_journal_ref(md.get("publication_info") or [])
    rec["document_type"] = md.get("document_type") or []
    rec["citation_count"] = md.get("citation_count")
    date = md.get("preprint_date") or md.get("earliest_date") or ""
    if len(date) == 7:
        date += "-01"
    elif len(date) == 4:
        date += "-01-01"
    rec["submitted"] = date[:10]
    texkeys = md.get("texkeys") or []
    rec["texkey"] = texkeys[0] if texkeys else ""
    rec["sources"] = ["inspire"]

    refs = [_recid_from_ref(r.get("record", {}).get("$ref", "")) for r in (md.get("references") or [])]
    return rec, [r for r in refs if r]


def _flip_name(name: str) -> str:
    """'Busza, Wit' -> 'Wit Busza' (arXiv style)."""
    if "," in name:
        last, first = [x.strip() for x in name.split(",", 1)]
        return f"{first} {last}".strip()
    return name


class InspireSource:
    def __init__(self, client: PoliteClient):
        self.client = client

    def search(self, query: str, size: int = 25, max_results: int = 25, sort: str = "mostrecent"):
        """Yield (record, refs) for an INSPIRE search query."""
        page = 1
        fetched = 0
        while fetched < max_results:
            params = {"q": query, "size": min(size, max_results - fetched), "page": page,
                      "sort": sort, "fields": FIELDS}
            data = self.client.get_json(config.INSPIRE_API, params)
            hits = data.get("hits", {}).get("hits", [])
            total = data.get("hits", {}).get("total", 0)
            if not hits:
                break
            for h in hits:
                yield parse_hit(h)
            fetched += len(hits)
            if fetched >= total:
                break
            page += 1

    def lookup_arxiv(self, arxiv_ids: list[str], batch: int = 25):
        """Yield (record, refs) for the given arXiv IDs (batched OR query)."""
        for i in range(0, len(arxiv_ids), batch):
            chunk = arxiv_ids[i:i + batch]
            q = " or ".join(f"arxiv:{a}" for a in chunk)
            yield from self.search(q, size=len(chunk), max_results=len(chunk))

    @staticmethod
    def heavy_ion_query(year: int | None = None, since: str | None = None) -> str:
        titles = " or ".join(f't "{p}"' for p in config.INSPIRE_SEARCH_PHRASES)
        collabs = " or ".join(f"cn {c}" for c in config.INSPIRE_HI_COLLABORATIONS)
        q = f"({titles} or {collabs})"
        if year:
            q += f" and de {year}"
        if since:
            q += f" and de > {since}"
        return q
