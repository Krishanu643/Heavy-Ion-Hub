"""Relevance filtering, feature extraction and Theory/Experiment classification.

All patterns live in config.py; this module only applies them.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


_DASHES = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-"})
_LATEX_NOISE = re.compile(r"\$|\\mathrm|\\rm|\\text|[{}^~]")


def plain(s: str) -> str:
    """Strip LaTeX noise and unify dashes so '$^{3}$He+Au' -> '3He+Au', 'quark–gluon' -> 'quark-gluon'."""
    return _LATEX_NOISE.sub("", (s or "").translate(_DASHES))


def text_of(rec: dict) -> str:
    return f"{rec.get('title', '')} . {rec.get('abstract', '')}".translate(_DASHES)


# --------------------------------------------------------------------------- relevance
def relevance_score(rec: dict) -> float:
    title, abstract = plain(rec.get("title", "")), plain(rec.get("abstract", ""))
    score = config.RELEVANCE_CATEGORY_BONUS.get(rec.get("primary_category", ""), 0.0)
    for pat, w in config.RELEVANCE_PATTERNS.items():
        r = rx(pat)
        if r.search(title):
            score += 2 * w
        elif r.search(abstract):
            score += w
    collabs = " ".join(rec.get("collaborations", []))
    if any(c in collabs for c in config.INSPIRE_HI_COLLABORATIONS):
        score += 3
    return score


def is_relevant(rec: dict) -> bool:
    """Milestone, heavy-ion relevant, or close enough to MY research.

    Papers found only by config.RESEARCH_QUERIES (flag ``via_research``) must pass the
    research threshold: they come from outside the heavy-ion categories."""
    if rec.get("milestone"):
        return True
    research_ok = research_relevance(rec)[0] >= config.RESEARCH["keep_threshold"]
    if rec.get("via_research"):
        return research_ok
    return research_ok or relevance_score(rec) >= config.RELEVANCE_THRESHOLD


# --------------------------------------------------------------------------- my research
def research_relevance(rec: dict) -> tuple[int, list[str]]:
    """(percent 0-100, matched topic keys strongest first) w.r.t. config.RESEARCH_TOPICS."""
    R = config.RESEARCH
    title, abstract = plain(rec.get("title", "")), plain(rec.get("abstract", ""))
    raw, core, hits = 0.0, False, []
    for key, t in config.RESEARCH_TOPICS.items():
        r = rx(t["pattern"])
        mult = 2 if r.search(title) else 1 if r.search(abstract) else 0
        if mult:
            raw += t["weight"] * mult
            if t["weight"] > 0:  # negative topics only lower the score; they are not listed
                core = core or t.get("core", False)
                hits.append((t["weight"] * mult, key))
    authors = " ".join(rec.get("authors") or []).lower()
    if any(a.lower() in authors for a in config.RESEARCH_AUTHORS):
        raw += R["author_weight"]
    pct = round(100 * (1 - math.exp(-max(raw, 0.0) / R["scale"])))
    if not core:
        pct = min(pct, R["cap_without_core"])
    return pct, [k for _, k in sorted(hits, key=lambda x: -x[0])]


# --------------------------------------------------------------------------- experiments / facilities
def detect_experiments(rec: dict) -> list[str]:
    """Experiments that AUTHORED the paper (collaboration field / author list)."""
    found = []
    collab_text = " ".join(rec.get("collaborations", []))
    author_text = " ".join(rec.get("authors", [])[:5])
    for name, spec in config.EXPERIMENTS.items():
        simple = rf"\b{re.escape(name.split('/')[0])}\b"
        if re.search(simple, collab_text, re.IGNORECASE if name != "STAR" else 0) \
                or re.search(rf"{simple}\s+Collaboration", author_text, re.IGNORECASE):
            found.append(name)
    return found


def mentioned_experiments(rec: dict) -> list[str]:
    """Experiments mentioned anywhere (title/abstract/authors)."""
    txt = text_of(rec) + " " + " ".join(rec.get("collaborations", []))
    out = []
    for name, spec in config.EXPERIMENTS.items():
        # STAR is a common English word: require case-sensitive match
        flags = 0 if name in ("STAR", "CBM", "CMS") else re.IGNORECASE
        if re.search(spec["pattern"], txt, flags):
            out.append(name)
    return out


def detect_facilities(rec: dict, experiments: list[str]) -> list[str]:
    txt = text_of(rec)
    out = []
    for key, spec in config.FACILITIES.items():
        if any(e in experiments for e in spec["experiments"]) or rx(spec["pattern"]).search(txt):
            out.append(key)
    return out


def detect_subfields(rec: dict) -> list[str]:
    txt = text_of(rec)
    return [k for k, spec in config.SUBFIELDS.items() if rx(spec["pattern"]).search(txt)]


def detect_observables(rec: dict) -> list[str]:
    txt = text_of(rec)
    return [k for k, (_, pat) in config.OBSERVABLES.items() if rx(pat).search(txt)]


def detect_systems(rec: dict) -> list[str]:
    txt = plain(text_of(rec))
    out = []
    for k, pat in config.SYSTEMS.items():
        flags = 0 if k in ("pp",) else re.IGNORECASE
        if re.search(pat, txt, flags):
            out.append(k)
    return out


_ENERGY = re.compile(
    r"(?:sqrt|\\sqrt|√|s_?\{?NN\}?|s_\{?\\rm ?NN\}?|energ(?:y|ies)|collisions? at|at)"
    r"[^.;]{0,40}?(\d{1,4}(?:\.\d{1,3})?)\s*(?:\\,|~|\\ )?\s*(GeV|TeV)(?!\s*/\s*c)",
    re.IGNORECASE)


def detect_energies(rec: dict) -> list[str]:
    """Collision energies (normalised labels such as '200 GeV', '5.02 TeV')."""
    out = []
    for m in _ENERGY.finditer(text_of(rec)):
        val, unit = float(m.group(1)), m.group(2).lower()
        gev = val * 1000 if unit == "tev" else val
        if gev < 2 or gev > 20000:
            continue
        label = f"{val:g} TeV" if unit == "tev" else f"{val:g} GeV"
        if label not in out:
            out.append(label)
    return out[:6]


def energy_gev(label: str) -> float:
    v, u = label.split()
    return float(v) * (1000 if u == "TeV" else 1)


# --------------------------------------------------------------------------- classification
def classify(rec: dict, authored_by: list[str]) -> tuple[str, str]:
    """Return (type, reason) with type in theory | experiment | phenomenology | review."""
    title = rec.get("title", "")
    abstract = rec.get("abstract", "")
    prim = rec.get("primary_category", "")
    cats = set(rec.get("categories", []))
    doc_types = set(rec.get("document_type", []))

    if doc_types & config.REVIEW_DOCUMENT_TYPES:
        return "review", "INSPIRE document type: " + ", ".join(sorted(doc_types & config.REVIEW_DOCUMENT_TYPES))
    if rx(config.REVIEW_PATTERN).search(title):
        return "review", "review/lecture keywords in title"
    if rec.get("journal_ref") and rx(config.REVIEW_JOURNAL_PATTERN).search(rec["journal_ref"]):
        return "review", "published in a review journal"
    if authored_by:
        return "experiment", f"authored by {', '.join(authored_by)} collaboration"
    if prim in config.EXPERIMENTAL_CATEGORIES:
        return "experiment", f"primary category {prim}"
    if (rec.get("author_count") or 0) >= config.LARGE_COLLAB_AUTHOR_COUNT and cats & config.EXPERIMENTAL_CATEGORIES:
        return "experiment", "large author list with experimental category"
    if not prim and rx(config.EXPERIMENT_TEXT_PATTERN).search(abstract):
        return "experiment", "measurement language in abstract"
    if prim in config.THEORY_CATEGORIES:
        return "theory", f"primary category {prim}"
    if prim in config.PHENO_CATEGORIES:
        if rx(config.PHENO_TEXT_PATTERN).search(abstract):
            return "phenomenology", "hep-ph with model-to-data comparison"
        return "theory", f"primary category {prim}"
    if rx(config.EXPERIMENT_TEXT_PATTERN).search(abstract):
        return "experiment", "measurement language in abstract"
    return "theory", "default (no experimental indicators)"


def tag(rec: dict) -> dict:
    """Add all derived fields to a record (idempotent)."""
    authored = detect_experiments(rec)
    mentioned = mentioned_experiments(rec)
    rec["type"], rec["type_reason"] = classify(rec, authored)
    if rec["type"] == "experiment" and not authored:
        # e.g. arXiv record without collaboration metadata: trust the text
        authored = [e for e in mentioned if e in config.EXPERIMENTS][:1]
    rec["experiments"] = authored
    rec["mentioned_experiments"] = mentioned
    if authored and not rec.get("collaborations"):
        rec["collaborations"] = authored
    rec["facilities"] = detect_facilities(rec, authored + mentioned)
    rec["subfields"] = detect_subfields(rec)
    rec["observables"] = detect_observables(rec)
    rec["systems"] = detect_systems(rec)
    rec["energies"] = detect_energies(rec)
    rec["research"], rec["research_topics"] = research_relevance(rec)
    return rec
