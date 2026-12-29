# MTG Search — Architecture Overview

> Written for an agent that needs a strong working understanding of the codebase
> without reading every file. Covers what the app is, how it's organized, the
> data model, each feature's code path, the cross-cutting integration points,
> and the design conventions ("ponytail" philosophy) you must respect when
> modifying it.

---

## 1. What this is

A **self-hosted Magic: The Gathering card search / deck-building / Commander-analysis
web app** — effectively a personal Scryfall replica plus LLM-powered tooling.

| Axis | Choice |
|------|--------|
| Language / framework | Python 3.12 + **Flask 3** (blueprints), **Jinja2** templates |
| Frontend | **Vanilla JS + CSS** — no framework, no build step. One CDN dependency (`mana-font@1.18.0`) for mana symbols |
| Database | **SQLite** (`AllPrintings.sqlite`, sourced from **MTGJSON**), **no ORM** — raw SQL via `sqlite3` |
| Persistence | JSON files on disk for decks, templates, prices, eval reports |
| LLM | `openai` + `anthropic` SDKs behind one `generate()` function |
| Embeddings | `sentence-transformers` `all-MiniLM-L6-v2` → 384-dim vectors, `numpy` `.npy` on disk |
| Search infra | Self-hosted **SearXNG** (HTTP) for web research |
| Agent API | **MCP server** (FastMCP) exposing `semantic_search` / `search_cards` / `get_card`, wrapped by an **MCPO** SSE→OpenAPI proxy |
| Deployment | **Docker Compose**: one `app` container (Flask + MCP SSE + MCPO) + one `searxng` container |

Scale: ~5,100 loc Python, ~5,000 loc templates, ~3,900 loc JS, ~3,700 loc CSS.
Database holds **~35,000 deduplicated English cards**.

**Data sources:** MTGJSON (card DB) · Scryfall (card images + prices, lazily cached) ·
SearXNG (web research) · Sentence Transformers (embeddings).

---

## 2. Design philosophy: "ponytail"

The codebase follows a self-described **"ponytail"** philosophy = *laziest thing
that works*. You will see `# ponytail:` comments everywhere; **read them before
modifying nearby code** — they explain non-obvious design choices. Recurring themes:

- **Single source of truth** via `mtg/shared.py` — constants and helpers live once,
  not re-typed per blueprint.
- **No ORM** — raw parameterized SQL, `PRAGMA query_only = ON` (app is read-only
  against the DB; the DB is replaced wholesale on ingest).
- **Pure functions, no Flask dependency** in engine modules (`similarity.py`,
  `embed.py`, `llm.py`, `images.py`, `dedup.py`, `ingest.py`, `eval_helpers.py`),
  so they're testable and reusable by the MCP server.
- **"Server validates nothing"** — deck/template rules are enforced client-side.
- **Config** — API key/backends in the signed browser session; prompts in a small server-side `prompt_store/`.

---

## 3. Directory layout

```
app.py                  Flask app factory: secret key, security headers, Jinja globals,
                        DB teardown, blueprint registration (~118 lines). Thin.
mtg/
  __init__.py           empty (package marker)
  shared.py             THE shared module — constants + DB helpers + Jinja globals
  card_query.py         canonical search args → SQL builder/runner (pure, no Flask)
  roles.py              shared role taxonomy/classifier with evidence (pure)
  bracket.py            advisory bracket/salt estimator (pure)
  bracket_rules.py      official Dec 2026 bracket rules, Game Changer categories/lists
  card_policy.py        administrator-editable Commander banned list + Game Changer categories
  deck_rules.py         Commander count/singleton/color-identity rules (pure)
  deck_stats.py         deterministic deck audit + health score (pure)
  deck_enrich.py        saved-deck card → current DB row enrichment
  deck_review.py        Deck Doctor: audit → candidates → LLM → validation
  deck_versions.py      Deck snapshots, version listing, deck comparison
  review_cache.py       bounded in-memory background review jobs
  blueprints/
    __init__.py         empty
    search.py           /, /search, /card/<set>/<n>, /img/..., /card-autocomplete, /llm-models
    similar.py          /similar, /cards/<set>/similar, /card/<set>/<n>/similar
    eval.py             /card/<set>/<n>/eval/* (8 routes — the LLM pipeline)
    eval_landing.py     /commander-eval, /commander-eval/reports/delete
    decks.py            /deck-builder, /saved-decks, /api/deck/*, /api/deck/history/*
    pricing.py          /api/pricing/fetch, /api/pricing/status
    deck_analysis.py    /api/cards/roles, /api/deck/analyze
    deck_review.py      /deck-review, /api/deck/review/*
    deck_versions.py    /compare-decks, /api/deck/versions/*, /api/deck/compare
    templates_bp.py     /card-templates, /api/template/*
    tags.py             /api/tags/* (global tag catalog)
    config.py           /config/* (LLM, ingest, embeddings, MCP, prompts)
  similarity.py         TF-IDF + factor-gate scoring engine (pure)
  embed.py              embedding index build/find/status (pure, thread-safe)
  llm.py                generate() + JSON repair, openai/anthropic (pure)
  images.py             card_image_url(), fetch_scryfall_image(), mana_symbols() (pure)
  websearch.py          SearXNG web_search() (pure)
  prompts.py            five LLM system prompt string constants (pure)
  eval_cache.py         in-memory OrderedDict caches for eval analysis
  eval_helpers.py       eval similarity backends, placeholder detection, deepdive autosave
  ingest.py             DB upload → validate → dedup → replace → rebuild embeddings (pure)
  dedup.py              dedup one row/unique English card (pure)
  mcp_server.py         FastMCP server: semantic_search, search_cards, get_card
  mcp_control.py        MCP process management (port_alive, restart_mcp)
templates/              Jinja2 templates (all extend base.html)
static/
  deck-builder.js       the entire Deck Builder client (ES5 IIFE, ~3,900 lines)
  style.css             all styling (~3,700 lines, dark theme)
tests/                  pytest suite (Python + a QuickJS harness for deck-builder.js)
card_templates/         saved template JSON (Default_Guideline.json)
decks/                  saved deck JSON + _tags.json + _history/ + _versions/
prices/                 Scryfall price cache JSON
images/                 lazy Scryfall image cache
embeddings/             vectors.npy + meta.json + build_info.json + .build.lock
eval_reports/           saved eval JSON + *_deepdives.json autosaves
deck_reviews/           saved Deck Doctor reports (fingerprinted)
searxng/                settings.yml + limiter.toml (config only)
docker-compose.yml      app + searxng services
docker-entrypoint.sh    starts Flask + MCP SSE + MCPO, supervises them
Dockerfile              python:3.12-slim, non-root user matching host UID/GID
```

