"""Local BibTeX generation (no extra API request per paper).

Uses INSPIRE's texkey when available so citations match INSPIRE exactly.
The website also links INSPIRE's own BibTeX endpoint (urls.bibtex).
"""

from __future__ import annotations

import re

from .records import ascii_fold

_JOURNAL = re.compile(r"^(?P<journal>.*?)\s+(?P<volume>[A-Z]?\d+)\s+\((?P<year>\d{4})\)\s+(?P<pages>\S+)")


def _escape(s: str) -> str:
    return s.replace("&", r"\&").replace("%", r"\%")


def _texkey(rec: dict) -> str:
    if rec.get("texkey"):
        return rec["texkey"]
    first = rec["collaborations"][0] if rec.get("collaborations") else (
        rec["authors"][0].split()[-1] if rec.get("authors") else "Anon")
    key = re.sub(r"[^A-Za-z]", "", ascii_fold(first)) or "Anon"
    suffix = re.sub(r"[^0-9a-z]", "", rec.get("arxiv_id", "").lower())[-5:]
    return f"{key}:{rec.get('submitted', '')[:4]}{suffix}"


def make_bibtex(rec: dict) -> str:
    authors = rec.get("authors", [])
    author_str = " and ".join(authors[:10])
    if rec.get("author_count", 0) > 10 or len(authors) > 10:
        author_str += " and others"
    fields = [("author", author_str)]
    if rec.get("collaborations"):
        fields.append(("collaboration", ", ".join(rec["collaborations"])))
    fields.append(("title", "{" + rec.get("title", "") + "}"))
    m = _JOURNAL.match(rec.get("journal_ref", "") or "")
    if m:
        fields += [("journal", m["journal"]), ("volume", m["volume"]), ("pages", m["pages"])]
    if rec.get("arxiv_id"):
        fields += [("eprint", rec["arxiv_id"]), ("archivePrefix", "arXiv")]
        if rec.get("primary_category"):
            fields.append(("primaryClass", rec["primary_category"]))
    if rec.get("doi"):
        fields.append(("doi", rec["doi"]))
    year = (m["year"] if m else None) or rec.get("submitted", "")[:4]
    if year:
        fields.append(("year", year))
    entry_type = "article"
    body = ",\n".join(f'    {k} = "{_escape(v)}"' for k, v in fields if v)
    return f"@{entry_type}{{{_texkey(rec)},\n{body}\n}}"
