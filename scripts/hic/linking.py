"""Theory <-> Experiment linking engine.

For every (non-experiment, experiment) pair that shares at least one observable
(or where one cites the other) a score is computed:

    score = w_observable * #shared observables
          + w_system     * #shared collision systems
          + w_energy     * #shared beam energies      (only if a system is shared)
          + w_experiment * [theory paper mentions the experiment that wrote the other]
          + w_subfield   * #shared subfield tags
          + w_cites      * [one paper cites the other in INSPIRE]
          + w_coupling   * 5 * Jaccard(reference lists)

The best ``max_links`` counterparts above ``min_score`` are stored in each
paper's ``related_papers`` together with human-readable reasons.
Weights live in config.LINKING.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from . import config
from .tagging import energy_gev

log = logging.getLogger("hic.linking")


def _shared_energies(a: list[str], b: list[str]) -> list[str]:
    out = []
    for ea in a:
        ga = energy_gev(ea)
        for eb in b:
            if abs(ga - energy_gev(eb)) <= config.ENERGY_REL_TOLERANCE * max(ga, 1):
                out.append(ea)
                break
    return out


def _year(rec: dict) -> int:
    try:
        return int(rec.get("submitted", "")[:4])
    except ValueError:
        return 0


def score_pair(th: dict, ex: dict, refs: dict[str, set], recid_to_id: dict[str, str]):
    L = config.LINKING
    reasons = []
    score = 0.0

    obs = sorted(set(th["observables"]) & set(ex["observables"]))
    cites = False
    th_refs, ex_refs = refs.get(th["id"], set()), refs.get(ex["id"], set())
    if ex.get("inspire_id") and ex["inspire_id"] in th_refs:
        cites = True
        reasons.append("theory paper cites this measurement")
    elif th.get("inspire_id") and th["inspire_id"] in ex_refs:
        cites = True
        reasons.append("measurement cites this theory paper")

    if L["require_observable"] and not obs and not cites:
        return 0.0, []
    if not cites and abs(_year(th) - _year(ex)) > L["max_age_gap_years"]:
        return 0.0, []

    if cites:
        score += L["w_cites"]
    if obs:
        score += L["w_observable"] * len(obs)
        reasons.append("observables: " + ", ".join(config.OBSERVABLES[o][0] for o in obs))
    systems = sorted(set(th["systems"]) & set(ex["systems"]))
    if systems:
        score += L["w_system"] * len(systems)
        reasons.append("system: " + ", ".join(systems))
        energies = _shared_energies(th["energies"], ex["energies"])
        if energies:
            score += L["w_energy"] * len(energies)
            reasons.append("energy: " + ", ".join(energies))
    exps = [e for e in ex.get("experiments", []) if e in th.get("mentioned_experiments", [])]
    if exps:
        score += L["w_experiment"]
        reasons.append("mentions " + ", ".join(exps))
    subs = set(th["subfields"]) & set(ex["subfields"])
    score += L["w_subfield"] * len(subs)
    if th_refs and ex_refs:
        jac = len(th_refs & ex_refs) / len(th_refs | ex_refs)
        if jac > 0.02:
            score += L["w_coupling"] * jac * 5  # rescale: Jaccard of 0.2 is already a strong overlap
            reasons.append(f"{len(th_refs & ex_refs)} shared references")
    return round(score, 2), reasons


def link_all(papers: dict[str, dict], refs: dict[str, list[str]]) -> int:
    """Populate ``related_papers`` for all papers in place. Returns number of links."""
    L = config.LINKING
    refsets = {k: set(v) for k, v in refs.items()}
    recid_to_id = {p["inspire_id"]: pid for pid, p in papers.items() if p.get("inspire_id")}

    experiments = [p for p in papers.values() if p["type"] == "experiment"]
    theories = [p for p in papers.values() if p["type"] != "experiment"]

    # inverted index on observables -> experiment papers, to avoid O(N^2) on everything
    by_obs = defaultdict(list)
    for ex in experiments:
        for o in ex["observables"]:
            by_obs[o].append(ex)
    ex_by_recid = {ex["inspire_id"]: ex for ex in experiments if ex.get("inspire_id")}

    candidates: dict[str, dict[str, tuple]] = defaultdict(dict)
    for th in theories:
        pool = {}
        for o in th["observables"]:
            for ex in by_obs[o]:
                pool[ex["id"]] = ex
        for rid in refsets.get(th["id"], ()):  # cited experimental papers
            if rid in ex_by_recid:
                pool[ex_by_recid[rid]["id"]] = ex_by_recid[rid]
        for ex in pool.values():
            s, reasons = score_pair(th, ex, refsets, recid_to_id)
            if s >= L["min_score"]:
                candidates[th["id"]][ex["id"]] = (s, reasons)
                candidates[ex["id"]][th["id"]] = (s, reasons)

    n = 0
    for pid, p in papers.items():
        best = sorted(candidates.get(pid, {}).items(), key=lambda kv: -kv[1][0])[:L["max_links"]]
        p["related_papers"] = [{"id": oid, "score": s, "reasons": r} for oid, (s, r) in best]
        n += len(p["related_papers"])
    log.info("Linking: %d theory-like, %d experiment papers, %d links stored",
             len(theories), len(experiments), n)
    return n