---

## 4. Application entry point — `app.py`

A thin factory. Responsibilities:

1. **Secret key** — read `SECRET_KEY` env or `.secret_key` file; auto-generate and
   persist on first run (so sessions survive restarts). 30-day session lifetime.
2. **Security headers** — CSP, `X-Frame-Options` (DENY, or SAMEORIGIN when `?embed=1`),
   `X-Content-Type-Options: nosniff`.
3. **Jinja globals** — `card_image`, `render_mana`, `pagination_url`, `similarity_label`.
4. **`get_db` teardown** on app context, and a context processor injecting
   `db_unseeded=False` (routes that detect a missing DB flip it to `True` so
   `base.html` can show a "seed the database" banner).
5. **Blueprint registration** — 11 blueprints (search, similar, config, eval,
   eval_landing, deck_analysis, deck_review, decks, templates_bp, tags, pricing).

New routes go in an existing blueprint or a new one registered here.

---

## 5. Data model

### 5.1 The database (`AllPrintings.sqlite`)

Sourced from MTGJSON, then **deduplicated** (`mtg/dedup.py`) to **one row per unique
English card** (latest printing by set `releaseDate`, keeps both `side='a'` and
`side='b'` rows for DFCs). Only the latest printing is retained; older printings
are intentionally dropped to keep the DB and image cache small. Five tables:

| Table | Purpose | Key columns |
|-------|---------|-------------|
| `cards` | primary card data | `uuid` (PK), `name`, `text` (oracle), `type`, `types`, `subtypes`, `supertypes`, `manaCost`, `manaValue`, `colors`, `colorIdentity`, `keywords`, `power`/`toughness`/`loyalty`, `setCode`, `number`, `side`, `otherFaceIds`, `language`, `printings`, `rarity`, `borderColor`, `layout`, `frameVersion`, boolean flags (`isReprint`, `isReserved`, `isFunny`, `isOversized`, `isFullArt`, `isTextless`, `isPromo`, `isRebalanced`, `isGameChanger`), `leadershipSkills` (JSON), `edhrecRank`, `edhrecSaltiness`, `availability`, `artist`, etc. |
| `cardIdentifiers` | Scryfall ID | `uuid`, `scryfallId` |
| `cardLegalities` | format legality | `uuid`, + one column per format (`commander`, `standard`, `modern`, …) |
| `cardRulings` | oracle rulings | `uuid`, `date`, `text` |
| `sets` | set metadata | `code`, `name`, `releaseDate` |

The DB is **read-only** at runtime (`PRAGMA query_only`). It's replaced atomically
by the ingest pipeline. Re-ingest only replaces the database files; the
`images/` cache is never cleaned, so previously cached card images remain in
place even when the latest printing changes.

### 5.2 Critical data quirks (you WILL trip on these)

1. **DFC names** — multi-faced cards have names like `"A // B"`. Many queries strip
   at `" // "` for dedup/name-search. New name logic must handle this.
2. **Color ordering differs by column** — `colors` is **WUBRG** order; `colorIdentity`
   is **alphabetical** (both comma-separated strings like `"W, U"`). When comparing
   CI across cards, always `sorted()` / `wubrg_sort()` / `color_identity_subset()`
   from `shared.py`, never string equality.
