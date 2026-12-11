"""
Central configuration for the Heavy-Ion Physics Hub data pipeline.

>>> THIS IS THE FILE TO EDIT when you want to change WHAT gets fetched or HOW
>>> papers are tagged / linked. The rest of the code reads everything from here.

Common edits
------------
* Add a search phrase ............ ARXIV_SEARCH_PHRASES / INSPIRE_SEARCH_PHRASES
* Add an experiment/collaboration  EXPERIMENTS
* Add a facility filter button ... FACILITIES   (appears in the website automatically)
* Add a subfield filter button ... SUBFIELDS    (appears in the website automatically)
* Add an observable for linking .. OBSERVABLES
* Add a landmark paper ........... MILESTONE_ARXIV_IDS
* Tune how strict linking is ..... LINKING

All regular expressions are case-insensitive unless stated otherwise.
"""

from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / ".cache" / "api"
STORE_DIR = DATA_DIR / "store"                  # full records, one file per year (master copy)
INDEX_DIR = DATA_DIR / "index"                  # light records per year, loaded by the website
LEGACY_PAPERS_FILE = DATA_DIR / "papers.json"   # old single-file format (auto-migrated)
META_FILE = DATA_DIR / "meta.json"              # filters + timestamps for website
REFERENCES_FILE = DATA_DIR / "references.json"  # INSPIRE reference lists (pipeline only)

# --------------------------------------------------------------------------- #
# HTTP / API etiquette
# --------------------------------------------------------------------------- #
USER_AGENT = "HeavyIonPhysicsHub/1.0 (static preprint aggregator; +https://github.com/)"
ARXIV_API = "https://export.arxiv.org/api/query"
INSPIRE_API = "https://inspirehep.net/api/literature"

ARXIV_MIN_DELAY_S = 3.5      # arXiv asks for >= 3 s between requests
INSPIRE_MIN_DELAY_S = 1.0    # INSPIRE allows ~15 req / 5 s; we stay far below
HTTP_TIMEOUT_S = 60
HTTP_MAX_RETRIES = 4
CACHE_TTL_HOURS = 20         # raw responses reused within this window (dev)

# --------------------------------------------------------------------------- #
# Search scope
# --------------------------------------------------------------------------- #
ARXIV_CATEGORIES = ["nucl-th", "nucl-ex", "hep-ph", "hep-ex"]

# Phrases sent to arXiv (searched in abstracts). Keep this list reasonably short:
# arXiv rejects very long queries. Results are re-filtered locally (RELEVANCE).
ARXIV_SEARCH_PHRASES = [
    "heavy-ion", "heavy ion", "quark-gluon plasma", "QGP",
    "nucleus-nucleus", "Pb-Pb", "Au+Au", "Au-Au", "Pb+Pb", "Xe-Xe", "isobar",
    "collective flow", "elliptic flow", "jet quenching", "chiral magnetic effect",
    "relativistic hydrodynamics", "Lambda polarization", "RHIC", "STAR Collaboration",
    "ALICE Collaboration", "HADES", "small systems", "QCD critical point",
]

# INSPIRE title phrases / collaborations used in --backfill mode.
INSPIRE_SEARCH_PHRASES = [
    "heavy ion", "heavy-ion", "quark gluon plasma", "quark-gluon plasma",
    "nucleus-nucleus", "Pb-Pb", "Au+Au", "Au-Au", "Pb+Pb", "elliptic flow",
    "jet quenching", "chiral magnetic", "hydrodynamics", "collective flow",
]
# Collaborations whose *entire* output is heavy-ion physics (safe for `cn` search).
INSPIRE_HI_COLLABORATIONS = ["ALICE", "STAR", "PHENIX", "sPHENIX", "HADES", "PHOBOS", "BRAHMS", "CBM"]

