/* =========================================================================
   Heavy-Ion Physics Hub — front-end (vanilla JS, no build step)

   Data files (produced by scripts/fetch_papers.py):
     data/meta.json           filter definitions, counts, list of year shards, timestamps
     data/index/<year>.json   light records (loaded at start-up, newest year first)
     data/store/<year>.json   full records (loaded on demand: abstract, BibTeX, link reasons)
     data/starter_guide.json  "Start Here" content (hand-edited)

   Views (hash routes):  #feed?…filters…   #paper/<id>   #start   #about
   Sections below:  config · state · utils · data · filters · rendering ·
                    paper view · start guide · footer · router · init
   ========================================================================= */
(() => {
  "use strict";

  // ------------------------------------------------------------------ config
  const CONFIG = {
    pageSize: 25,
    dataPaths: {
      meta: "data/meta.json",
      guide: "data/starter_guide.json",
      index: (year) => `data/index/${year}.json`, // light records, loaded at start-up (newest year first)
      store: (year) => `data/store/${year}.json`, // full records, loaded on demand (abstract, BibTeX, link reasons)
    },
    initialShards: 2,      // year files loaded before the first render; the rest load in the background
    shardConcurrency: 4,
    maxAuthorsShown: 6,
    newBadgeDays: 2,          // "NEW" badge: first seen within N days of the last daily update…
    newBadgeSubmittedDays: 4, // …and submitted within N days of the newest paper
    typeLabels: { theory: "Theory", experiment: "Experiment", phenomenology: "Phenomenology", review: "Review" },
    // which paper types each Type button matches
    typeGroups: { all: null, theory: ["theory", "phenomenology"], experiment: ["experiment"], review: ["phenomenology", "review"] },
    // "Relevance to my research" bar (scores come from scripts/hic/config.py: RESEARCH_TOPICS)
    research: {
      levels: [75, 50, 25],     // bar colour steps: high / medium / low (below = minimal)
      topicsOnCard: 3,          // matched topics listed under the bar on feed cards (all in single-paper view)
    },
  };

  const DEFAULT_FILTERS = () => ({
    range: "all", type: "all", fac: new Set(), exp: new Set(), sub: new Set(),
    q: "", sort: "date", pub: false, linked: false, ms: false, rel: 0,
  });

  // ------------------------------------------------------------------ state
  const state = {
    papers: [], byId: new Map(), meta: {}, guide: null,
    filters: DEFAULT_FILTERS(), results: [], shown: 0,
    shardsTotal: 0, shardsLoaded: 0, loadingDone: false,
    allLoaded: Promise.resolve(), // resolves when every year index has loaded
    details: new Map(),           // year -> Promise<Map(id -> full record)>
  };

  // ------------------------------------------------------------------ utils
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  const DAY = 86400000;
  const parseDate = (s) => (s ? new Date(s + (s.length === 10 ? "T00:00:00Z" : "")) : null);
  const fmtDate = (s) => {
    const d = parseDate(s);
    return d && !isNaN(d) ? d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" }) : "";
  };
  const fmtDateTime = (s) => {
    const d = parseDate(s);
    return d && !isNaN(d) ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC" : "never";
  };
  const domId = (id) => "p-" + id.replace(/[^a-zA-Z0-9]/g, "_");

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => (el.hidden = true), 2200);
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = Object.assign(document.createElement("textarea"), { value: text });
      ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      document.execCommand("copy"); ta.remove();
    }
  }

  function renderMath(el) {
    if (!window.renderMathInElement || !el) return;
    try {
      window.renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: false },
          { left: "$", right: "$", display: false },
          { left: "\\(", right: "\\)", display: false },
        ],
        throwOnError: false,
        ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "button", "select", "input"],
      });
    } catch (e) { /* malformed LaTeX: leave raw text */ }
  }

  // ------------------------------------------------------------------ data
  async function fetchJSON(path) {
    const r = await fetch(path, { cache: "no-cache" });
    if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
    return r.json();
  }

  // Same rule as scripts/hic/store.py:shard_key
  const shardOf = (p) => (/^\d{4}/.test(p.submitted || "") ? p.submitted.slice(0, 4) : "undated");

  function urlsFor(p) {
    const u = {};
    if (p.arxiv_id) { u.abs = `https://arxiv.org/abs/${p.arxiv_id}`; u.pdf = `https://arxiv.org/pdf/${p.arxiv_id}`; }
    if (p.doi) u.doi = `https://doi.org/${p.doi}`;
    if (p.inspire_id) u.inspire = `https://inspirehep.net/literature/${p.inspire_id}`;
    return u;
  }

  function addPapers(list) {
    for (const p of list) {
      p._hay = [p.title, (p.authors || []).join(" "), (p.collaborations || []).join(" "), p.arxiv_id, p.doi, p.journal_ref, p.id]
        .join(" ").toLowerCase();
      p._date = parseDate(p.submitted)?.getTime() || 0;
      p._exps = new Set([...(p.experiments || []), ...(p.mentioned_experiments || [])]);
      p.urls = urlsFor(p);
      if (!state.byId.has(p.id)) state.papers.push(p);
      state.byId.set(p.id, p);
    }
  }

  /** Load meta + the newest year files; the remaining years stream in afterwards. */
  async function loadData() {
    state.meta = await fetchJSON(CONFIG.dataPaths.meta);
    const years = (state.meta.shards || []).map((s) => s.year); // newest first
    state.shardsTotal = years.length;
    const loadShard = async (y) => {
      addPapers(await fetchJSON(CONFIG.dataPaths.index(y)));
      state.shardsLoaded++;
    };
    await Promise.all(years.slice(0, CONFIG.initialShards).map(loadShard));
    const rest = years.slice(CONFIG.initialShards);
    if (!rest.length) { state.loadingDone = true; return; }
    state.allLoaded = (async () => {
      let i = 0;
      const worker = async () => {
        while (i < rest.length) {
          const y = rest[i++];
          try { await loadShard(y); } catch (e) { console.warn("shard", y, e); state.shardsLoaded++; }
          refreshAfterLoad();
        }
      };
      await Promise.all(Array.from({ length: CONFIG.shardConcurrency }, worker));
      state.loadingDone = true;
      refreshAfterLoad();
    })();
  }

  /** Full record (abstract, BibTeX, link reasons…) from data/store/<year>.json, cached per year. */
  async function ensureDetails(p) {
    if (p._full) return p;
    const y = shardOf(p);
    if (!state.details.has(y)) {
      state.details.set(y, fetchJSON(CONFIG.dataPaths.store(y))
        .then((list) => new Map(list.map((x) => [x.id, x])))
        .catch((e) => { state.details.delete(y); throw e; }));
    }
    const full = (await state.details.get(y)).get(p.id);
    if (full) {
      for (const k of ["abstract", "bibtex", "authors", "type_reason", "observables", "related_papers", "comment", "texkey"]) {
        if (full[k] !== undefined) p[k] = full[k];
      }
    }
    p._full = true;
    return p;
  }

  // ------------------------------------------------------------------ filters: URL <-> state
  function filtersToQuery(f) {
    const q = new URLSearchParams();
    if (f.range !== "all") q.set("range", f.range);
    if (f.type !== "all") q.set("type", f.type);
    if (f.fac.size) q.set("fac", [...f.fac].join(","));
    if (f.exp.size) q.set("exp", [...f.exp].join(","));
    if (f.sub.size) q.set("sub", [...f.sub].join(","));
    if (f.q) q.set("q", f.q);
    if (f.sort !== "date") q.set("sort", f.sort);
    if (f.pub) q.set("pub", "1");
    if (f.linked) q.set("linked", "1");
    if (f.ms) q.set("ms", "1");
    if (f.rel) q.set("rel", String(f.rel));
    const s = q.toString();
    return s ? "?" + s : "";
  }

  function queryToFilters(qs) {
    const q = new URLSearchParams(qs);
    const f = DEFAULT_FILTERS();
    const set = (k) => new Set((q.get(k) || "").split(",").filter(Boolean));
    f.range = q.get("range") || "all";
    f.type = q.get("type") || "all";
    f.fac = set("fac"); f.exp = set("exp"); f.sub = set("sub");
    f.q = q.get("q") || "";
    f.sort = q.get("sort") || "date";
    f.pub = q.get("pub") === "1"; f.linked = q.get("linked") === "1"; f.ms = q.get("ms") === "1";
    f.rel = Math.max(0, Math.min(100, parseInt(q.get("rel"), 10) || 0));
    return f;
  }

  function syncUrl() {
    const url = "#feed" + filtersToQuery(state.filters);
    if (location.hash !== url) history.replaceState(null, "", url);
  }

  // ------------------------------------------------------------------ filters: UI
  function buildFilterUI() {
    const m = state.meta;
    const chip = (group, item) =>
      `<button type="button" class="chip${item.count ? "" : " zero"}" data-group="${group}" data-value="${esc(item.key)}" aria-pressed="false">${esc(item.label)}<span class="n">${item.count ?? ""}</span></button>`;
    $("#f-facilities").innerHTML = (m.facilities || []).map((x) => chip("fac", x)).join("");
    $("#f-experiments").innerHTML = (m.experiments || []).map((x) => chip("exp", x)).join("");
    $("#f-subfields").innerHTML = (m.subfields || []).map((x) => chip("sub", x)).join("");

    $$(".chips").forEach((box) => box.addEventListener("click", (e) => {
      const b = e.target.closest(".chip");
      if (!b) return;
      const s = state.filters[b.dataset.group];
      s.has(b.dataset.value) ? s.delete(b.dataset.value) : s.add(b.dataset.value);
      applyFilters();
    }));
    for (const [id, key] of [["#f-range", "range"], ["#f-type", "type"]]) {
      $(id).addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        state.filters[key] = b.dataset.value;
        applyFilters();
      });
    }
    $("#f-rel").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      state.filters.rel = Number(b.dataset.value);
      applyFilters();
    });
    const relLabel = state.meta.research?.label || "Relevance to my research";
    $("#rel-legend").textContent = relLabel;
    $("#sort option[value=research]").textContent = `Most relevant (${relLabel})`;
    for (const [id, key] of [["#f-published", "pub"], ["#f-linked", "linked"], ["#f-milestone", "ms"]]) {
      $(id).addEventListener("change", (e) => { state.filters[key] = e.target.checked; applyFilters(); });
    }
    $("#sort").addEventListener("change", (e) => { state.filters.sort = e.target.value; applyFilters(); });
    $("#search").addEventListener("input", debounce((e) => { state.filters.q = e.target.value.trim(); applyFilters(); }, 120));
    $("#reset-filters").addEventListener("click", () => { state.filters = DEFAULT_FILTERS(); applyFilters(); });
    $("#filters-toggle").addEventListener("click", (e) => {
      const open = $("#filters").classList.toggle("open");
      e.currentTarget.setAttribute("aria-expanded", open);
    });
    $("#active-filters").addEventListener("click", (e) => {
      const b = e.target.closest(".chip");
      if (!b) return;
      const { group, value } = b.dataset;
      if (group === "q") state.filters.q = "";
      else if (["range", "type"].includes(group)) state.filters[group] = "all";
      else if (["pub", "linked", "ms"].includes(group)) state.filters[group] = false;
      else if (group === "rel") state.filters.rel = 0;
      else state.filters[group].delete(value);
      applyFilters();
    });
  }

  function reflectFilterUI() {
    const f = state.filters;
    $$("#f-range button").forEach((b) => b.setAttribute("aria-checked", b.dataset.value === f.range));
    $$("#f-type button").forEach((b) => b.setAttribute("aria-checked", b.dataset.value === f.type));
    $$("#f-rel button").forEach((b) => b.setAttribute("aria-checked", Number(b.dataset.value) === f.rel));
    $$(".chips .chip").forEach((b) => b.setAttribute("aria-pressed", f[b.dataset.group].has(b.dataset.value)));
    $("#f-published").checked = f.pub; $("#f-linked").checked = f.linked; $("#f-milestone").checked = f.ms;
    $("#sort").value = f.sort;
    if ($("#search").value.trim() !== f.q) $("#search").value = f.q;

    const latest = latestCutoff();
    $("#range-hint").textContent = f.range === "today" && latest
      ? `Newest arXiv batch: submitted since ${fmtDate(new Date(latest).toISOString().slice(0, 10))}` : "";

    // active filter pills
    const label = (group, key) => (state.meta[{ fac: "facilities", exp: "experiments", sub: "subfields" }[group]] || []).find((x) => x.key === key)?.label || key;
    const pills = [];
    const rangeLabels = { today: "Latest", week: "Past week", month: "Past month", year: "Past year" };
    if (f.range !== "all") pills.push(["range", f.range, rangeLabels[f.range]]);
    if (f.type !== "all") pills.push(["type", f.type, $(`#f-type button[data-value="${f.type}"]`)?.textContent]);
    for (const g of ["fac", "exp", "sub"]) f[g].forEach((v) => pills.push([g, v, label(g, v)]));
    if (f.q) pills.push(["q", f.q, `“${f.q}”`]);
    if (f.pub) pills.push(["pub", "1", "Published"]);
    if (f.linked) pills.push(["linked", "1", "Has links"]);
    if (f.ms) pills.push(["ms", "1", "Milestones"]);
    if (f.rel) pills.push(["rel", String(f.rel), `Relevance ≥ ${f.rel}%`]);
    $("#active-filters").innerHTML = pills.map(([g, v, l]) =>
      `<button type="button" class="chip" data-group="${g}" data-value="${esc(v)}" title="Remove filter">${esc(l)} ✕</button>`).join("");
  }

  function latestCutoff() {
    const latest = parseDate(state.meta.latest_submission || state.papers[0]?.submitted);
    return latest ? latest.getTime() - DAY : 0; // newest announcement covers ~2 submission dates
  }

  // ------------------------------------------------------------------ filtering
  function matches(p, f, ctx) {
    if (ctx.minDate && p._date < ctx.minDate) return false;
    if (ctx.types && !ctx.types.includes(p.type)) return false;
    if (f.pub && !p.doi) return false;
    if (f.linked && !(p.related_papers || []).length) return false;
    if (f.ms && !p.milestone) return false;
    if (f.rel && (p.research || 0) < f.rel) return false;
    if (f.fac.size && !(p.facilities || []).some((x) => f.fac.has(x))) return false;
    if (f.exp.size && ![...f.exp].some((x) => p._exps.has(x))) return false;
    if (f.sub.size && !(p.subfields || []).some((x) => f.sub.has(x))) return false;
    if (ctx.tokens.length && !ctx.tokens.every((t) => p._hay.includes(t))) return false;
    return true;
  }

  function computeResults() {
    const f = state.filters;
    const now = Date.now();
    const minDate = { today: latestCutoff(), week: now - 7 * DAY, month: now - 31 * DAY, year: now - 366 * DAY }[f.range] || 0;
    // arXiv IDs typed with "arXiv:" prefix or doi.org URLs still match
    const tokens = f.q.toLowerCase().replace(/arxiv:|https?:\/\/(dx\.)?doi\.org\//g, "").split(/\s+/).filter(Boolean);
    const ctx = { minDate, types: CONFIG.typeGroups[f.type], tokens };
    let res = state.papers.filter((p) => matches(p, f, ctx));
    const sorters = {
      date: (a, b) => b._date - a._date,
      cited: (a, b) => (b.citation_count ?? -1) - (a.citation_count ?? -1) || b._date - a._date,
      links: (a, b) => (b.related_papers?.length || 0) - (a.related_papers?.length || 0) || b._date - a._date,
      research: (a, b) => (b.research || 0) - (a.research || 0) || b._date - a._date,
    };
    res.sort(sorters[f.sort] || sorters.date);
    return res;
  }

  function countText(n) {
    const more = state.loadingDone ? "" : ` · loading archive ${state.shardsLoaded}/${state.shardsTotal} years…`;
    return `${n.toLocaleString()} paper${n === 1 ? "" : "s"}${more}`;
  }

  // Called while older years stream in. If the visible cards are unchanged
  // (typical for "newest first"), just extend the result list silently.
  const refreshAfterLoad = debounce(() => {
    $("#brand-stats").textContent = `${state.papers.length.toLocaleString()} papers · Theory ↔ Experiment linked`;
    if ($("#view-feed").hidden) return;
    const res = computeResults();
    const same = state.shown > 0 && state.results.slice(0, state.shown).every((p, i) => res[i] === p);
    if (same) {
      state.results = res;
      $("#result-count").textContent = countText(res.length);
      $("#load-more").hidden = state.shown >= res.length;
    } else {
      applyFilters({ keepScroll: true });
    }
  }, 250);

  function applyFilters({ keepScroll = false } = {}) {
    const f = state.filters;
    const res = computeResults();
    state.results = res;
    state.shown = 0;
    $("#paper-list").innerHTML = "";
    reflectFilterUI();
    syncUrl();
    const n = res.length;
    $("#result-count").textContent = countText(n);
    if (!n && state.loadingDone) {
      $("#paper-list").innerHTML = `<div class="empty"><p><strong>No papers match these filters.</strong></p><p>Try a wider date range or <button type="button" class="link-btn" id="empty-reset">reset all filters</button>.</p></div>`;
      $("#empty-reset").onclick = () => { state.filters = DEFAULT_FILTERS(); applyFilters(); };
    }
    renderMore();
    if (!keepScroll && document.activeElement !== $("#search")) window.scrollTo({ top: 0 });
  }

  function renderMore() {
    const next = state.results.slice(state.shown, state.shown + CONFIG.pageSize);
    if (next.length) {
      const frag = document.createElement("div");
      frag.innerHTML = next.map((p) => cardHTML(p)).join("");
      const nodes = [...frag.children];
      $("#paper-list").append(...nodes);
      nodes.forEach(renderMath);
      state.shown += next.length;
    }
    $("#load-more").hidden = state.shown >= state.results.length;
  }

  // ------------------------------------------------------------------ rendering
  function authorsText(p) {
    const a = p.authors || [];
    const total = Math.max(p.author_count || 0, a.length);
    const collab = (p.collaborations || []).filter(Boolean);
    if (collab.length && total > CONFIG.maxAuthorsShown) {
      const first = a.find((x) => !/collaboration/i.test(x));
      return `${esc(collab.join(", "))} Collaboration${collab.length > 1 ? "s" : ""}` +
        (first ? ` · ${esc(first)} et al.` : "") + ` (${total.toLocaleString()} authors)`;
    }
    const shown = a.slice(0, CONFIG.maxAuthorsShown).map(esc).join(", ");
    return total > CONFIG.maxAuthorsShown ? `${shown} et al. (${total} authors)` : shown;
  }

  // "NEW" = picked up by a recent daily run AND recently submitted (so a big backfill isn't all "new")
  function isNew(p) {
    const last = parseDate((state.meta.last_daily_update || "").slice(0, 10));
    const seen = parseDate(p.first_seen);
    const newest = parseDate(state.meta.latest_submission);
    if (!last || !seen || !newest) return false;
    return last - seen <= CONFIG.newBadgeDays * DAY && newest - p._date <= CONFIG.newBadgeSubmittedDays * DAY;
  }

  const subLabel = (k) => (state.meta.subfields || []).find((x) => x.key === k)?.label || k;
  const obsLabel = (k) => (state.meta.observables || {})[k] || k;
  const topicLabel = (k) => (state.meta.research?.topics || {})[k] || k;

  /** Percentage bar: how close this paper is to my research (Hydro / MHD / causality & stability). */
  function researchBarHTML(p, { allTopics = false } = {}) {
    const pct = p.research || 0;
    const [hi, mid, lo] = CONFIG.research.levels;
    const lvl = pct >= hi ? "high" : pct >= mid ? "mid" : pct >= lo ? "low" : "min";
    const topics = (p.research_topics || []).map(topicLabel);
    const shown = allTopics ? topics : topics.slice(0, CONFIG.research.topicsOnCard);
    const label = state.meta.research?.label || "Relevance to my research";
    const tip = `${label}: ${pct}%` + (topics.length ? ` — matched: ${topics.join(", ")}` : " — no matching topics");
    return `<div class="relbar lvl-${lvl}" title="${esc(tip)}">
        <span class="relbar-label">${esc(label)}</span>
        <span class="relbar-track" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><span class="relbar-fill" style="width:${pct}%"></span></span>
        <span class="relbar-val">${pct}%</span>
        ${shown.length ? `<span class="relbar-topics">${esc(shown.join(" · "))}${topics.length > shown.length ? " …" : ""}</span>` : ""}
      </div>`;
  }

  function linkButtons(p, { compact = false } = {}) {
    const u = p.urls || {};
    const b = [];
    if (u.abs) b.push(`<a class="btn" href="${esc(u.abs)}" target="_blank" rel="noopener">arXiv</a>`);
    if (u.pdf) b.push(`<a class="btn pdf" href="${esc(u.pdf)}" target="_blank" rel="noopener">PDF</a>`);
    if (u.doi) b.push(`<a class="btn doi" href="${esc(u.doi)}" target="_blank" rel="noopener" title="${esc(p.doi)}">DOI</a>`);
    if (u.inspire && !compact) b.push(`<a class="btn" href="${esc(u.inspire)}" target="_blank" rel="noopener">INSPIRE</a>`);
    return b.join("");
  }

  function cardHTML(p, { open = false } = {}) {
    const t = p.type || "theory";
    const links = p.related_papers || [];
    const metaBadges = [
      `<span class="badge t-${t}">${CONFIG.typeLabels[t] || t}</span>`,
      p.milestone ? `<span class="badge milestone" title="Landmark paper">★ Milestone</span>` : "",
      isNew(p) ? `<span class="badge new">New</span>` : "",
      ...(p.experiments || []).slice(0, 2).map((c) => `<span class="badge collab">${esc(c)}</span>`),
      p.primary_category ? `<span class="badge cat">${esc(p.primary_category)}</span>` : "",
      p.arxiv_id ? `<span>arXiv:${esc(p.arxiv_id)}</span>` : "",
    ].join("");
    const pub = [];
    if (p.journal_ref) pub.push(`<span class="journal">${esc(p.journal_ref)}</span>`);
    else if (p.arxiv_id) pub.push(`<span class="muted">Preprint</span>`);
    if (p.citation_count != null) pub.push(`<span class="muted">cited by ${p.citation_count.toLocaleString()}</span>`);
    const tags = [
      ...(p.subfields || []).map((s) => `<button type="button" class="tag" data-sub="${esc(s)}" title="Filter by this subfield">${esc(subLabel(s))}</button>`),
      ...(p.systems || []).map((s) => `<span class="tag sys">${esc(s)}</span>`),
      ...(p.energies || []).slice(0, 3).map((s) => `<span class="tag sys">${esc(s)}</span>`),
    ].join("");
    const linkBtn = links.length
      ? `<button type="button" class="btn links" data-action="links" aria-expanded="${open}">Linked ${t === "experiment" ? "theory" : "experiment"} papers <span class="count">${links.length}</span></button>`
      : "";
    return `
      <article class="card t-${t}" id="${domId(p.id)}" data-id="${esc(p.id)}">
        <div class="card-meta">${metaBadges}<span class="date" title="First submitted">${fmtDate(p.submitted)}</span></div>
        <h3><a href="#paper/${encodeURIComponent(p.id)}">${esc(p.title)}</a></h3>
        <div class="authors">${authorsText(p)}</div>
        ${researchBarHTML(p, { allTopics: open })}
        ${pub.length ? `<div class="pubinfo">${pub.join(" · ")}</div>` : ""}
        ${tags ? `<div class="tags">${tags}</div>` : ""}
        <details class="abstract"${open ? " open" : ""}><summary>Abstract</summary><p class="abs-text">${p._full ? esc(p.abstract || "No abstract available.") : "Loading…"}</p></details>
        <div class="actions">
          ${linkButtons(p)}
          <button type="button" class="btn" data-action="bibtex" title="Copy BibTeX to clipboard">Copy BibTeX</button>
          ${linkBtn}
        </div>
        <div class="drawer" ${open ? "" : "hidden"}>${open ? drawerHTML(p) : ""}</div>
      </article>`;
  }

  function drawerHTML(p) {
    const links = p.related_papers || [];
    const counterpart = p.type === "experiment" ? "Theory / phenomenology papers" : "Experimental measurements";
    const items = links.map((l) => {
      const q = state.byId.get(l.id);
      if (!q) return "";
      const qt = q.type || "theory";
      return `<li class="linked">
          <span class="badge t-${qt}">${CONFIG.typeLabels[qt]}</span>
          <a class="lt" href="#paper/${encodeURIComponent(q.id)}">${esc(q.title)}</a>
          <span class="score" title="Match score">${l.score}</span>
          <span class="why"><span class="sub">${esc((q.experiments || []).join(", ") || (q.authors || [])[0] || "")} · ${fmtDate(q.submitted)}</span><br>Why linked: ${esc((l.reasons || []).join("; "))}</span>
        </li>`;
    }).join("");
    return `<h4>${counterpart} linked to this paper</h4><ul>${items}</ul>`;
  }

  // card-level actions (event delegation; works in feed and single-paper view)
  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-action], .tag[data-sub]");
    if (!btn) return;
    const card = btn.closest(".card");
    const p = card && state.byId.get(card.dataset.id);
    if (btn.matches(".tag[data-sub]")) {
      state.filters = DEFAULT_FILTERS();
      state.filters.sub.add(btn.dataset.sub);
      location.hash = "#feed" + filtersToQuery(state.filters);
      return;
    }
    if (!p) return;
    if (btn.dataset.action === "bibtex") {
      try { await ensureDetails(p); } catch { toast("Could not load BibTeX — try again"); return; }
      await copyText(p.bibtex || "");
      toast("BibTeX copied to clipboard");
    } else if (btn.dataset.action === "links") {
      const drawer = $(".drawer", card);
      const open = drawer.hidden;
      drawer.hidden = !open;
      btn.setAttribute("aria-expanded", open);
      if (open && !drawer.dataset.ready) {
        drawer.innerHTML = `<p class="muted small">Loading linked papers…</p>`;
        try { await Promise.all([ensureDetails(p), state.allLoaded]); } catch { drawer.innerHTML = `<p class="muted small">Could not load links.</p>`; return; }
        drawer.innerHTML = drawerHTML(p);
        drawer.dataset.ready = "1";
        renderMath(drawer);
      }
    }
  });

  // Lazy abstracts: fetch the year's full records the first time an abstract is opened.
  document.addEventListener("toggle", async (e) => {
    const det = e.target;
    if (!det.matches?.("details.abstract") || !det.open) return;
    const card = det.closest(".card");
    const p = card && state.byId.get(card.dataset.id);
    const box = $(".abs-text", det);
    if (!p || !box || box.dataset.ready) return;
    try { await ensureDetails(p); } catch { box.textContent = "Could not load the abstract — try again."; return; }
    box.textContent = p.abstract || "No abstract available.";
    box.dataset.ready = "1";
    renderMath(box);
  }, true);

  // Warm the cache when the pointer approaches BibTeX/links buttons, so the
  // clipboard write happens quickly after the click (browsers require that).
  document.addEventListener("pointerover", (e) => {
    const btn = e.target.closest?.('[data-action="bibtex"], [data-action="links"]');
    const p = btn && state.byId.get(btn.closest(".card")?.dataset.id);
    if (p && !p._full) ensureDetails(p).catch(() => {});
  });

  // ------------------------------------------------------------------ single paper view
  async function showPaper(id) {
    const box = $("#paper-detail");
    box.innerHTML = `<p class="muted">Loading…</p>`;
    if (!state.byId.has(id)) await state.allLoaded;
    const p = state.byId.get(id);
    if (p) {
      try { await Promise.all([ensureDetails(p), state.allLoaded]); } catch { /* show what we have */ }
    }
    if (route.current !== `paper/${id}`) return; // user navigated away meanwhile
    if (!p) {
      box.innerHTML = `<div class="empty">Paper <code>${esc(id)}</code> is not in the archive.</div>`;
      return;
    }
    document.title = `${p.title.replace(/\$/g, "")} · Heavy-Ion Physics Hub`;
    box.innerHTML = cardHTML(p, { open: true }).replace('<div class="drawer" ', '<div class="drawer" data-ready="1" ') +
      (p.type_reason ? `<p class="muted small">Classified as <strong>${CONFIG.typeLabels[p.type]}</strong>: ${esc(p.type_reason)}.
        ${(p.observables || []).length ? `Observables detected: ${esc(p.observables.map(obsLabel).join(", "))}.` : ""}</p>` : "") +
      (p.bibtex ? `<details class="abstract"><summary>BibTeX</summary><pre class="formulas">${esc(p.bibtex)}</pre></details>` : "");
    renderMath(box);
    const card = $(".card", box);
    card.classList.add("flash");
    window.scrollTo({ top: 0 });
  }

  // ------------------------------------------------------------------ start guide
  function resourceButtons(r) {
    const b = [];
    if (r.arxiv) {
      b.push(`<a class="btn" href="https://arxiv.org/abs/${esc(r.arxiv)}" target="_blank" rel="noopener">arXiv</a>`);
      b.push(`<a class="btn pdf" href="https://arxiv.org/pdf/${esc(r.arxiv)}" target="_blank" rel="noopener">PDF</a>`);
    }
    if (r.doi) b.push(`<a class="btn doi" href="https://doi.org/${esc(r.doi)}" target="_blank" rel="noopener" title="${esc(r.doi)}">DOI</a>`);
    if (r.github) b.push(`<a class="btn primary" href="${esc(r.github)}" target="_blank" rel="noopener">GitHub</a>`);
    if (r.url) b.push(`<a class="btn" href="${esc(r.url)}" target="_blank" rel="noopener">Website</a>`);
    if (r.arxiv && state.byId.has(r.arxiv)) b.push(`<a class="btn ghost" href="#paper/${encodeURIComponent(r.arxiv)}" title="Open in this hub (with linked papers)">In hub</a>`);
    return b.join("");
  }

  const byline = (r) => [r.authors, r.year].filter(Boolean).map(esc).join(", ");

  async function showStart() {
    const box = $("#start-content");
    if (!state.guide) {
      try { state.guide = await fetchJSON(CONFIG.dataPaths.guide); }
      catch (e) { box.innerHTML = `<div class="empty">Could not load the starter guide (${esc(e.message)}).</div>`; return; }
    }
    const g = state.guide;
    const path = (g.learning_path || []).map((s) => `
      <li class="step" id="step-${s.step}">
        <span class="step-num">${s.step}</span>
        <div class="card">
          <h3>${esc(s.title)}</h3>
          <p>${esc(s.summary)}</p>
          ${(s.concepts || []).length ? `<div class="concepts">${s.concepts.map((c) => `<span>${esc(c)}</span>`).join("")}</div>` : ""}
          ${(s.formulas || []).length ? `<div class="formulas" aria-label="Key formulas">${s.formulas.map((f) => `<div>${esc(f)}</div>`).join("")}</div>` : ""}
          ${(s.resources || []).length ? `<ul class="res-list">${s.resources.map((r) => `
            <li class="res"><span class="rt">${esc(r.title)} <span class="ra">— ${byline(r)}</span></span><span class="res-actions">${resourceButtons(r)}</span></li>`).join("")}</ul>` : ""}
        </div>
      </li>`).join("");
    const cardGrid = (items) => `<div class="grid">${items.map((r) => `
      <div class="card"><h3>${esc(r.title)}</h3><div class="authors">${byline(r)}</div>
      ${r.note ? `<p class="note">${esc(r.note)}</p>` : ""}<div class="actions">${resourceButtons(r)}</div></div>`).join("")}</div>`;
    const sw = g.software || {};
    const pipe = (sw.pipeline || []).map((s, i) => `
      ${i ? `<div class="pipe-arrow" aria-hidden="true">→</div>` : ""}
      <div class="pipe"><div class="card"><span class="pipe-stage">${i + 1}. ${esc(s.stage)}</span><h3>${esc(s.name)}</h3><p>${esc(s.description)}</p><div class="actions">${resourceButtons(s)}</div></div></div>`).join("");
    const fw = (sw.frameworks || []).map((s) => `
      <div class="framework card"><span class="pipe-stage">End-to-end framework</span><h3>${esc(s.name)}</h3><p>${esc(s.description)}</p><div class="actions">${resourceButtons(s)}</div></div>`).join("");

    box.innerHTML = `
      <div class="start-hero">
        <h1 id="start-heading">${esc(g.intro?.title || "Start Here")}</h1>
        <p>${esc(g.intro?.text || "")}</p>
        <div class="toc">
          <a class="btn" href="#start" data-jump="sec-path">Learning path</a>
          <a class="btn" href="#start" data-jump="sec-reviews">Review papers</a>
          <a class="btn" href="#start" data-jump="sec-books">Textbooks</a>
          <a class="btn" href="#start" data-jump="sec-software">Simulation software</a>
        </div>
      </div>
      <h2 class="section-title" id="sec-path">Step-by-step learning path</h2>
      <ol class="path">${path}</ol>
      <h2 class="section-title" id="sec-reviews">Landmark review papers</h2>
      ${cardGrid(g.reviews || [])}
      <h2 class="section-title" id="sec-books">Essential textbooks</h2>
      ${cardGrid(g.textbooks || [])}
      <h2 class="section-title" id="sec-software">Open-source simulation pipeline</h2>
      <p class="muted">${esc(sw.description || "")}</p>
      <div class="pipeline">${pipe}</div>
      ${fw}`;
    $$("[data-jump]", box).forEach((a) => a.addEventListener("click", (e) => {
      e.preventDefault();
      document.getElementById(a.dataset.jump)?.scrollIntoView({ behavior: "smooth" });
    }));
    // "In hub" buttons need the whole archive: re-render once it has loaded
    if (!state.loadingDone && !showStart.waiting) {
      showStart.waiting = true;
      state.allLoaded.then(() => { showStart.waiting = false; if (!$("#view-start").hidden) showStart(); });
    }
  }

  // ------------------------------------------------------------------ footer / header stats
  function renderMetaInfo() {
    const m = state.meta;
    const total = m.total_papers || state.papers.length;
    const c = m.counts_by_type || {};
    $("#brand-stats").textContent = `${total.toLocaleString()} papers · Theory ↔ Experiment linked`;
    $("#timestamps").innerHTML =
      `Last daily update: <strong>${esc(fmtDateTime(m.last_daily_update))}</strong> · ` +
      `Last archive backfill: ${esc(fmtDateTime(m.last_backfill))} · ` +
      `Data generated: ${esc(fmtDateTime(m.generated_at))} · Newest submission: ${esc(fmtDate(m.latest_submission))}`;
    $("#about-stats").textContent =
      `Currently ${total.toLocaleString()} papers: ${c.experiment || 0} experiment, ${c.theory || 0} theory, ` +
      `${c.phenomenology || 0} phenomenology, ${c.review || 0} review; ${m.with_doi || 0} published with DOI; ` +
      `${m.with_links || 0} with Theory ↔ Experiment links.`;
  }

  // ------------------------------------------------------------------ router
  function route() {
    const hash = location.hash || "#feed";
    const [path, qs = ""] = hash.slice(1).split("?");
    const [view, ...rest] = path.split("/");
    route.current = view === "paper" ? `paper/${decodeURIComponent(rest.join("/"))}` : view;
    const name = ["feed", "paper", "start", "about"].includes(view) ? view : "feed";
    $$(".view").forEach((v) => (v.hidden = v.id !== `view-${name}`));
    $$(".main-nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === (name === "paper" ? "feed" : name)));
    document.title = "Heavy-Ion Physics Hub";
    if (name === "feed") {
      const f = queryToFilters(qs);
      const changed = filtersToQuery(f) !== filtersToQuery(state.filters) || !$("#paper-list").children.length;
      state.filters = f;
      if (changed) applyFilters();
    } else if (name === "paper") {
      showPaper(decodeURIComponent(rest.join("/")));
    } else if (name === "start") {
      showStart();
      window.scrollTo({ top: 0 });
    } else {
      window.scrollTo({ top: 0 });
    }
  }

  // ------------------------------------------------------------------ init
  function initTheme() {
    $("#theme-toggle").addEventListener("click", () => {
      const root = document.documentElement;
      const isDark = root.dataset.theme === "dark" ||
        (root.dataset.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
      root.dataset.theme = isDark ? "light" : "dark";
      localStorage.setItem("hic-theme", root.dataset.theme);
    });
  }

  function initInfiniteScroll() {
    $("#load-more").addEventListener("click", renderMore);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver((entries) => {
        if (entries[0].isIntersecting && !$("#view-feed").hidden && state.shown && state.shown < state.results.length) renderMore();
      }, { rootMargin: "600px" }).observe($("#list-sentinel"));
    }
  }

  async function init() {
    initTheme();
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !/input|textarea|select/i.test(document.activeElement.tagName)) {
        e.preventDefault();
        if (!location.hash.startsWith("#feed") && location.hash) location.hash = "#feed";
        $("#search").focus();
      }
    });
    try {
      await loadData();
    } catch (err) {
      const hint = location.protocol === "file:"
        ? "Browsers block loading data from <code>file://</code>. Serve the folder instead: <code>python3 -m http.server</code> and open <code>http://localhost:8000</code>."
        : esc(err.message);
      $("#paper-list").innerHTML = `<div class="empty"><p><strong>Could not load papers.</strong></p><p>${hint}</p></div>`;
      $("#timestamps").textContent = "";
      return;
    }
    buildFilterUI();
    renderMetaInfo();
    initInfiniteScroll();
    window.addEventListener("hashchange", route);
    route();
  }

  init();
})();