3. **English + single-faced filter** — the recurring SQL fragment
   `(c.side IS NULL OR c.side = 'a')` + `c.language = 'English'` appears everywhere.
   `shared.py` defines `_ENGLISH_SIDE` for the side clause.
4. **`power`/`toughness`/`loyalty` are TEXT** and may be `'*'` — use
   `CAST(c.x AS REAL)` for numeric comparison (`_n()` helper in `search.py`).
5. **`colors`/`colorIdentity` empty string** = colorless.

### 5.3 JSON-file stores (non-DB persistence)

| Dir | Contents | Shape |
|-----|----------|-------|
| `decks/` | one `.json` per deck + `_tags.json` | deck object (below) |
| `decks/_history/` | one `.json` per deck | array of `{timestamp, ...}` events |
| `card_templates/` | one `.json` per template | `{type: "cards"\|"guideline", name, cards/categories}` |
| `prices/` | `{scryfallId}.json` | `{scryfallId, prices, fetched_at}` |
| `eval_reports/` | `{set}_{num}_{timestamp}.json` + `{set}_{num}_deepdives.json` | saved analysis |
| `embeddings/` | `vectors.npy`, `meta.json`, `build_info.json`, `.build.lock` | embedding index |

**Filename sanitization** is centralized in `shared.sanitize_filename(name)`:
strips everything outside `[a-zA-Z0-9_ -]` (blocks `..`/`/` path traversal
incidentally), replaces spaces with `_`, appends `.json`. `mtg/storage.py` wraps
it with reserved-name checks (`_tags.json`) and collision detection, so two
distinct display names that sanitize to the same file cannot silently overwrite
each other. `write_json_atomic` is used for deck/template/history/tag/report
writes.

### 5.4 Deck object (client-side data model)

```js
Deck {
  name: string,             // doubles as the filename key
  commander: card | null,   // {uuid, setCode, number, name, manaCost, types, colors, colorIdentity, imageUrl, ...}
  cards: [card],            // main 99; each {uuid, setCode, number, name, quantity, tags, ...}
  evalData: object | null,  // cached Commander Eval analysis blob
  sections: {"Sideboard": [card], "Maybeboard": [card], ...},
  guideline: string | null, // guideline template name
  reviewNotes: string       // Deck Doctor brief / Rule 0 notes
}
```

The server stores deck JSON **verbatim** — it only validates a non-empty name.
Commander rules (100-card main deck, singleton except basic lands and explicit
"any number" cards, legend/color-identity checks) are enforced in
`deck-builder.js`, with the same 100-card/singleton checks on the server-side
`/api/deck/add-card` path.

---

## 6. Feature map (each tool = blueprint + template + JS)

Every page extends `templates/base.html`, which provides: sidebar nav (hidden when
`?embed=1`), the card-detail side panel (`openPanel()` → `/card/<set>/<n>?fragment=1`),
the image lightbox, a global `MutationObserver` that makes every `.card-cell`
draggable, and an Escape-key handler.

### 6.1 Search — `mtg/blueprints/search.py` + `mtg/card_query.py`

`GET /search` delegates SQL construction to `mtg/card_query.py` and renders the
result. The query builder accepts **30+ query params**: free-text `q`
(name/type/oracle, comma-AND), `name`, `oracle`, `type_line` (em-dash normalized),
`mana_cost` (exact), `keywords` (comma-AND), `color`/`ci` with `*_rule`
(`at_least`/`exact`/`at_most`), `mv` (supports ranges `1-3` + operators), `pow`/`tou`/`loy`,
`rarity` (multi), `game` (multi), `format`+`legality`, 8 boolean flags, `border`,
`layout`, `frame`, plus Search 2.0 metadata filters (`game_changer`, EDHREC rank,
salt, artist, watermark, set type, release dates, produced mana, finish,
commander eligibility, partner, timeshifted/story/content-warning flags) and
sorting (`name`/`mv`/`edhrec`/`salt`/`newest`/`rarity`/`random`).

Also in this blueprint:
- `GET /` → redirect to `/search`.
- `GET /card/<set_code>/<number>` → full card detail (rulings, legalities, latest
  set info, other faces). `?fragment=1` renders `card_panel.html` for the side panel.
- `GET /img/<size>/<face>/<c1>/<c2>/<scryfallId>.jpg` → lazy cache-through image proxy
  (fetches from Scryfall with exponential backoff, caches to `images/`).
- `GET /card-autocomplete?q=` → top 10 name matches (JSON).
- `GET /llm-models?base_url=` → proxy to list models from a configured backend.
- `GET /commanders` + `GET /api/commanders` → Commander Finder.

**JSON API:** `GET /api/search` shares the same query builder and returns the
cards + pagination metadata. `GET /api/search/random` returns one random card.
`deck-builder.js` uses `/api/search` instead of parsing search HTML.

**Commander Finder:** `/commanders` + `/api/commanders` query
`leadershipSkills.commander = true`, Commander legality, color-identity subsets,
partner/background, and EDHREC rank. A strategy query uses `embed.find()` to
rerank the eligible pool, falling back to literal text matching.

