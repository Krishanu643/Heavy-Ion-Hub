"""Paper record schema, normalisation helpers and merge logic.

Every paper stored in data/papers.json has the fields created by ``empty_record``
(plus derived fields added by tagging/linking). If you add a field here, the
website will simply ignore it until js/app.js is taught to display it.
"""

from __future__ import annotations

import re
import unicodedata

MAX_STORED_AUTHORS = 12   # long collaboration author lists are truncated (author_count keeps the total)


def empty_record() -> dict:
    return {
        "id": "",                 # arXiv ID (no version) or "inspire:<recid>"
        "arxiv_id": "",
        "version": "",
        "title": "",
        "authors": [],
        "author_count": 0,
        "collaborations": [],
        "abstract": "",
        "submitted": "",          # YYYY-MM-DD (first version)
        "updated": "",
        "primary_category": "",
        "categories": [],
        "doi": "",
        "journal_ref": "",
        "inspire_id": "",
        "texkey": "",
        "citation_count": None,
        "document_type": [],
        "sources": [],
    }


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", s).strip()


_NEW_ID = re.compile(r"^(\d{4}\.\d{4,5})(v\d+)?$")
_OLD_ID = re.compile(r"^([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?$")


def normalise_arxiv_id(raw: str, keep_version: bool = False):
    raw = raw.strip().replace("arXiv:", "").replace("https://arxiv.org/abs/", "")
    for pat in (_NEW_ID, _OLD_ID):
        m = pat.match(raw)
        if m:
            return (m.group(1), m.group(2) or "") if keep_version else m.group(1)
    return (raw, "") if keep_version else raw


def build_urls(rec: dict) -> dict:
    urls = {}
    if rec.get("arxiv_id"):
        urls["abs"] = f"https://arxiv.org/abs/{rec['arxiv_id']}"
        urls["pdf"] = f"https://arxiv.org/pdf/{rec['arxiv_id']}"
    if rec.get("doi"):
        urls["doi"] = f"https://doi.org/{rec['doi']}"
    if rec.get("inspire_id"):
        urls["inspire"] = f"https://inspirehep.net/literature/{rec['inspire_id']}"
        urls["bibtex"] = f"https://inspirehep.net/api/literature/{rec['inspire_id']}?format=bibtex"
    return urls


def ascii_fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def merge(old: dict, new: dict) -> dict:
    """Merge ``new`` into ``old`` without losing information.

    Non-empty values from ``new`` win, except for fields where the first value
    should be preserved (first_seen, submitted) and list fields which are unioned.
    """
    out = dict(old)
    keep_first = {"first_seen", "submitted"}
    union_lists = {"sources", "collaborations", "categories", "document_type"}
    for k, v in new.items():
        if v in (None, "", [], {}):
            continue
        if k in keep_first and out.get(k):
            continue
        if k in union_lists and isinstance(v, list):
            seen = list(out.get(k) or [])
            seen += [x for x in v if x not in seen]
            out[k] = seen
            continue
        if k == "authors" and len(out.get("authors") or []) > len(v) and not new.get("author_count"):
            continue
        if k == "milestone":
            out[k] = bool(out.get(k)) or bool(v)
            continue
        out[k] = v
    return out


def finalise(rec: dict) -> dict:
    """Trim bulky fields and (re)build URLs before saving."""
    if len(rec.get("authors", [])) > MAX_STORED_AUTHORS:
        rec["author_count"] = max(rec.get("author_count") or 0, len(rec["authors"]))
        rec["authors"] = rec["authors"][:MAX_STORED_AUTHORS]
    rec["urls"] = build_urls(rec)
    return rec
