# MCP compact responses

The MCP server (`mtg/mcp_server.py`) is consumed by a small local model with an
8k context window. Before these changes a single `get_deck` or `review_deck`
call returned ~67–70k characters, which made the tools unusable.

## Defaults

All response-shaping tools default to compact output:

| tool | default | legacy shape |
|---|---|---|
| `semantic_search` | `compact=true` | `compact=false` |
| `search_cards` | `compact=true` | `compact=false` |
| `find_commanders` | `compact=true` | `compact=false` |
| `find_cards_by_effect` | `compact=true` | `compact=false` |
| `get_deck` | `compact=true` | `compact=false` |
| `review_deck` | `compact=true` | `compact=false` |
| `deck_cards` | compact rows (new tool) | — |

`get_card`, `list_decks` keep their existing shape. Every tool is wrapped by
`mtg.mcp_compact.fit_response`, which enforces `MCP_MAX_RESPONSE_CHARS`
(default 12,000) and marks truncation with `"truncated": true` plus a hint.

## Compact search rows

Search tools return `{"count": N, "results": [...]}` as minified JSON. Each row
contains `name`, `manaValue`, `type`, `colorIdentity`, `text` (oracle),
`setCode`, `setName`, `number`, and `score` for `semantic_search`. Pass
`fields=[...]` to select a subset. Aliases: `mv`/`mana_value`, `ci`,
`oracle`/`oracle_text`, `set`/`set_code`, `set_name`, `collector_number`.

Set filtering is available on both search tools via `set_code`.

## semantic_search defaults

`semantic_search` returns the **nearest matches, not an exhaustive list**. Use
`search_cards` for enumerable criteria (type, mana value, color, set, exact
oracle text). Defaults:

* `limit=8`
* `legal_only=true` — require Commander-legal (or `format`) **paper** cards.
  Vanguard (`PVAN`), Mystery Booster playtest (`CMB2`/`MB2` entries without
  legality), un-sets, Arena/MTGO-only cards, and sticker/planechase sets are
  excluded. Set `legal_only=false` to opt out; `format="modern"` etc. changes
  the legality check.
* `color_identity_rule="within"` — the card identity must be a **subset** of the
  requested colors. This is the default for **both** `search_cards` and
  `semantic_search`, so "cards in U/B" means identity ⊆ {U,B} everywhere.
  Colorless cards are included (they are legal in any deck); when present,
  compact responses carry a note and colored matches are ordered first. Use
  `"at_least"` to require the card to contain all requested colors, or
  `"exact"` for equality.
* `min_score=0.0` — results below this similarity score are dropped.
* Results carry `score`; compact output includes a `note` that the list is not
  exhaustive.

For category words, pass `card_type` as well: mana rocks → `card_type="Artifact"`,
equipment → `card_type="Equipment"`, lands → `card_type="Land"`.

## get_deck compact table

`get_deck(name)` returns a text table:

```
Deck: Cloud, Ex-Soldier
Commander: Cloud, Ex-SOLDIER | WRG | MV 5 | Legendary Creature — Human Soldier Mercenary | FIC 168
Counts: main=99, commander=1, Maybeboard=32, Original Precon Cards=19, Sideboard=0
Columns: qty|name|type|mv|ci|set
1|Ash Barrens|Land|0|-|TMC
...
Sets: TMC=Tarkir: Dragonstorm Commander; FIC=Final Fantasy Commander; ...
```

* `include_oracle=true` appends a `text` column.
* `include_sections=true` lists maybeboard/sideboard cards (counts are always
  reported). Sections are omitted by default so the table stays under ~6k chars
  for a 100-card deck.
* `fields=[...]` chooses columns; `number` is available this way.
* Set names are emitted once in the `Sets:` legend to keep per-card lines short.

## review_deck compact audit

Returns counts, legality, curve, role counts, `roleGaps` as
`{role: "actual/target"}`, `surplus`, bracket/salt signals, health and warnings.
Per-card `cardRoles` and each role's card list are omitted. With
`include_candidates=true`, compact output adds candidate names only.

## deck_cards

Targeted deck queries: `type_line` substring, `role` (e.g. `Ramp`,
`Targeted Removal`, aliases like `draw`/`removal`), mana value range,
`include_oracle` (default true), `limit` (default 60, applied per board) and
`include_sections` (default false).

The response always states its scope. Main board only (default):

```json
{"deck":"...","scope":["main"],"count":19,"totalMatched":19,
 "sections":{"Maybeboard":3,"Original Precon Cards":2},
 "stats":{"scope":["main"],"count":19,"totalManaValue":47,
          "averageManaValue":2.47,"roundedManaValue":2,
          "averageEquipCost":2.84,"roundedEquipCost":3},
 "filters":{...},"cards":[...]}
```