### 6.1b Deck Analysis — `mtg/blueprints/deck_analysis.py`

`POST /api/cards/roles` classifies up to 200 cards, resolving missing text/type
from the DB. `POST /api/deck/analyze` accepts a saved deck name or a deck object,
enriches the cards, and returns the deterministic audit from
`mtg/deck_stats.py`: counts, curve, roles, role gaps, health, bracket/salt,
legality, guideline progress, and per-card roles. The Deck Builder uses this for
its role panel, guideline bars, and bracket badge.

### 6.1c Deck Doctor — `mtg/blueprints/deck_review.py` + `mtg/deck_review.py`

`GET /deck-review?deck=<name>` is the page. `POST /api/deck/review/run` starts a
background job; `GET /progress` and `GET /result` poll it. Reports are saved to
`deck_reviews/` and listed by `/api/deck/review/reports`. The Deck Brief is a
structured v1 object stored on the deck as `deckBrief` (archetype, themes, win
plans, hard limits, must-keep, avoid, and notes), with `reviewNotes` retaining the
free-form notes for backward compatibility. It feeds the embedding profile and
LLM prompt; caps lower role targets, cap-only roles flag surplus, must-keep cards
are protected from cuts, and `avoid` cards are filtered from candidate adds. A
declared non-`alt_win` plan suppresses the explicit win-condition gap and credits
the corresponding health component. The review fingerprint covers card
identities/quantities, card and commander tags, eval data, the structured brief,
the guideline contents, and the audit/role engine versions, so any input that can
change the result marks saved reviews stale. `/api/deck/review/export` downloads
Markdown or HTML. An optional second LLM pass verifies the report against the
candidate/deck lists, candidate color identities, the audit, and the brief's
must-keep/avoid/constraints. See `DECK_BRIEF.md` for the schema and rollout plan. The pipeline enriches
the deck, runs `analyze_deck()`, retrieves real candidate adds with embeddings,
optionally calls the LLM with `DECK_REVIEW_SYSTEM_PROMPT`, and rejects any
recommendation that is not a real card in the candidate list or not in the deck
for cuts.

### 6.1d Deck Versions / Compare — `mtg/blueprints/deck_versions.py` + `mtg/deck_versions.py`

The Deck Builder History tab reads `/api/deck/versions` and `/api/deck/history`,
snapshots via `/api/deck/versions/snapshot`, restores via
`/api/deck/versions/restore`, and diffs current-vs-snapshot via
`/api/deck/version/diff`. `/compare-decks` compares two saved decks with
`POST /api/deck/compare`. Snapshots live in `decks/_versions/`; the first save
creates a baseline and later saves are throttled to one automatic snapshot per
10 minutes. Explicit snapshots are forced.

### 6.2 Similarity — `mtg/blueprints/similar.py` (359 loc) + `mtg/similarity.py` (295 loc)

Finds mechanically similar cards via **two backends**:

- **`embed` (semantic, default)** — `embed.find(db_path, text, top_k=200)` cosine
  search, then hard post-filters (name exclusion, color-identity subset, MV ±3,
  optional type). Scores = cosine × 100.
- **`legacy` (TF-IDF)** — SQL candidate fetch (same-name exclusion, MV ±3, latest
  printing), scored by `score_similarity()` per candidate.

`similarity.py` is the pure engine:
- `extract_terms()` — tokenizes oracle text, strips reminder text `(…)`, keyword
  ability labels (`KEYWORD_TERMS`), stop words (`MTG_STOP_WORDS` when `mtg_filter`),
  does shallow plural stemming.
- `get_idf()` — IDF over all oracle terms; **module-level cache** rebuilt if card
  count drifts by >100 (bump `_idf_version` when `extract_terms` changes).
- `score_similarity()` — oracle text overlap (IDF-weighted, [0,1]) is the base signal;
  each active factor (types/keywords/subtypes/supertypes/MV/color-identity) is a
  **gate** `1/(1 + w·strictness·mismatch)`, combined via **geometric mean**; oracle
  score is exponentiated by `s_oracle`.
- `similarity_label()` — "Near Perfect"/"Strong"/… ranking relative to best match.
- `wubrg_sort()`, `normalize_dash()`, `split_csv()` — small utilities.

Strictness calibration constants live in `similar.py` (`STRICT_VALUES`, `COLOR_STRICT`,
`ORACLE_STRICT`); color-identity "strict" is all-or-nothing (≥200).

Routes: `/similar` + `/cards/<set>/similar` (landing, POST = image-drop lookup),
`/card/<set>/<num>/similar` (results, 14+ tuning params, `?export=1` → self-contained
HTML download). The landing first-visit sets all factors ON + strict via a redirect.

### 6.3 Commander Eval — `mtg/blueprints/eval.py` (809 loc) + `eval_landing.py` (114 loc)

The most complex tool. `url_prefix="/card/<set_code>/<number>/eval"`.

