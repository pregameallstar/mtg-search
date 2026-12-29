# MTG Search

A self-hosted Magic: The Gathering workbench: card search, Commander deck building, mechanical similarity, LLM-assisted commander analysis, deck reviews, local rules lookup, and an MCP server for AI agents.

The app is a Flask monolith backed by SQLite and JSON files on disk. It has no JavaScript build step and no ORM. Search and deck building work without external services; an LLM, SearXNG, and Unsloth Studio are optional integrations, while Scryfall supplies uncached card images and prices.

**Stack:** Python 3.12 · Flask 3 · Jinja2 · SQLite · vanilla JS/CSS · Docker Compose

---

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [Required and optional data](#required-and-optional-data)
- [Run locally](#run-locally)
- [Configuration](#configuration)
- [Using the app](#using-the-app)
- [MCP server](#mcp-server)
- [Architecture](#architecture)
- [Project layout](#project-layout)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Data sources and attribution](#data-sources-and-attribution)
- [License](#license)

---

## Features

### Card search and card detail

- Full card search with 30+ filters: name, oracle text, type line, mana cost, colors, color identity, power/toughness/loyalty, rarity, set, format legality, game availability, boolean printing flags, EDHREC rank, salt score, Game Changer status, artist, watermark, release dates, produced mana, finish, commander eligibility, partner, and more.
- Sort by name, mana value, EDHREC rank, salt, newest, rarity, or random.
- JSON search API at `/api/search`, shared with the Deck Builder and external clients.
- Card detail pages with high-resolution card images, oracle text, rulings, legalities, set metadata, and other faces for multi-faced cards.
- Lazy card-image cache: images are fetched from Scryfall on first view and served locally afterward.
- Commander Finder for browsing commander-eligible cards by color identity, partner/background status, EDHREC popularity, or strategy description.
- Optional card pricing from Scryfall, cached on disk for 24 hours.

### Deck Builder

- Split-panel Commander deck builder with drag-and-drop card entry.
- Commander slot, main deck, Maybeboard, Sideboard, and arbitrary custom sections.
- Quantities, singleton enforcement, 100-card cap, color-identity checks, and Commander legality warnings.
- Search, Similarity, Commander Eval, Templates, a Hand Simulator, and a Power Profile integrated directly into the builder.
- Hand Simulator: seeded Monte Carlo opening hands with London mulligans, optional first-turn draw, the default deck-analysis roles plus selected tag roles, land/role distributions, land-color breakdowns with per-color mulligan minimums, sandbox added/removed card lists with drag-and-drop and 100-card validation, land inclusion rates, per-deck run history, and CSV/JSON/presentation HTML export.
- Server-side autosave plus JSON import/export and plain-text deckbox export.
- Tags shared across decks, with tag-based overrides for role classification.
- Guideline templates that define target counts for categories such as Lands, Ramp, Removal, and Card Draw.
- Deterministic deck analysis: mana curve, role coverage, structural health, legality, bracket/salt estimate, and per-card role evidence.
- Power Profile: a six-axis radar (Speed, Consistency, Interaction, Engine, Resilience, Warp) with human-declared intent and a local goldfish for mana and color feasibility. See [Power Profile](#power-profile).
- Deck Deep Dive: one self-contained HTML report combining the audit, Power Profile, saved goldfish, Deck Doctor candidates, and saved commander evaluation. Deterministic first, AI commentary on demand.
- Deck history: change timeline, snapshots, restore, and current-vs-snapshot diffs.
- Compare two saved decks, including commander, counts, role deltas, health, and bracket changes.

### Power Profile

The Deck Builder's **Power** tab presents a six-axis radar — **Speed, Consistency, Interaction, Engine, Resilience, and Warp** — instead of a single score. Each axis records where its value came from: `measured` from the deck list, `simulated` by the goldfish, `declared` by you, or blank when a required intent field is missing. The required inputs are the deck's archetype, at least one win plan, and the commander's role; key plan cards are optional.

The **Run goldfish & refresh** button is a local Monte Carlo simulation, not a game engine. It runs 2,000 games. Each starts from a seven-card hand with London mulligans, then draws and plays one land per turn while measuring land drops, color availability, commander castability, color screw, and when the declared plan becomes castable. That is why it returns almost instantly: it is a **land-and-mana feasibility check** with no opponents, spell effects, ramp, or spending decisions. Treat the result as an optimistic bound; ramp-heavy decks are understated. The latest run is saved on the deck and replaced each time — there is no goldfish history. The simulation output is sent to `/api/deck/analyze`, where the deterministic audit fills the remaining axes. At 2,000 games, sampling error is roughly ±1 percentage point.

### Deck Deep Dive

The **Deck Deep Dive** page (`/deck-deep-dive`) builds a single self-contained HTML presentation from the existing tools: executive summary, Power Profile radar and commentary, mana/consistency, roles and interaction, bracket/salt signals, Deck Doctor audit and candidates, saved commander evaluation, and upgrade candidates. It embeds the commander and a few key cards as images and records provenance (deck/brief fingerprints, goldfish seed, roles/profile versions, LLM model).

The first pass is deterministic and instant. The optional **AI commentary** pass runs Deck Doctor with the configured LLM as a progress-tracked job; if the LLM is unavailable, the deterministic report is still produced and the failure is noted. A readiness checklist shows which inputs are already complete, which run automatically, and which are recommended or optional (for example the saved goldfish and Commander Eval). Reports and manifests are saved under `deck_deep_dives/` and marked stale when the deck, brief, or saved goldfish changes.

### Similarity

Two interchangeable backends:

- **Semantic** — sentence-transformer embeddings (`all-MiniLM-L6-v2`, 384 dimensions) over oracle text plus type, keyword, and role context. Catches reworded abilities and mechanical cousins.
- **Legacy** — IDF-weighted oracle-text overlap with tunable factor gates for types, keywords, subtypes, supertypes, mana value, and color identity.

Both modes support name search and drag-and-drop image lookup, with configurable strictness and optional format legality filtering. Results can be exported as a self-contained HTML page.

### Commander Eval

An optional LLM pipeline for legendary creatures:

1. Load card data, rulings, EDHREC rank, and other metadata.
2. Research the web through SearXNG.
3. Retrieve mechanically similar cards from the embedding index.
4. Generate a structured analysis: strengths, weaknesses, strategies, priorities, unique builds, bracket ratings, and kill-on-sight score.
5. Run a second verification pass against oracle text and rulings.
6. Cache the result and render it interactively.

Individual strategies and unique builds can be expanded into deep-dives. Reports can be saved locally or exported as standalone HTML. The pipeline degrades gracefully if SearXNG or the LLM is unavailable; card search and deck building do not require an LLM.

### Deck Doctor

Review a specific saved Commander deck:

- Deterministic audit of counts, curve, roles, role gaps, legality, health, and bracket/salt.
- Structured Deck Brief for archetype, themes, win plans, Rule 0 limits, must-keep cards, and cards to avoid.
- Embedding-based candidate retrieval for cards that fill actual role gaps.
- Optional LLM coaching report that may only choose from validated candidate cards.
- Validation and optional second-pass verification to reject hallucinated cards, illegal color identities, and invalid cuts.
- Fingerprinted reports that are marked stale when the deck, tags, brief, guideline, or audit logic changes.
- Markdown and HTML export. Nothing is applied to the deck automatically.

### MTG Chat

An optional in-app chat at `/chat`. The app owns the conversation, tool schemas, tool execution, result compaction, validation, streaming, and persistent sessions; an OpenAI-compatible Unsloth Studio endpoint performs inference. Commander mentions scope deck tools to the matching saved deck. See [`docs/CHAT.md`](docs/CHAT.md).

### Local rules and glossary

The MCP server can search a local Comprehensive Rules database and keyword glossary. Rules text stays local and is never committed to the repository. See [`docs/RULES.md`](docs/RULES.md).

### MCP server

A FastMCP server exposes card search, deck inspection, deck review, and rules/glossary tools to AI agents. It can run over stdio, SSE, or streamable HTTP, with an optional MCPO proxy for OpenWebUI.

---

## Quick start

### Prerequisites

- Python 3.12+
- An `AllPrintings.sqlite` card database from [MTGJSON](https://mtgjson.com/downloads/all-files/)
- Docker + Docker Compose for the recommended all-in-one setup
- Optional: an OpenAI-compatible or Anthropic LLM for Commander Eval and Deck Doctor
- Optional: a local Unsloth Studio endpoint for MTG Chat

### Docker (recommended)

```bash
git clone https://github.com/pregameallstar/mtg-search.git
cd mtg-search

# Place the MTGJSON database in the project root
cp ~/Downloads/AllPrintings.sqlite .

# Create the environment file
cp .env.example .env

# Generate the required SearXNG secret and paste it into .env
python3 -c "import secrets; print(secrets.token_hex(32))"

# Build and start Flask, SearXNG, MCP SSE, and MCPO
docker compose up -d --build

# Follow startup logs
docker compose logs -f app
```

Open <http://localhost:5000>.

The stack has two services:

| Service | Purpose | Default host port |
|---|---|---|
| `app` | Flask web app, MCP SSE server, MCPO proxy | `5000`, `8765`, `8000` |
| `searxng` | Web research for Commander Eval | `8888` |

Published ports bind to `127.0.0.1` by default. Set `BIND_ADDR=0.0.0.0` in `.env` only if you deliberately want LAN access to every service. To expose only the MCP ports (`8765` SSE, `8000` MCPO) to a remote client such as Unsloth while keeping the Flask UI on loopback, set `MCP_BIND_ADDR=0.0.0.0`, and add the address clients use to `MCP_ALLOWED_HOSTS` (e.g. `MCP_ALLOWED_HOSTS=192.168.1.20:*`).

After the stack starts:

1. Open **Configuration → Database** and confirm the card database is seeded, or upload a database there.
2. Open **Configuration → Database → Build Now** to build the embedding index.
3. Open **Configuration → LLM Connection** to configure an LLM if you want Commander Eval, Deck Doctor, or MTG Chat.

Code changes are bind-mounted, but Python modules are loaded at process start: restart the app after editing `.py` files unless `FLASK_DEBUG=1` is set. `.html`, `.css`, and `.js` changes are served from the mounts. Rebuild only after changing `requirements.txt`:

```bash
docker compose build app
docker compose up -d app
```

---

## Required and optional data

| Data | Needed for | How to provide it |
|---|---|---|
| `AllPrintings.sqlite` | Search, card detail, decks, analysis | Download from MTGJSON and place in the project root; or upload through `/config` |
| Embedding index | Semantic similarity, Commander Eval retrieval, Deck Doctor candidates, strategy search | **Configuration → Database → Build Now**, or `python scripts/rebuild_embeddings.py` |
| `rules.sqlite` | MCP rules and glossary tools | `python scripts/ingest_rules.py`; create it before the first Docker start because Compose bind-mounts this path |
| Glossary entries | MCP glossary tools | `python scripts/ingest_glossary.py` (writes into `rules.sqlite`) |
| LLM API | Commander Eval, Deck Doctor reports, optional verification | OpenAI, Anthropic, or any compatible endpoint |
| SearXNG | Commander Eval web research | Included in Docker Compose; optional locally |
| Unsloth Studio | MTG Chat | Configure `STUDIO_*` variables or the LLM settings |
| Scryfall access | Card images and prices | Outbound network access; cached locally after first fetch |

Uploading a database through the Configuration page automatically validates it, deduplicates it to one row per unique English card, replaces the active database atomically, and starts an embedding rebuild.

The card database, embeddings, images, decks, reports, chats, and pricing cache are runtime data excluded from Git. Back them up if the install matters to you.

---

## Run locally

Docker is the recommended path because it wires up SearXNG and the MCP processes. To run the Flask app directly:

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Load the values into your shell; app.py does not read .env automatically
set -a
source .env
set +a

# Point the app at the card database if it is not in the project root
export MTG_DATABASE=/absolute/path/to/AllPrintings.sqlite

python app.py
```

Open <http://localhost:5000>.

Build optional local data:

```bash
# Semantic embeddings
python scripts/rebuild_embeddings.py --db "$MTG_DATABASE"

# Comprehensive Rules + glossary for the MCP server
python scripts/ingest_rules.py
python scripts/ingest_glossary.py
```

Run the MCP server separately if you need it:

```bash
# stdio (for a local MCP client)
python -m mtg.mcp_server

# SSE on localhost:8765
python -m mtg.mcp_server --transport sse --host 127.0.0.1 --port 8765
```

For local Commander Eval web research, point `SEARXNG_URL` at a SearXNG instance, for example `http://localhost:8888`.

---

## Configuration

Configuration is available in the app at **`/config`**. Environment variables remain the source of defaults.

### LLM and chat

| Variable | Default | Purpose |
|---|---|---|
| `LLM_BACKEND` | `openai` | `openai` or `anthropic` |
| `LLM_BASE_URL` | empty | Base URL for OpenAI-compatible APIs |
| `LLM_MODEL` | empty | Default model name |
| `LLM_API_KEY` | empty | API key; also configurable in the session |
| `LLM_TIMEOUT_SECONDS` | `120` | Bound for a single LLM request |
| `STUDIO_BASE_URL` | empty | Unsloth Studio OpenAI-compatible `/v1` endpoint for MTG Chat |
| `STUDIO_MODEL` | empty | Studio model name |
| `STUDIO_API_KEY` | empty | Studio API key |

`STUDIO_*` values take precedence for MTG Chat. Otherwise the chat falls back to the `LLM_*` values.

### Application and data

| Variable | Default | Purpose |
|---|---|---|
| `MTG_DATABASE` | `AllPrintings.sqlite` | Card database path used by Flask and MCP |
| `SECRET_KEY` | auto-generated | Flask session signing key; persisted to `.secret_key` |
| `PORT` | `5000` | Docker host port for Flask |
| `FLASK_HOST` | `127.0.0.1` local | Flask bind address |
| `FLASK_DEBUG` | empty | Set to `1` to enable Flask debug mode |
| `BIND_ADDR` | `127.0.0.1` | Host-side bind address for Docker-published ports |
| `MCP_BIND_ADDR` | `BIND_ADDR` | Host-side bind address for the MCP ports only (`8765`, `8000`) |
| `MAX_UPLOAD_BYTES` | `2147483648` | Maximum HTTP request body size |
| `MAX_INGEST_DECOMPRESSED_BYTES` | `4294967296` | Maximum decompressed database upload size |
| `HOST_UID` / `HOST_GID` | `1000` | Host user/group IDs for Docker file ownership |

### Search, pricing, and research

| Variable | Default | Purpose |
|---|---|---|
| `SEARXNG_URL` | `http://localhost:8888` | SearXNG endpoint for Commander Eval research |
| `PRICING_STORE` | `usd` | Default pricing store (`usd`, `usd_foil`, `eur`, etc.) |
| `PRICING_FETCH_WORKERS` | `6` | Bounded Scryfall price-fetch concurrency |

### MCP

| Variable | Default | Purpose |
|---|---|---|
| `MCP_SSE_PORT` | `8765` | MCP SSE port |
| `MCPO_PORT` | `8000` | MCPO proxy port |
| `MCP_HOST` | `127.0.0.1` local | MCP bind address |
| `MCP_ALLOWED_HOSTS` | loopback hosts | Comma-separated hosts allowed by MCP transport security |
| `MCP_ALLOWED_ORIGINS` / `MCP_CORS_ORIGINS` | loopback origins | Browser origins allowed to call MCP |
| `MCP_MAX_RESPONSE_CHARS` | `12000` | Hard cap for compact MCP responses |
| `MTG_RULES_DB` | `rules.sqlite` | Local rules/glossary database path |

### Docker Compose

| Variable | Purpose |
|---|---|
| `SEARXNG_SECRET` | Required SearXNG secret |
| `SEARXNG_HOST_PORT` | Host port for SearXNG (default `8888`) |
| `HOST_UID` / `HOST_GID` | Match your local user so bind-mounted files are owned correctly |

See [`.env.example`](.env.example) for the complete annotated template.

---

## Using the app

| Page | Route | What it does |
|---|---|---|
| Search | `/search` | Card search and card detail |
| Commander Finder | `/commanders` | Browse commander-eligible cards |
| Deck Builder | `/deck-builder` | Build and analyze decks |
| Saved Decks | `/saved-decks` | Browse, import, and delete saved decks |
| Deck Doctor | `/deck-review?deck=<name>` | Audit and review a saved deck |
| Deck Deep Dive | `/deck-deep-dive?deck=<name>` | Build a presentation report from the deck's tools |
| Compare Decks | `/compare-decks` | Diff two saved decks |
| Card Templates | `/card-templates` | Manage card packages and guideline templates |
| Similarity | `/similar` | Find mechanically similar cards |
| Commander Eval | `/commander-eval` | Analyze a commander |
| MTG Chat | `/chat` | Chat with deck, card, and rules tools |
| Configuration | `/config` | LLM, database, embeddings, MCP, prompts, banned/Game Changer policy |

### Keys and UI conventions

- Click any card to open the detail panel.
- Drag cards from search or similarity results into the Deck Builder.
- Drag a legendary creature onto the commander slot to make it the commander.
- Right-click cards in search results to add them to a saved deck.
- Right-click cards in a deck to move them between main deck and sections.
- The Deck Builder autosaves after edits.
- Use the History tab to snapshot, restore, and diff versions.
- `?embed=1` hides the sidebar and app chrome for embedded views.

### JSON and deck files

Saved decks live in `decks/` as JSON. Runtime subdirectories include:

```text
decks/
  <Deck_Name>.json
  _tags.json
  _history/
  _versions/
```

Other runtime stores:

```text
card_templates/    card and guideline templates
eval_reports/      saved Commander Eval reports
deck_reviews/      saved Deck Doctor reports
deck_deep_dives/   saved deep-dive manifests and HTML reports
prices/            Scryfall price cache
images/            cached card images
embeddings/        semantic index
chat_data/         MTG Chat SQLite database
prompt_store/      server-side custom prompts
```

---

## MCP server

The MCP server exposes 15 tools:

| Area | Tools |
|---|---|
| Card search | `semantic_search`, `search_cards`, `find_commanders`, `find_cards_by_effect`, `get_card`, `get_cards` |
| Rules | `search_rules`, `get_rule`, `rules_version`, `search_glossary`, `get_term` |
| Decks | `list_decks`, `get_deck`, `deck_cards`, `review_deck` |

By default, response-shaping tools return compact JSON capped by `MCP_MAX_RESPONSE_CHARS`. See [`docs/MCP_COMPACT.md`](docs/MCP_COMPACT.md) and [`docs/RETRIEVAL.md`](docs/RETRIEVAL.md).

### Claude Code / MCP client

Start the SSE server:

```bash
python -m mtg.mcp_server --transport sse --host 127.0.0.1 --port 8765
```

Then configure the client:

```json
{
  "mcpServers": {
    "mtg-search": {
      "type": "sse",
      "url": "http://localhost:8765/sse"
    }
  }
}
```

### OpenWebUI / MCPO

In Docker, MCPO is available on port `8000`:

```text
http://localhost:8000/openapi.json
```

### Security

The web app and MCP server have no built-in authentication. They are intended for local or trusted-network use. Keep MCP bound to loopback unless you intentionally expose it; if you publish it on a LAN, set `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` (or `MCP_CORS_ORIGINS`) explicitly. For anything beyond a trusted network, put the app behind a reverse proxy with authentication and TLS.

---

## Architecture

```text
Browser
  │
  ├── Flask web app (Jinja2 + JSON APIs)
  │     ├── SQLite card database (read-only at runtime)
  │     ├── JSON file stores (decks, templates, reports, chat)
  │     ├── Scryfall (images + prices, cached)
  │     ├── SearXNG (Commander Eval research)
  │     ├── LLM providers (Commander Eval, Deck Doctor, chat)
  │     └── local rules.sqlite (MCP rules + glossary)
  │
  └── MCP server (FastMCP)
        └── MCPO OpenAPI proxy for OpenWebUI
```

Key design choices:

- **No ORM.** Raw parameterized SQL over SQLite.
- **No frontend build step.** Vanilla JS and CSS served directly.
- **Read-only card DB.** The app runs with `PRAGMA query_only = ON`; the database is replaced atomically on ingest.
- **Files on disk for user data.** Decks, templates, reports, and caches are JSON/SQLite files under the project root.
- **Client-side deck rules.** The Deck Builder enforces Commander rules; core add-card endpoints also enforce server-side limits.
- **Session-based settings.** LLM keys and preferences live in the signed session cookie; custom prompts live server-side in `prompt_store/`.
- **Graceful degradation.** Search and deck building work without an LLM, SearXNG, or embeddings. Features that need those services explain what is missing.

---

## Project layout

```text
app.py                  Flask entry point: config, security headers, blueprint registration
mtg/
  blueprints/           Flask blueprints by feature area
    search.py           Search, card detail, Commander Finder, images, autocomplete
    similar.py          Similarity routes
    eval.py             Commander Eval analysis pipeline
    eval_landing.py     Commander Eval landing and saved reports
    decks.py            Deck Builder, Saved Decks, deck/history APIs
    deck_analysis.py    Role and deterministic deck-analysis APIs
    deck_review.py      Deck Doctor routes and jobs
    deep_dive.py        Deck Deep Dive page, jobs, and export
    deck_versions.py    Deck versions, diffs, and comparisons
    templates_bp.py     Card and guideline templates
    tags.py             Global tag catalog
    pricing.py          Scryfall price cache
    chat.py             MTG Chat agent loop and streaming
    config.py           Configuration, ingest, embeddings, MCP control
  card_query.py         Canonical search query builder
  roles.py              Shared role classifier
  bracket.py            Advisory bracket and salt estimator
  deck_rules.py         Commander deck validation
  deck_stats.py         Deterministic deck audit and fingerprinting
  deck_enrich.py        Deck card enrichment from SQLite
  deck_brief.py         Structured Deck Brief schema
  power_profile.py      Six-axis power profile and intent guardrails
  deep_dive.py          Deep-dive manifest, storage, and report generation
  deep_dive_html.py     Self-contained HTML renderer for deep dives
  deck_review.py        Deck Doctor pipeline
  deck_versions.py      Snapshot and comparison logic
  similarity.py         TF-IDF similarity engine
  embed.py              Embedding index build/search
  llm.py                OpenAI/Anthropic client and JSON repair
  websearch.py          SearXNG client
  prompts.py            LLM and chat system prompts
  ingest.py             Database upload/ingest pipeline
  dedup.py              Card database deduplication
  mcp_server.py         FastMCP server
  mcp_compact.py        MCP response compaction
  mcp_control.py        MCP process status/restart helpers
  rules_store.py        Local rules and glossary access
  shared.py             Shared constants, DB helpers, Jinja helpers
templates/              Jinja2 templates
static/                 CSS and vanilla JavaScript
scripts/                Ingest, embedding rebuild, benchmarks, schema export
tests/                  Pytest suite, including QuickJS deck-builder tests
docs/                   Chat, MCP, retrieval, and rules documentation
searxng/                SearXNG configuration
docker-compose.yml      App + SearXNG
Dockerfile              Python 3.12 image with non-root user
docker-entrypoint.sh    Starts and supervises Flask, MCP SSE, and MCPO
```

For deeper implementation details, see [`ARCHITECTURE.md`](ARCHITECTURE.md), [`PROJECT_MAP.md`](PROJECT_MAP.md), and [`PROJECT_OVERVIEW.md`](PROJECT_OVERVIEW.md). Some line counts in those documents are historical; the structure and behavior notes are the useful parts.

---

## Testing

The test suite covers search/query building, cards, roles, brackets, deck rules, deck analysis, Deck Doctor, similarity, embeddings-adjacent logic, LLM parsing, chat, MCP compaction, and the Deck Builder JavaScript model. The JS tests use a QuickJS harness, so no browser is required.

```bash
source venv/bin/activate
pip install -r requirements.txt
pip install pytest quickjs

python -m pytest
```

Useful subsets:

```bash
python -m pytest tests/test_deck_builder.py
python -m pytest tests/test_search_api.py
python -m pytest tests/test_chat.py
python -m pytest tests/test_mcp_compact.py
```

Benchmark and maintenance scripts live in `scripts/` (`bench_semantic.py`, `bench_find_commanders.py`, `bench_find_effects.py`, `bench_rules.py`, `audit_deck_types.py`).

---

## Troubleshooting

### “Card database not seeded” or a 503 on card pages

Place `AllPrintings.sqlite` in the project root or set `MTG_DATABASE` to its path, then restart. You can also upload it through **Configuration → Database**.

### Semantic search returns nothing

Build the embedding index: **Configuration → Database → Build Now**. For local installs:

```bash
python scripts/rebuild_embeddings.py --db "$MTG_DATABASE"
```

The embedding model is downloaded on first use and requires network access.

### Commander Eval runs but has no web research

Check `SEARXNG_URL`. In Docker it should be `http://searxng:8080`; locally it is usually `http://localhost:8888`. Commander Eval still runs without web research.

### LLM errors in Commander Eval, Deck Doctor, or Chat

Open `/config` and verify the backend, base URL, model, and API key. For a compatible endpoint, the base URL should be the API root expected by the OpenAI SDK. Raise `LLM_TIMEOUT_SECONDS` for slow local models.

### MCP works locally but not from another machine

The server binds loopback by default. Set `MCP_HOST=0.0.0.0` intentionally, then configure `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` / `MCP_CORS_ORIGINS` for the remote client. Do not expose an unauthenticated MCP port to the public internet.

### Commander banned list and Game Changers

The **Configuration → Commander Banned List & Game Changers** section lets an administrator edit:

- The Commander banned list (one card name per line).
- The Game Changer list, organized into editable categories.
- Category names: add, rename, or remove categories as Wizards updates them.

Changes are stored in `config_data/card_policy.json` and take effect immediately across search, deck legality/analysis, brackets, Deck Doctor, and MCP tools. The **Permanent Fast Mana** category continues to drive the Bracket 3/4 fast-mana limits. A **Reset to Built-in Defaults** button removes the custom file and restores the built-in Game Changer snapshot and database Commander bans.

The same data is available through `GET /config/card-policy` and `POST /config/card-policy` (JSON or form; mutations require the session CSRF token via `X-CSRF-Token` or `csrf_token`).

### Docker bind mounts create directories instead of files

Docker can create a directory when bind-mounting a host file that does not exist. The app handles several of these cases, but the simplest fix is to create the expected file before starting the stack, or run the relevant ingest script first.

### Reset local configuration

Delete `.secret_key` to force a new session key. Remove `.env` and recreate it from `.env.example` to reset environment defaults. User data lives in the runtime directories listed above; back those up before removing them.

---

## Documentation

| Document | Contents |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Deep implementation and data-model guide |
| [`PROJECT_MAP.md`](PROJECT_MAP.md) | Tool-by-tool file, route, and integration index |
| [`PROJECT_OVERVIEW.md`](PROJECT_OVERVIEW.md) | User-facing feature reference |
| [`DECK_BRIEF.md`](DECK_BRIEF.md) | Structured Deck Brief schema and Deck Doctor constraints |
| [`docs/CHAT.md`](docs/CHAT.md) | MTG Chat architecture, Studio setup, sessions |
| [`docs/MCP_COMPACT.md`](docs/MCP_COMPACT.md) | Compact MCP response format |
| [`docs/RETRIEVAL.md`](docs/RETRIEVAL.md) | Embedding index and semantic retrieval |
| [`docs/RULES.md`](docs/RULES.md) | Local Comprehensive Rules and glossary ingest |
| [`BUGS_BACKLOG.md`](BUGS_BACKLOG.md) | Historical bug notes and acceptance criteria |
| [`QA_DEEP_DIVE_REPORT.md`](QA_DEEP_DIVE_REPORT.md) | Prior QA findings and fixes |

---

## Data sources and attribution

- Card data: [MTGJSON](https://mtgjson.com)
- Card images and prices: [Scryfall](https://scryfall.com)
- Web research: [SearXNG](https://searxng.github.io/searxng/)
- Embeddings: [`all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) via [Sentence Transformers](https://www.sbert.net/)
- Rules and glossary: Wizards of the Coast published rules and keyword glossary, stored locally

Magic: The Gathering is a trademark of Wizards of the Coast. This project is an unofficial, unaffiliated self-hosted tool.

---

## License

MIT