`sections` is a match-count map so a caller can say "18 in the main board, plus
3 in the Maybeboard and 2 in the precons" without a second call. With
`include_sections=true` the rows are grouped per board:

```json
{"deck":"...","scope":["main","Maybeboard","Original Precon Cards"],
 "count":24,"totalMatched":24,
 "main":{"count":19,"totalMatched":19,"cards":[...]},
 "sections":{"Maybeboard":{"count":3,"totalMatched":3,"cards":[...]}, ...}}
```

Equipment rows carry two fields:

* `equip_cost` — raw parsed value for fidelity: integer (`2`), symbol string
  (`"3W"`), or a non-mana clause (`"Pay 2 life"`).
* `equip_cost_value` — normalized total mana value, safe to average. Colored,
  hybrid and phyrexian pips count 1 each; generic symbols count their number.
  `"3W"` → 4, `"{2}{U}{U}"` → 4, `"0"` → 0, `"{X}"` → 0. A dash, a non-mana
  cost, or no equip line → `null`.

Both fields are present for every Equipment row, including `null` values.

`stats` is computed server-side over the returned rows, with the same `scope`:
`count`, `totalManaValue`, `averageManaValue` (2 decimals), and
`roundedManaValue` (nearest whole, half up). `averageEquipCost` and
`roundedEquipCost` are present only when every returned row has a numeric
`equip_cost_value`. Models should report these numbers directly instead of
summing rows themselves.

## Parameter aliases and numeric coercion

To prevent zero-result false negatives from cross-tool spelling differences:

* `search_cards` accepts `card_type` (for `type_line`), `oracle_text` (for
  `oracle`), and `mv_min`/`mv_max` (for `mana_value_min`/`mana_value_max`).
* `semantic_search` accepts `type_line` (for `card_type`).
* All mana-value parameters on every tool accept numeric strings such as
  `"1"` or `"3"`.
* `search_cards` has a `role` filter (`Ramp`, `Card Draw`, `Targeted Removal`,
  `Board Wipe`, `Tutor`, `Protection`, `Recursion`, `Win Condition`, etc.)
  backed by the same classifier as Deck Doctor. Role queries scan all cards
  matching the other filters and are slower than SQL-only filters.

Primary names win when both spellings are supplied. Empty results include a
tool-specific hint: `search_cards` explains that `oracle` is an exact substring
and suggests a shorter fragment or `semantic_search`; `semantic_search` says it
is nearest-match-only and points to `search_cards`.

## Explicit nulls

Some clients serialize every optional parameter as `null`. The MCP boundary
(`mtg.mcp_server._install_null_tolerance`) drops nulls for **optional**
parameters before Pydantic validation, so they behave exactly like omitted keys
and the schema defaults apply. This is a single wrapper around
`ToolManager.call_tool`; new tools and parameters inherit it automatically.

Required parameters are not dropped. An explicit null still fails, with a clear
message such as:

```
deck_cards: required parameter(s) name cannot be null.
```

Input schemas and defaults are unchanged; null tolerance is a boundary
behaviour, not a new parameter.

## Semantic retrieval

`semantic_search` encodes a richer document per card (name, type line,
keywords, role tags, oracle text), applies a curated Commander jargon map
(`mtg/jargon.json`), and strips redundant color/type words when the
corresponding filter is set. The index is deliberately reproducible; see
`docs/RETRIEVAL.md` for the benchmark and rebuild command.

## find_commanders (strategy composition)

`find_commanders(strategy, color_identity="", color_identity_rule="within",
limit=8, legal_only=true, compact=true)` answers questions such as "which
commanders suit a voltron deck in UBG?". It is composition, not a single SQL
filter:

1. Normalise the strategy text and match it against `mtg/strategy_patterns.json`
   (keys + synonyms). The original wording is matched first; jargon expansion is
   only a fallback, so "voltron" does not accidentally match the "counters"
   strategy via its "+1/+1 counters" expansion.
2. Run one `search_cards` query per oracle fragment
   (`type_line="Legendary Creature"`, color identity, `oracle=fragment`,
   Commander legality).
3. Merge and dedupe by card name; rank by the number of distinct fragments
   matched, then EDHREC rank.

Each result carries `matchedOn` (the fragments that matched), plus
`matchedFragments`, `matchedStrategies` and a note that this is a deterministic
mechanical match, not a curated tier list. Unknown strategies fall back to
`semantic_search` restricted to Legendary Creatures and set
`strategyUnmatched=true` with the known-strategy list.