**6-step pipeline** (run via `POST /analyze`, polled via `GET /progress`):
1. Load card data (oracle text + rulings + DFC back face).
2. SearXNG web research (5 queries × 5 results) — `websearch.web_search()` returns
   `None` when unreachable, so the pipeline degrades gracefully.
3. `embed.find()` for mechanically similar cards (200, CI-filtered, trimmed to metadata).
4. LLM call (`COMMANDER_SYSTEM_PROMPT` + card data + web research + similar cards).
5. Second-pass **verification** LLM call (`VERIFY_SYSTEM_PROMPT`) — catches invented
   abilities, wrong zones, hallucinated names, CI errors.
6. Store in server-side cache.

Other routes: `/` (page), `/restore` (Deck Builder re-injects saved `evalData` into
cache), `/deepdive` (strategy/unique-build expansion — dual-pass embed retrieval:
commander text + strategy text), `/similar` (find similar legendaries, embed/legacy),
`/save` (write report to `eval_reports/`), `/load`, plus landing-page routes in
`eval_landing.py` (`/commander-eval`, `/commander-eval/reports/delete`).

**Cache (`mtg/eval_cache.py`)** — because Flask session cookies cap at ~4KB but
analysis output exceeds it, results live in an in-memory `OrderedDict`
(`_eval_cache`, FIFO 100) keyed by a UUID stored in the session. **Critical guard:**
each entry stores `_card: "set/number"`; on page load `eval.py` verifies the cached
analysis belongs to the viewed card (session `eval_key` bleeds across navigation).

Deepdives auto-save to `{set}_{num}_deepdives.json` (`eval_helpers.auto_save_deepdives`).

### 6.4 Deck Builder — `mtg/blueprints/decks.py` (381 loc) + `static/deck-builder.js` (3,931 loc)

Split-panel drag-and-drop Commander deck builder — the most JS-heavy tool. The
entire client is one **ES5 IIFE** (no module system, `var`/`function` style).

Server routes in `decks.py`:
- Pages: `/deck-builder?deck=<name>`, `/saved-decks`.
- Deck CRUD: `/api/deck/save|list|delete`.
- Card lookups: `/api/deck/card-lookup` (setCode+number or uuid),
  `/api/deck/lookup-by-name` (latest printing), `/api/deck/lookup-by-uuid`
  (Scryfall ID → setCode+number), `/api/deck/cards/enrich` (batch add `scryfallId`).
- History: `/api/deck/history|history/save|history/delete|history/check`.

`tags.py` provides `/api/tags/list|save` for a global tag catalog (auto-seeds 8
predefined tags, stored in `decks/_tags.json`).

**JS architecture (`deck-builder.js`):**
- `Deck` constructor + prototype — the data model.
- `classifyCard()` — regex-based Lands/Ramp/Removal/Draw/Core auto-classification.
- `simulateHands()` — pure, seeded Monte Carlo opening-hand simulator (London
  mulligans, optional first-turn draw, land/role stats, land-color breakdown and
  per-color mulligan minimums). Categories come from the server's default
  deck-analysis roles plus user-selected deck tags.
- `simulateTurns()` — pure, seeded mana-only goldfish (turns 1–N): land drops,
  per-color availability, tapped-land sequencing, commander castability, the
  declared plan coming online, fast starts, and color screw. It never models
  opponents or spell value, so its cast turns are an optimistic bound.
- Power tab — intent checklist (the guardrail from `intent_status()`), radar,
  axes table, and provenance badges. "Run goldfish" posts the `simulateTurns`
  result to `/api/deck/analyze` as `options.sim` and re-renders `powerProfile`.
- Hand Sim sandbox adjustments clone the main deck, with separate added/removed
  card lists, drag-and-drop or search entry, quantity controls, and 100-card
  validation, so they never modify the real deck. Run history is stored per deck
  in `localStorage` (5 runs by default, user-configurable), with CSV/JSON and
  presentation-style HTML report export.
- Embedded tools in the left panel: **Search** (`/api/search` JSON),
  **Similarity** (scrapes `/card/.../similar`, takes `grids[1]`), **Commander Eval**
  (iframe of `.../eval?embed=1`), **Templates** (via `/api/template/list`), and
  **Hand Sim** (client-side simulation with CSV/JSON export).
- Autosave: 600ms debounce + `sendBeacon` on `beforeunload`/`visibilitychange`.
- Load: synchronous XHR to `/api/deck/list`, linear search by name.
- Card hover preview (250ms delay, 400×560px).
- Role/bracket panel calls `/api/deck/analyze` (debounced), applies server roles
  to deck cards, and renders role gaps, health, bracket, and salt. Guideline bars
  prefer server roles and fall back to the legacy classifier.

**Known dead/stale JS:** `STORAGE_PREFIX` and `activePopoverCard`. The tag
popover is duplicated twice (main deck + custom sections); the tag filter bar is
now wired into `renderSections`/`renderAll`.

### 6.4.1 Power Profile — `mtg/power_profile.py` + `/api/deck/analyze`