# --------------------------------------------------------------------------- #
# Relevance filter (applied to every fetched record)
# A record is kept if sum(weights of matched patterns in title+abstract) >= RELEVANCE_THRESHOLD
# (title matches count double). Milestone papers always bypass the filter.
# --------------------------------------------------------------------------- #
RELEVANCE_PATTERNS = {
    r"heavy[- ]ion": 3,
    r"quark[- ]gluon plasma|\bQGP\b": 3,
    r"nucleus[- ]nucleus|nuclear collisions": 3,
    r"\b(Pb|Au|Xe|Cu|U|Ru|Zr|O|Ne|Ag|Ar)\s*[-+]\s*(Pb|Au|Xe|Cu|U|Ru|Zr|O|Ne|Ag|Sc)\b": 3,
    r"\b(p|d|He3|3He|He)\s*[-+]\s*(Pb|Au|Al)\b": 2,
    r"\b(PbPb|AuAu|XeXe|CuCu|OO|NeNe|RuRu|ZrZr|UU)\b": 3,
    r"\b(pPb|dAu|pAu|PbPb)\b": 2,
    r"\bJETSCAPE\b|medium response|jet[- ]medium|in[- ]medium (jet|parton)|hard probes": 2,
    r"isobar(ic)? (collisions?|run|nuclei|systems?|pairs?|ratios?)": 2,
    r"elliptic flow|collective flow|anisotropic flow|directed flow|triangular flow": 3,
    r"jet quenching|nuclear modification factor|\bR_?\{?AA\}?\b": 3,
    r"chiral magnetic|chiral vortical|anomalous (hydrodynamics|transport)|triangle anomal": 3,
    r"hot (and dense )?(QCD )?matter|QCD matter|quark matter|hot QCD|QCD medium|QCD plasma|strongly[- ]coupled plasma": 2,
    r"heavy[- ]quarks?.{0,50}(diffusion|drag|thermali[sz]|transport|medium|plasma)|quarkonium|quarkonia": 2,
    r"spin hydrodynamic|hydrodynami[sz]ation|attractor|Bjorken (flow|expansion)|\bTRENTo\b": 2,
    r"collectivity|collective (behaviou?r|effects|expansion|phenomena)": 2,
    r"(global|spin|hyperon|Lambda) polarization|spin alignment|vorticity": 2,
    r"relativistic (viscous )?hydrodynamic|viscous hydrodynamic": 2,
    r"\bRHIC\b|\bBES[- ]?II?\b|beam energy scan": 2,
    r"\b(ALICE|STAR|PHENIX|sPHENIX|HADES|NA61|NA49|CBM|PHOBOS|BRAHMS)\b": 2,
    r"centrality|Glauber": 2,
    r"QCD (phase diagram|critical point)|chiral (phase )?transition|deconfinement": 2,
    r"quarkonium suppression|J/\\?psi suppression|sequential (melting|suppression)": 2,
    r"strangeness enhancement|statistical hadroni[sz]ation": 2,
    r"hadronic transport|afterburner|\bUrQMD\b|\bSMASH\b|\bAMPT\b": 2,
    r"color glass condensate|glasma": 2,
    r"ultra[- ]?peripheral": 1,
    r"\bLHC\b": 0.5,
}
RELEVANCE_THRESHOLD = 4.0
RELEVANCE_CATEGORY_BONUS = {"nucl-th": 1.0, "nucl-ex": 1.0}   # added for the primary arXiv category

# --------------------------------------------------------------------------- #
# Experiments / collaborations
#   key -> {"pattern": regex used on authors/collaboration/abstract,
#           "facility": facility key it belongs to,
#           "heavy_ion_only": True if the collaboration is purely heavy-ion}
# --------------------------------------------------------------------------- #
EXPERIMENTS = {
    "ALICE":   {"pattern": r"\bALICE\b", "facility": "LHC"},
    "CMS":     {"pattern": r"\bCMS\b", "facility": "LHC"},
    "ATLAS":   {"pattern": r"\bATLAS\b", "facility": "LHC"},
    "LHCb":    {"pattern": r"\bLHCb\b", "facility": "LHC"},
    "STAR":    {"pattern": r"\bSTAR (Collaboration|experiment|detector|data|measurement)|\bThe STAR\b", "facility": "RHIC"},
    "PHENIX":  {"pattern": r"\bPHENIX\b", "facility": "RHIC"},
    "sPHENIX": {"pattern": r"\bsPHENIX\b", "facility": "RHIC"},
    "PHOBOS":  {"pattern": r"\bPHOBOS\b", "facility": "RHIC"},
    "BRAHMS":  {"pattern": r"\bBRAHMS\b", "facility": "RHIC"},
    "HADES":   {"pattern": r"\bHADES\b", "facility": "FAIR/GSI"},
    "CBM":     {"pattern": r"\bCBM\b", "facility": "FAIR/GSI"},
    "NA61/SHINE": {"pattern": r"\bNA61", "facility": "SPS"},
    "NA49":    {"pattern": r"\bNA49\b", "facility": "SPS"},
    "NA60":    {"pattern": r"\bNA60\b", "facility": "SPS"},
}