The tool runs one search per fragment (5 for voltron, 3 for spellslinger,
etc.); measured latency is roughly 130–360 ms for 8 results on the reference
host.

## find_cards_by_effect (effect composition)

`find_cards_by_effect(effect, color_identity="", color_identity_rule="within",
type_line="", mana_value_max=99, limit=8, legal_only=true, compact=true)` is the
effect analogue of `find_commanders`. It resolves `effect` through
`mtg/effect_patterns.json` (families + synonyms), adds short content phrases
derived from the input wording, runs `search_cards(oracle=fragment, ...)` per
fragment, merges/dedupes, and ranks by family fragments matched, then derived
fragments, then EDHREC rank. `matchedOn` explains each result.

Families seeded: `artifact_cost`, `activated_ability_cost`, `reanimate`,
`return_to_hand`, `haste`, `scry_trigger`, `token_on_draw`, `cost_reduction`,
`asymmetric_wipe`. Each family has a broad synonym set covering verb/noun
variants ("reduces the cost of casting artifacts", "cost reduction for
artifacts", "cheaper artifacts", "artifact spells cost less", "discount on
artifacts", "artifacts cost less to cast"). Matching is token-based and tolerant
of plural/verb inflections, so "reduces" matches "reduce" and "casting" matches
"cast". Unknown effects fall back to `semantic_search` and set
`effectUnmatched=true` with the known-family list. One failed exact phrase is
never treated as proof that no card exists.

## Missing decks

`get_deck`, `deck_cards`, and `review_deck` return a structured result for an
unknown name:

```json
{"found": false, "requested": "Runo Stromkir",
 "hint": "Known decks: ...",
 "suggestions": ["Runo Stromkirk", "..."]}
```

This is distinct from a valid but empty deck (which has `found` absent and a
`count` of 0 in its normal response).

## Rules and glossary tools

Five read-only tools use the local `rules.sqlite` (built by
`scripts/ingest_rules.py` and `scripts/ingest_glossary.py`; see `docs/RULES.md`):

* `search_rules(query, limit=8, source="", number_prefix="")` — FTS5/BM25 over
  rule text and section titles; source `""`/`cr`/`commander`.
* `get_rule(number)` — exact rule plus direct subrules.
* `rules_version()` — version, effective date, source URL, fetched_at,
  rule_count, glossary_count.
* `search_glossary(query, limit=8)` and `get_term(term)` — official glossary.

Empty searches return `{count:0, results:[], hint}`. The database is local-only
and gitignored; rules text is not published by the server.

## Type resolution and the dedup caveat

The card database is deduplicated to one printing per card (the latest release),
but a saved deck may reference any printing. `deck_cards`, `get_deck`, and the
canonical card lookups therefore resolve type data by `scryfallId` first and by
card **name** second, and select the front face (`side='a'`) of double-faced
cards. This is why `deck_cards(type_line="Equipment")` finds Skullclamp even
though the deck's MSC 210 printing was dropped in favour of SLZ 113: the card
is an Equipment regardless of which printing the deck references. The front-face
selection also fixes DFCs whose back-face type previously leaked into deck
queries (e.g. Serah Farron showing as an Artifact instead of a Creature).

Audit (`python scripts/audit_deck_types.py`): across all 7 decks and every
board, 667 rows, **0** `types`/`supertypes` disagreements, **42** rows whose
printing was dropped by deduplication, and **358** rows whose canonical
subtypes are not stored in the deck JSON (the deck schema has no `subtypes`
field; queries fill it from the canonical record).

The MSC import is not re-parsing or truncating type lines: all 574 MSC rows in
the local database match Scryfall's `type_line` exactly. Tome of Legends is
`Artifact — Book` on Scryfall for every printing (including MSC 223), so the
`Book` subtype is genuine and is not removed.

## search_cards literal matching

`keyword_search` was removed; use `search_cards` for literal matching:

* `search_cards(oracle="whenever you draw")` — exact substring in oracle text.
* `search_cards(name="Sword of")` — substring in the card name.
* `search_cards(query="...")` — **soft relevance** text across name/type/oracle.

Explicit filters (type, mana value, color, set, role, rarity, format, name,
oracle) take precedence. `query` may narrow results, but if it would reduce a
non-empty structured result set to zero, the tool returns the structured set
ranked by similarity to the query with `"queryIgnored": true` and a hint.
`oracle` is the explicit exact-substring filter and may return zero.

An empty result returns `{"count": 0, "results": [], "hint": ...}` instead of a
zero-byte response.

## Schema export

`python scripts/export_tool_schemas.py` reads the running server
(`initialize` → `tools/list`) and writes `docs/tool-schemas.json`.