Advisory, not official. `build_power_profile(audit, brief, sim=…)` returns six
axes (Speed, Consistency, Interaction, Engine, Resilience, Warp), each with a
value, `source` (`measured` / `simulated` / `declared` / `needs_input` /
`needs_sim`), a provisional bracket reference anchor (not an empirical median), and a delta. `Warp` is a caution
axis: higher means more table-warping, not better.

The intent guardrail lives in `mtg.deck_brief.intent_status()`: `win_plans`,
`commander_role`, and `archetype` are required; `plan_cards` is optional. The
profile never invents intent — a missing required field leaves its dependent
axes blank and `readiness.complete` false. `/api/deck/analyze` accepts
`options.sim` (the `simulateTurns` result) and returns `intent` plus
`powerProfile` alongside the audit.

The latest goldfish is saved on the deck as `goldfish: {signature, updatedAt,
result}` by `POST /api/deck/goldfish`. A new run replaces it; there is no
history. The field is excluded from version snapshots and from the
optimistic-concurrency hash, and the full-deck save preserves the on-disk copy.
The client compares `signature` (decklist + plan cards + commander role) before
feeding a saved run back into the profile.

### 6.4.2 Deck Deep Dive — `mtg/deep_dive.py` + `mtg/deep_dive_html.py`

`/deck-deep-dive` composes existing tools into one report rather than adding a
new analysis engine. `generate_report()` enriches the deck, runs
`analyze_deck`, `candidate_adds` / `cut_candidates`, `build_power_profile`
(using the saved goldfish), and optionally `_run_llm` + `validate_analysis`.
The manifest is saved as `deck_deep_dives/<Deck>.json` and rendered by
`mtg.deep_dive_html.render_html()` to a self-contained HTML file with inline
CSS/SVG and cached commander/key-card images.

The deterministic pass is synchronous. The AI pass is a `review_cache` job with
progress and cancellation-compatible polling. Reports carry deck/brief
fingerprints, goldfish signature, roles/profile versions, and LLM model so
`saved_report_summary()` can mark them stale when inputs change. The blueprint
exposes `/api/deck/deep-dive/generate|progress|result|status|export`.

### 6.5 Card Templates — `mtg/blueprints/templates_bp.py` (60 loc)

`/card-templates` page + `/api/template/save|list|delete`. Two types:
- **card templates** `{name, cards:[…]}` (default type `"cards"`).
- **guideline templates** `{type:"guideline", name, categories:{Lands, Ramp, Draw, Removal, Core}}`
  — category-count targets. The Deck Builder auto-creates "Default Guideline" if none exist.

### 6.6 Pricing — `mtg/blueprints/pricing.py` (128 loc)

`/api/pricing/fetch` (POST, up to 200 scryfallIds) → fetches Scryfall card prices
(`usd`, `usd_foil`, `usd_etched`, `eur`, …) with a **24h disk cache** in `prices/`.
Retries 3× with backoff; on failure falls back to stale cache. `/api/pricing/status`
returns cache count. Pricing store selection (`usd`/`usd_foil`/`eur`) is a session config.

### 6.7 Configuration — `mtg/blueprints/config.py` (265 loc)

`GET/POST /config` manages:
- **LLM** — backend (`openai`/`anthropic`), base URL, model, API key, and three
  **custom prompts** (commander, deepdive, verify, deck review). The API key stays in the
  signed session cookie (it is small); prompts live in `prompt_store/`, keyed by
  an opaque browser id, because the default prompt is larger than the ~4 KB
  cookie limit.
- **Database** — status (card count, last ingest), upload → ingest pipeline.
- **Embeddings** — status + async rebuild (`/config/embed-build`).
- **MCP** — status + restart (`/config/mcp-status`, `/config/mcp-restart`).
- **Search Logic** — default similarity methods (embed/legacy) for both tools.
- **Pricing / History** — pricing store, history warning threshold.

Ingest pipeline (`mtg/ingest.py` + `mtg/dedup.py`): validate uploaded file
(`.sqlite`, `.gz`, `.bz2`, `.xz`, `.zip` — stream-decompressed), require ≥1000 English
cards, dedup to one row/unique card, atomically replace the live DB, persist
`.last_ingest.json`, then fire-and-forget an embedding rebuild.

---

## 7. Cross-tool integration points (the hard-won coupling)

These are where changes in one tool silently break another:

1. **Deck Builder ↔ Search/Similarity:** the builder uses `/api/search` JSON for
   search and still *scrapes* similarity **HTML** (`DOMParser`).
   `.card-grid` / pagination structure in `similar.html` is load-bearing.

2. **Deck Builder ↔ Commander Eval:** iframe of `/card/<set>/<n>/eval?embed=1`;
   the eval page posts `{type:'mtg-eval-data', data}` to `window.parent`; on deck
   load `restoreEvalData()` POSTs to `/eval/restore` to warm the server cache.

3. **Card drag-and-drop (global):** `base.html`'s `MutationObserver` marks every
   `.card-cell` draggable with `application/mtg-card` = `{setCode, number}`.
   `deck-builder.js` `handleCardDrop()` consumes it (also handles external Scryfall UUIDs).