# --------------------------------------------------------------------------- #
# Facility filter buttons (shown on the website in this order).
#   "experiments": tagged if any of these experiments is tagged
#   "pattern": also tagged if this regex matches title/abstract
# --------------------------------------------------------------------------- #
FACILITIES = {
    "RHIC":     {"label": "RHIC", "experiments": ["STAR", "PHENIX", "sPHENIX", "PHOBOS", "BRAHMS"],
                 "pattern": r"\bRHIC\b|\bBES[- ]?II?\b|beam energy scan|sqrt.{0,20}200 ?GeV"},
    "LHC":      {"label": "LHC", "experiments": ["ALICE", "CMS", "ATLAS", "LHCb"],
                 "pattern": r"\bLHC\b|5\.02 ?TeV|2\.76 ?TeV|5\.36 ?TeV|5\.44 ?TeV"},
    "FAIR/GSI": {"label": "FAIR / CBM / HADES", "experiments": ["HADES", "CBM"],
                 "pattern": r"\bFAIR\b|\bSIS-?100\b|\bGSI\b"},
    "SPS":      {"label": "SPS / NA61", "experiments": ["NA61/SHINE", "NA49", "NA60"],
                 "pattern": r"\bSPS\b"},
    "NICA":     {"label": "NICA", "experiments": [], "pattern": r"\bNICA\b|\bMPD\b"},
    "EIC":      {"label": "EIC", "experiments": [], "pattern": r"\bEIC\b|electron[- ]ion collider"},
}
# Experiment buttons on the website (subset of EXPERIMENTS, in this order)
EXPERIMENT_FILTERS = ["STAR", "PHENIX", "sPHENIX", "ALICE", "CMS", "ATLAS", "LHCb", "HADES", "CBM", "NA61/SHINE"]

# --------------------------------------------------------------------------- #
# Subfield filter tags (shown on the website in this order).
# --------------------------------------------------------------------------- #
SUBFIELDS = {
    "hydro":       {"label": "Hydrodynamics & Flow",
                    "pattern": r"hydrodynamic|viscosit|collective flow|anisotropic flow|elliptic flow|\bv_?\{?[1-6]\}?\b|flow harmonic|shear|bulk viscos|Bayesian"},
    "jets":        {"label": "Jets & Energy Loss",
                    "pattern": r"\bjets?\b|jet quenching|energy loss|R_?\{?AA\}?|nuclear modification|dijet|hard probe"},
    "heavy_flavor": {"label": "Heavy Flavor & Quarkonia",
                    "pattern": r"heavy[- ]flavou?r|charm|bottom|beauty|\bD\^?0|\bD mesons?|\bB mesons?|quarkonium|quarkonia|J/\\?psi|charmonium|bottomonium|Upsilon|\\Upsilon"},
    "spin":        {"label": "Spin & Vorticity",
                    "pattern": r"polari[sz]ation|vorticity|spin alignment|spin hydrodynamics|\bspin\b"},
    "em_fields":   {"label": "EM Fields & Chiral Effects",
                    "pattern": r"magnetic field|electromagnetic field|chiral magnetic|chiral vortical|charge separation|\bCME\b|anomalous transport|ultra[- ]?peripheral|photon[- ]photon"},
    "small":       {"label": "Small Systems",
                    "pattern": r"small (collision )?systems?|\bp\s*[-+]\s*Pb\b|\bp\s*[-+]\s*Au\b|\bd\s*[-+]\s*Au\b|high[- ]multiplicity pp|proton-proton.{0,40}collectiv|\bO\s*[-+]\s*O\b|ridge"},
    "phase_diagram": {"label": "QCD Phase Diagram & Fluctuations",
                    "pattern": r"phase diagram|critical point|cumulant|fluctuations of (net|conserved)|net[- ]proton|chiral transition|deconfinement|baryon[- ]rich|equation of state"},
    "em_probes":   {"label": "Photons & Dileptons",
                    "pattern": r"dilepton|direct photon|thermal photon|electromagnetic probe|virtual photon"},
    "initial_state": {"label": "Initial State & Glauber",
                    "pattern": r"initial state|initial condition|Glauber|color glass|glasma|nuclear structure|nuclear deformation|saturation|\bTRENTo\b|nPDF"},
    "hadronization": {"label": "Hadronization & Femtoscopy",
                    "pattern": r"hadroni[sz]ation|coalescence|recombination|femtoscop|\bHBT\b|light nuclei|hypernucle|strangeness|statistical (hadronization|model)|freeze-?out|resonance"},
}

