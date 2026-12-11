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


def score_pair(th: dict, ex: dict, refs: dict[str, set]):
    """Full score + human-readable reasons for one theory/experiment pair."""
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
    """Populate ``related_papers`` for all papers in place. Returns number of links.

    Two-stage for speed on large archives: a cheap pre-score (shared observables,
    systems, citations) picks the best ``prefilter_top`` candidates per theory
    paper, then the full score with reasons is computed only for those.
    """
    L = config.LINKING
    gap = L["max_age_gap_years"]
    top_k = L.get("prefilter_top", 30)
    refsets = {k: set(v) for k, v in refs.items()}

    experiments = [p for p in papers.values() if p["type"] == "experiment"]
    theories = [p for p in papers.values() if p["type"] != "experiment"]
    sys_sets = {p["id"]: frozenset(p["systems"]) for p in papers.values()}

    # inverted index: observable -> year -> experiment papers
    by_obs: dict[str, dict[int, list]] = defaultdict(lambda: defaultdict(list))
    for ex in experiments:
        y = _year(ex)
        for o in ex["observables"]:
            by_obs[o][y].append(ex)
    ex_by_recid = {ex["inspire_id"]: ex for ex in experiments if ex.get("inspire_id")}
    recid_cited_by: dict[str, set] = defaultdict(set)   # recid -> experiments whose references include it
    for ex in experiments:
        for rid in refsets.get(ex["id"], ()):
            recid_cited_by[rid].add(ex["id"])

    candidates: dict[str, dict[str, tuple]] = defaultdict(dict)
    for th in theories:
        ty = _year(th)
        pre: dict[str, float] = defaultdict(float)
        pool: dict[str, dict] = {}
        for o in th["observables"]:
            for y, exs in by_obs[o].items():
                if abs(y - ty) > gap:
                    continue
                for ex in exs:
                    pre[ex["id"]] += L["w_observable"]
                    pool[ex["id"]] = ex
        cited = set()
        for rid in refsets.get(th["id"], ()):        # theory cites experiment
            ex = ex_by_recid.get(rid)
            if ex:
                cited.add(ex["id"]); pool[ex["id"]] = ex
        if th.get("inspire_id"):                      # experiment cites theory
            for eid in recid_cited_by.get(th["inspire_id"], ()):
                cited.add(eid); pool[eid] = papers[eid]
        for eid in cited:
            pre[eid] += L["w_cites"]
        if not pool:
            continue
        th_sys = sys_sets[th["id"]]
        if th_sys:
            for eid in pre:
                pre[eid] += L["w_system"] * len(th_sys & sys_sets[eid])
        best = sorted(pre.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]  # id tie-break: deterministic
        for eid, _ in best:
            ex = pool[eid]
            s, reasons = score_pair(th, ex, refsets)
            if s >= L["min_score"]:
                candidates[th["id"]][eid] = (s, reasons)
                candidates[eid][th["id"]] = (s, reasons)

    n = 0
    for pid, p in papers.items():
        best = sorted(candidates.get(pid, {}).items(), key=lambda kv: (-kv[1][0], kv[0]))[:L["max_links"]]
        p["related_papers"] = [{"id": oid, "score": s, "year": _year(papers[oid]) or None, "reasons": r}
                               for oid, (s, r) in best]
        n += len(p["related_papers"])
    log.info("Linking: %d theory-like, %d experiment papers, %d links stored",
             len(theories), len(experiments), n)
    return n