4. **Card detail panel (global):** `openPanel(setCode, number)` → fetches
   `?fragment=1`; `deck-builder.js` injects an "Add to Deck" button into it via a
   `MutationObserver` on `#card-panel-sheet`.

5. **`embed=1` param:** removes sidebar chrome in `base.html` and relaxes
   `X-Frame-Options` to `SAMEORIGIN` in `app.py` (so the iframe can render).

---

## 8. Supporting modules (used by multiple features)

| Module | Role | Consumers |
|--------|------|-----------|
| `shared.py` | `db_path()` (handles Docker bind-mount-dir case), `get_db()` (query_only), `color_identity_subset()`, `card_image`/`render_mana`/`pagination_url`, all `*_DIR`/`*_PATH` constants, `sanitize_filename()`, `_latest_printing()`, `_load_card()`, `_other_faces()`, `_list_json_files()`, `_db_ready()`, `VALID_FORMATS` | everything |
| `card_query.py` | `build_search_query()`, `run_search()`, `search_cards()`, `empty_search_result()` — canonical SQL builder for the search route and future JSON API/MCP | search, future API/MCP |
| `roles.py` | `classify_roles()` — one card, multiple roles, primary bucket, evidence; `ROLES_VERSION` | Deck Builder, deck analysis, bracket |
| `bracket.py` / `bracket_rules.py` | `estimate_bracket()` — Game Changer categories, Permanent Fast Mana, MLD, extra-turn intent, combos, tutors, fast mana, salt; Dec 2026 bracket thresholds | deck analysis |
| `card_policy.py` | `save_policy()` / `reset_policy()` / `policy_for_display()` — administrator-editable banned list and Game Changer categories (`config_data/card_policy.json`) | config, search, decks, brackets, MCP |
| `deck_rules.py` | `validate_deck()` — 100 count, singleton, color identity, legality | deck analysis, future validation |
| `deck_stats.py` | `analyze_deck()` — curve, roles, gaps, health, bracket; `deck_fingerprint()` | deck analysis, Deck Doctor |
| `deck_enrich.py` | `lookup_card()` / `enrich_deck()` — merge saved-deck rows with current DB data | deck analysis, Deck Doctor |
| `deck_review.py` | `candidate_adds()`, `cut_candidates()`, `validate_analysis()`, `run_review_job()` | Deck Doctor |
| `review_cache.py` | job progress/result cache, FIFO 25 | Deck Doctor |
| `deck_versions.py` | `write_version()`, `list_versions()`, `compare_decks()` — snapshots and diffs | Deck Builder History, Compare Decks |
| `similarity.py` | TF-IDF scoring engine (pure) | similar, eval_helpers, mcp_server |
| `embed.py` | `build()`, `find()`, `status()` — thread-safe, model cached per process | similar, eval, config, mcp_server |
| `llm.py` | `generate()` (openai/anthropic), `_parse_json()` JSON repair, `fetch_models()` | eval, config |
| `images.py` | `card_image_url()`, `fetch_scryfall_image()` (3-retry backoff), `mana_symbols()` | search, shared |
| `prompts.py` | `COMMANDER_SYSTEM_PROMPT`, `DEEPDIVE_SYSTEM_PROMPT`, `VERIFY_SYSTEM_PROMPT`, `DECK_REVIEW_SYSTEM_PROMPT`, `DECK_REVIEW_VERIFY_SYSTEM_PROMPT` | eval, deck review, config |
| `websearch.py` | `web_search(query, max)` → SearXNG, `None` on failure | eval |
| `eval_cache.py` | in-memory FIFO caches + lock | eval |
| `eval_helpers.py` | `eval_similar_embed/legacy`, `get_commander_filter_sets()` (10-min TTL), `is_placeholder_name()`, deepdive autosave | eval |
| `ingest.py` / `dedup.py` | DB upload → validate → dedup → replace → rebuild | config |
| `mcp_server.py` | FastMCP `semantic_search`, `search_cards`, `get_card` | standalone process |
| `mcp_control.py` | `port_alive()`, `restart_mcp()` | config, docker-entrypoint |

---

## 9. MCP server (`mtg/mcp_server.py`, 403 loc)

Standalone FastMCP server exposing fourteen tools to LLM agents, backed by
`embed.find()` and raw SQL. **No Flask, no auth, read-only for cards; deck tools
are read-only.** Long `instructions` string encodes the tool-selection
heuristics: `semantic_search` for "what a card does" (mechanics),
`search_cards` for attributes/name-fragments/exact oracle text, `get_card` for full detail,
and `list_decks`/`get_deck` for saved-deck inspection.

- `semantic_search(query, color_identity, card_type, mana_value_min/max, limit)` —
  embed search (top_k=800) + CI subset + type substring + MV range filters.
- `search_cards(...)` — structured search using the canonical `card_query`
  builder: colors, MV, rarity, legality, Game Changer, EDHREC, salt, sort.