# --------------------------------------------------------------------------- #
# Classification: Theory / Experiment / Phenomenology / Review
# --------------------------------------------------------------------------- #
EXPERIMENTAL_CATEGORIES = {"nucl-ex", "hep-ex"}
THEORY_CATEGORIES = {"nucl-th", "hep-th", "gr-qc", "hep-lat"}
PHENO_CATEGORIES = {"hep-ph"}

REVIEW_PATTERN = (r"\b(a |an )?(review|overview|lectures?( notes)?|status report|white paper|"
                  r"perspective|introduction to|primer|summary of|pedagogical)\b")
# Review journals: papers published here are tagged "review"
REVIEW_JOURNAL_PATTERN = (r"Ann\.? ?Rev|Annu\.? ?Rev|Phys\.? ?Rept|Rept\.? ?Prog|Prog\.? ?Part\.? ?Nucl|"
                          r"Rev\.? ?Mod\.? ?Phys|Living Rev")
REVIEW_DOCUMENT_TYPES = {"review", "lectures", "book", "book chapter"}
# Abstract phrasing that typically indicates an experimental measurement
EXPERIMENT_TEXT_PATTERN = (r"\b(we (report|present) (the |a |new )?(first )?measurements?|"
                           r"(is|are|were|was) measured|measured (with|by|using) the|"
                           r"data (collected|recorded) (by|with)|integrated luminosity|"
                           r"collaboration (reports|presents))")
# Phrasing that suggests a model-to-data comparison (pheno)
PHENO_TEXT_PATTERN = (r"compar(e|ed|ison) (with|to) (the )?(experimental |available |recent )?"
                      r"(data|measurements)|describ(e|es) the (experimental )?data|"
                      r"(STAR|ALICE|CMS|ATLAS|PHENIX|HADES) (data|measurements)")
LARGE_COLLAB_AUTHOR_COUNT = 30   # papers with more authors are treated as experimental

# --------------------------------------------------------------------------- #
# Linking features. Each observable: key -> (label, regex)
# --------------------------------------------------------------------------- #
OBSERVABLES = {
    "v1":            ("Directed flow v1", r"directed flow|\bv_?\{?1\}?\b"),
    "v2":            ("Elliptic flow v2", r"elliptic flow|\bv_?\{?2\}?\b"),
    "v3":            ("Triangular flow v3", r"triangular flow|\bv_?\{?3\}?\b"),
    "vn_fluct":      ("Flow fluctuations / correlations", r"flow fluctuation|symmetric cumulant|event[- ]plane correlation|flow decorrelation|\bv_n\b.*\bp_T\b correlation|\[p_T\]"),
    "eta_s":         ("Shear viscosity η/s", r"\\eta ?/ ?s|eta/s|shear viscosity"),
    "zeta_s":        ("Bulk viscosity ζ/s", r"bulk viscosity|\\zeta ?/ ?s"),
    "raa":           ("Nuclear modification R_AA", r"R_?\{?AA\}?|nuclear modification factor|R_?\{?pPb\}?|R_?\{?CP\}?"),
    "jet_sub":       ("Jet substructure", r"jet substructure|jet shape|groomed|jet mass|jet axes"),
    "dijet":         ("Dijet / γ-jet imbalance", r"dijet|di-jet|gamma-jet|\\gamma-jet|photon-jet|Z-jet|hadron-jet|jet imbalance|x_J"),
    "jet_v2":        ("High-pT anisotropy", r"high-?p_?T v_?2|jet v_?2|path[- ]length"),
    "lambda_pol":    ("Λ / hyperon polarization", r"(\\Lambda|Lambda|Λ|hyperon).{0,30}polari[sz]ation|polari[sz]ation of .{0,12}(\\Lambda|Lambda|Λ|hyperon)|(global|local|longitudinal) (spin )?polari[sz]ation"),
    "spin_align":    ("Vector-meson spin alignment", r"spin alignment|\\rho_?\{?00\}?|rho_00"),
    "cme":           ("CME / charge separation", r"chiral magnetic|charge separation|\\gamma correlator|\\Delta ?\\gamma"),
    "jpsi":          ("J/ψ & charmonium", r"J/\\?psi|charmonium|\\psi\(2S\)|psi\(2S\)"),
    "upsilon":       ("Υ & bottomonium", r"Upsilon|\\Upsilon|bottomonium"),
    "d_meson":       ("Open charm (D mesons, Λc)", r"\bD\^?0|\bD mesons?|\\Lambda_c|Lambda_c|charm(ed)? (hadron|baryon|meson)|open charm"),
    "b_hadron":      ("Open beauty", r"\bB mesons?|beauty|b-jet|b quarks?|non-prompt"),
    "hf_flow":       ("Heavy-flavour flow", r"(charm|heavy[- ]flavou?r|D-?meson|J/\\?psi).{0,40}(flow|v_?2)"),
    "net_proton":    ("Net-proton / conserved-charge cumulants", r"net[- ]proton|net[- ]charge|net[- ]kaon|net[- ]baryon|conserved[- ]charge|kurtosis|\\kappa ?\\sigma|C_?\\?\{?[46]\}?/C_?\\?\{?2\}?"),
    "hbt":           ("Femtoscopy / HBT", r"femtoscop|\bHBT\b|two-particle interferometry"),
    "light_nuclei":  ("Light (hyper)nuclei", r"light nuclei|deuteron|triton|helium-3|\^3He|hypertriton|hypernucle"),
    "strangeness":   ("Strangeness", r"strangeness|multi-?strange|\\Omega|\\Xi|\bphi meson|\\phi meson|K\^0_S"),
    "dilepton":      ("Dileptons", r"dilepton|dielectron|dimuon|e\^\+ ?e\^-"),
    "photon":        ("Direct / thermal photons", r"direct photon|thermal photon|prompt photon"),
    "multiplicity":  ("Multiplicity / particle spectra", r"charged[- ]particle (multiplicity|pseudorapidity density)|dN_?\{?ch\}?/d|transverse momentum spectr|identified (particle|hadron) spectr|p_T spectr"),
    "mean_pt":       ("Mean p_T / radial flow", r"mean transverse momentum|\[p_T\]|<p_T>|radial flow|blast-?wave"),
    "ridge":         ("Ridge / long-range correlations", r"\bridge\b|long-range (near-side )?correlation|two-particle (angular )?correlation"),
    "upc":           ("Ultra-peripheral / photonuclear", r"ultra[- ]?peripheral|photonuclear|photoproduction|\\gamma\\gamma|breit-wheeler"),
    "eos":           ("Equation of state", r"equation of state|speed of sound"),
    "freezeout":     ("Freeze-out / hadrochemistry", r"freeze-?out|statistical hadroni[sz]ation|thermal model|hadron (yields|ratios)"),
}