- `find_commanders(strategy, color_identity, ...)` — composes oracle-fragment
  searches from `mtg/strategy_patterns.json`, ranks by fragments matched then
  EDHREC rank, and reports `matchedOn`; unknown strategies fall back to
  semantic_search.
- `find_cards_by_effect(effect, ...)` — composes families from
  `mtg/effect_patterns.json` plus derived content fragments, ranks by family
  fragments then derived fragments then EDHREC, and reports `matchedOn`.
- `search_rules` / `get_rule` / `rules_version` / `search_glossary` /
  `get_term` — local FTS5 rules and glossary database (`rules.sqlite`), built by
  `scripts/ingest_rules.py` and `scripts/ingest_glossary.py`.
- `get_card(name)` — full detail incl. rulings + legalities.
- `review_deck(name, include_candidates)` — deterministic Deck Doctor audit;
  optional candidates/cuts; no LLM, no writes.

Runs `stdio` (default) or `--transport sse --port 8765`. HTTP transports keep
DNS-rebinding protection enabled with explicit loopback/LAN hosts; set
`MCP_ALLOWED_HOSTS`/`MCP_ALLOWED_ORIGINS` (or `MCP_CORS_ORIGINS`) when publishing
the port on a LAN address. Docker publishes the MCP ports on loopback by
default; `MCP_BIND_ADDR=0.0.0.0` exposes only `8765`/`8000` while the Flask UI
stays private. MCPO (`mcpo`) fronts the SSE endpoint as an OpenAPI
proxy on `:8000` for OpenWebUI. `mcp_control.py` provides the restart logic used
by the config page; under Docker the entrypoint is the supervisor and owns the
PID files.

---

## 10. Infrastructure / deployment

```
docker-compose.yml
├── app    (Flask :5000, MCP SSE :8765, MCPO :8000 — all in ONE container)
│   └── docker-entrypoint.sh — starts all 3, supervises: restarts MCP/MCPO if they
│       die, shuts everything down if Flask dies.
└── searxng (:8888→8080, localhost only) — JSON enabled, rate limiter off.
```

`Dockerfile` builds as a non-root user matching host UID/GID so bind-mount writes are
owned correctly (and `~/.cache` exists for model downloads). **Dev bind-mounts**
overlay `app.py`, `mtg/`, `templates/`, `static/`, `decks/`, `card_templates/`,
`prices/` — live edit, no rebuild.

Key env vars: `SEARXNG_URL`, `LLM_BACKEND`/`LLM_BASE_URL`/`LLM_MODEL`/`LLM_API_KEY`,
`SECRET_KEY`, `PORT`, `MCP_SSE_PORT`, `MCPO_PORT`, `MCP_HOST`,
`MCP_ALLOWED_HOSTS`/`MCP_ALLOWED_ORIGINS`, `MTG_DATABASE` (Flask + MCP),
`PRICING_STORE`, `PRICING_FETCH_WORKERS`.

---

## 11. Tests (`tests/`, 1,680 loc)

- `test_deck_builder.py` (928) — **execution** tests of `static/deck-builder.js` pure
  logic via a **QuickJS** harness: loads the IIFE, stubs DOM/browser globals with
  autovivifying Proxies, neutralizes the auto-run `init()`, exposes internals on
  `__exposed`, drives them through a JSON round-trip. See [[deck-builder-js-tests]].
- `test_similarity.py` (267) — `extract_terms`, `score_similarity`, gates, `similarity_label`.
- `test_qa_fixes.py` (255) — regression tests keyed to prior QA findings (B1-B3, M1-M4, Q1-Q5).
- `test_shared.py` (114) — `db_path`, `color_identity_subset`, `resolve_bind_path`, filename sanitization.
- `test_llm.py` (69), `test_mana.py` (47).

**No tests for the Search/Similarity/Templates frontends or the pricing/ingest flows** —
those are manual-QA'd. The QuickJS harness exists specifically to enable a safe
refactor of `deck-builder.js`.

---

## 12. Checklist before modifying code

1. Read the `# ponytail:` comments in the file and its neighbors.
2. If it touches DB access: use `get_db()` (query_only), respect the English +
   `side IS NULL OR 'a'` filter, and the `colors`(WUBRG) vs `colorIdentity`(alpha) split.
3. If it touches similarity **HTML structure**: check `deck-builder.js`'s scraper.
   Search uses `/api/search`; keep the JSON contract stable instead.
4. If it touches LLM output format: check `llm._parse_json()` still repairs it.
5. If it touches filename handling: route through `sanitize_filename()`.
6. If it touches embeddings: rebuild is async + thread-safe; `status()` reports state.
7. New routes → existing blueprint or a new one registered in `app.py`.

---

## 13. Related docs

- `PROJECT_OVERVIEW.md` — user-facing feature documentation and setup.
- `PROJECT_MAP.md` — an older tool-first index (some line counts and details are now
  stale, e.g. it predates the pricing blueprint, deck history, and the enrich endpoint).
- Memory: [[project-map]], [[deck-builder-js-tests]].