# Collision systems: key -> regex (normalised label is the key)
SYSTEMS = {
    "Au+Au": r"\bAu\s*[-+]\s*Au\b|gold[- ]gold",
    "Pb+Pb": r"\bPb\s*[-+]\s*Pb\b|lead[- ]lead",
    "Xe+Xe": r"\bXe\s*[-+]\s*Xe\b",
    "Cu+Cu": r"\bCu\s*[-+]\s*Cu\b",
    "U+U":   r"\bU\s*[-+]\s*U\b|uranium",
    "Ru+Ru/Zr+Zr": r"\bRu\s*[-+]\s*Ru\b|\bZr\s*[-+]\s*Zr\b|isobar(ic)? (collisions?|run|nuclei|systems?|pairs?)",
    "O+O":   r"\bO\s*[-+]\s*O\b|oxygen-oxygen",
    "Ne+Ne": r"\bNe\s*[-+]\s*Ne\b",
    "Ag+Ag": r"\bAg\s*[-+]\s*Ag\b",
    "p+Pb":  r"\bp\s*[-+]\s*Pb\b|proton[- ]lead",
    "p/d/He+Au": r"\b(p|d|\^?3He|He3)\s*[-+]\s*Au\b",
    "pp":    r"\bpp\b|proton-proton|\bp\s*[-+]\s*p\b",
}

# Energy normalisation: values within this relative tolerance are considered equal.
ENERGY_REL_TOLERANCE = 0.03

# Linking weights & limits
LINKING = {
    "w_observable": 3.0,      # per shared observable
    "w_system": 2.0,          # per shared collision system
    "w_energy": 2.0,          # per shared beam energy (only counts with a shared system)
    "w_experiment": 1.5,      # theory paper mentions the experiment that wrote the other paper
    "w_subfield": 0.5,        # per shared subfield tag
    "w_cites": 6.0,           # one paper cites the other (INSPIRE references)
    "w_coupling": 4.0,        # x Jaccard overlap of reference lists
    "min_score": 6.0,         # minimum score to store a link
    "require_observable": True,
    "max_links": 6,           # links stored per paper
    "max_age_gap_years": 8,   # do not link papers further apart than this (unless citing)
    "prefilter_top": 30,      # candidates per theory paper that get the full (slower) scoring
}

# --------------------------------------------------------------------------- #
# Fetch sizes
# --------------------------------------------------------------------------- #
DAILY = {
    "lookback_days": 5,           # arXiv submissions this many days back (covers weekends)
    "arxiv_page_size": 100,
    "arxiv_max_results": 600,
    "doi_refresh_batch": 150,     # re-check this many unpublished papers for new DOIs per run
    "doi_refresh_min_days": 14,   # ...but not more often than this per paper
}
_THIS_YEAR = datetime.now(timezone.utc).year
BACKFILL = {
    # arXiv: harvest EVERY matching paper in these years (one date-sliced query per
    # year, paged). ~850 papers/year match before the relevance filter.
    "years": list(range(_THIS_YEAR - 20, _THIS_YEAR + 1)),
    "arxiv_page_size": 500,
    # INSPIRE: additionally take the N most-cited heavy-ion papers of each year
    # (catches papers whose abstracts do not contain the arXiv search phrases).
    "per_year": 100,
    "inspire_page_size": 50,
    "enrich_batch": 50,           # arXiv IDs per INSPIRE lookup query
}
TEST_OVERRIDES = {               # used with --test (small, quick, cached)
    "lookback_days": 7, "arxiv_max_results": 200, "doi_refresh_batch": 30,
    "years": [_THIS_YEAR], "per_year": 12,
}

# --------------------------------------------------------------------------- #
# Landmark papers always included (and flagged "milestone" on the website).
# arXiv IDs only; metadata is fetched from arXiv + INSPIRE.
# --------------------------------------------------------------------------- #
MILESTONE_ARXIV_IDS = [
    # RHIC white papers (2005)
    "nucl-ex/0501009", "nucl-ex/0410003", "nucl-ex/0410020", "nucl-ex/0410022",
    # Viscosity bound and viscous hydro
    "hep-th/0405231", "0706.1522",
    # First LHC heavy-ion results
    "1011.3914", "1011.6182", "1012.1004", "1102.1957",
    # Strangeness enhancement in small systems; pp ridge
    "1606.07424", "1009.4122",
    # Global Lambda polarization (STAR Nature 2017)
    "1701.06657",
    # Isobar CME search (STAR 2022)
    "2109.00131",
    # Reviews (also in Start Here)
    "1802.04801", "2211.04384", "1301.2826", "1712.05815", "nucl-ex/0701025",
    # Bayesian extraction of QGP properties
    "1605.03954",
]
