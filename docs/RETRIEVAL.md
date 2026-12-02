# Semantic retrieval

`semantic_search` is a nearest-match tool, not an exhaustive search. This
document covers how the index is built, how queries are prepared, how quality
is measured, and how to rebuild the index reproducibly.

## Document template

Every unique English front face is encoded as one document:

```
{name}. {type line}. Keywords: {keywords}. Roles: {role tags}. {oracle text}
```

Name, type line, keywords and role tags are placed **first** because
`all-MiniLM-L6-v2` truncates at ~256 tokens. Role tags come from
`mtg.roles.classify_roles` (Ramp, Card Draw, Targeted Removal, Protection,
Counters, etc.). The type line carries subtypes such as `Equipment`, which is
what lets a "voltron" query reach Equipment cards instead of cards that merely
mention "commander".

## Query preparation

1. **Filter-word stripping** (`mtg.embed.strip_filter_terms`): when
   `color_identity` is set, color/guild/shard words whose letters are within the
   requested identity are removed. When `card_type` is set, matching type words
   are removed. Example: `"blue black green voltron"` with
   `color_identity="UBG"` becomes `"voltron"`.
2. **Jargon expansion** (`mtg.embed.expand_query`): a data-driven map in
   `mtg/jargon.json` (70+ Commander terms) appends literal descriptions. Example:
   `voltron` → `equipment auras hexproof indestructible evasion +1/+1 counters
   commander damage`; `aristocrats` → `sacrifice a creature dies drain life ...`.
   Matching is whole-phrase and plural-tolerant. Edit the JSON to audit/extend
   the map; no code change is required.

## Benchmark

`benchmarks/semantic_retrieval.json` contains 28 queries with expected card
names, split into:

* `mechanical` (14) — structural filters (color, type, mana value) with
  expected cards from role/type knowledge.
* `concept` (14) — hand-curated Commander concepts.
* `dev` (14) and `heldout` (14); the held-out half was not used to choose the
  document template, jargon entries, or filter-stripping rules.

Run:

```bash
python scripts/bench_semantic.py --label final
python scripts/bench_semantic.py --split heldout
python scripts/bench_semantic.py --validate
```

The runner uses `semantic_search(..., limit=8, compact=false, legal_only=true,
color_identity_rule="within")` and reports recall@8 and MRR per query and
overall, plus split/category summaries. Front-face names are used for matching
so DFC rows compare correctly.

## Rebuild

```bash
python scripts/rebuild_embeddings.py
```

This reads `AllPrintings.sqlite`, writes vectors/metadata atomically to
`embeddings/`, and records `model`, `doc_version`, and prefixes in
`embeddings/build_info.json`. A running MCP server picks up the new index on its
next search. Rebuild time on the reference CPU is roughly 2–3 minutes for 35k
cards; the model weights are cached by `sentence-transformers`.

The model is configurable with `MTG_EMBED_MODEL` (default
`all-MiniLM-L6-v2`). BGE models get a query instruction prefix and E5 models get
`query:`/`passage:` prefixes automatically (`mtg.embed.model_prefixes`). If you
change the model, rebuild the index and re-run the benchmark; vectors from a
different model cannot be mixed.

## Results

Baseline was recorded before any retrieval change, against the old oracle-text-only
index (doc v1). Each row is the full 28-query benchmark; `R@8` is mean recall@8,
`MRR` is mean reciprocal rank. The held-out half (14 queries) was not used to
choose the document template, jargon entries, or stripping rules.

| Step | Model | R@8 | MRR | dev R@8/MRR | held-out R@8/MRR | mechanical R@8/MRR | concept R@8/MRR |
|---|---|---:|---:|---|---|---|---|
| Baseline (oracle only) | MiniLM-L6-v2 | 0.0489 | 0.0967 | 0.0799 / 0.1488 | 0.0179 / 0.0446 | 0.0310 / 0.0506 | 0.0668 / 0.1429 |
| 1. Rich document | MiniLM-L6-v2 | 0.0538 | 0.0911 | 0.0867 / 0.1631 | 0.0208 / 0.0191 | 0.0617 / 0.0787 | 0.0459 / 0.1036 |
| 2. Jargon expansion | MiniLM-L6-v2 | 0.0804 | 0.1846 | 0.1059 / 0.2269 | 0.0549 / 0.1423 | 0.0706 / 0.1501 | 0.0901 / 0.2190 |
| 3. Filter stripping | MiniLM-L6-v2 | 0.1146 | 0.1804 | 0.1148 / 0.2250 | 0.1144 / 0.1357 | 0.1390 / 0.1417 | 0.0901 / 0.2190 |
| 4. `search_cards(role=...)` | MiniLM-L6-v2 | — | — | — | — | — | — |
| 5. Color-order boost | MiniLM-L6-v2 | 0.1242 | 0.2089 | 0.1250 / 0.2250 | 0.1233 / 0.1928 | 0.1582 / 0.1988 | 0.0901 / 0.2190 |
| Optional model test | bge-small-en-v1.5 | 0.1516 | 0.2164 | 0.1662 / 0.2798 | 0.1369 / 0.1531 | 0.2011 / 0.2321 | 0.1020 / 0.2007 |

What moved:

* **Rich document (1):** mechanical recall roughly doubled, but concept recall and
  MRR fell. Net: neutral-to-slightly-positive recall, slightly worse MRR.
* **Jargon expansion (2):** the largest single gain, especially MRR and concept
  queries. Both dev and held-out improved.
* **Filter stripping (3):** large mechanical and held-out recall gain; MRR was
  essentially flat overall (slightly down).
* **Role filter (4):** does not affect the semantic benchmark; it adds a
  structural, enumerable path in `search_cards` for strategy questions.
* **Color-order boost (5):** orders colored matches ahead of colorless ones for
  `within`/`at_most`; this also lifted mechanical and held-out recall/MRR.
* **BGE-small:** improves overall and held-out recall/MRR, but concept MRR is
  slightly lower than MiniLM. See the decision below.

### Worst remaining queries (MiniLM, final)

1. `m01 green one-mana mana dorks` — returned `Loam Dryad, Harvest Mage,
   Brown Ouphe, Orochi Leafcaller, Citanul Stalwart, Viridian Acolyte,
   Llanowar Mentor, Saruli Caretaker`; none in the expected canonical set.
2. `c01 cards that punish drawing extra cards` — returned `Hoarder's Greed,
   Brush with Death, Temporary Truce, Insatiable Avarice, Shredder's Revenge,
   Heartwarming Redemption, Grave Consequences, Cruel Ultimatum`.
3. `c11 cheap blue interaction that bounces` — returned `Fantastic Bounce,
   Bounce Chamber, Bounce Off, Brackish Blunder, Bigfin Bouncer, Special Move,
   Fumble, Bouncer's Beatdown`.

The motivating failure is fixed, however: `semantic_search("voltron commander
blue black green", color_identity="UBG")` now returns Equipment/Aura cards
(`Ring of Evos Isle`, `Thran Power Suit`, `Aquitect's Defenses`, `Shadowspear`,
…) instead of `The Prismatic Piper` / `Commander's Plate` / a Faerie.

### Model-swap decision

`bge-small-en-v1.5` is a clear improvement on recall (0.1242 → 0.1516) and MRR
(0.2089 → 0.2164), including the held-out split, at the same 384 dimensions.
(The BGE row was measured before the final color-order tweak, so it is a
conservative comparison.)
It was tested but **not made the default** because:

* the weights are a ~130 MB download not currently cached in the serving
  container/image; a first search after a container rebuild would need network;
* the index must be rebuilt (~3 minutes for 35k cards on the reference CPU)
  and the model cannot be mixed with the existing MiniLM vectors;
* no new Python dependency is needed (`sentence-transformers` is already used),
  and index size/query latency are comparable.

If the model weights are pre-cached or baked into the image, switching is
justified. To enable it: set `MTG_EMBED_MODEL=BAAI/bge-small-en-v1.5`, run
`python scripts/rebuild_embeddings.py`, and restart the server. The code already
applies the BGE query prefix and records it in `embeddings/build_info.json`.

## Strategy-commander benchmark

`benchmarks/strategy_commanders.json` contains 8 strategy queries with
hand-picked expected commanders (voltron UBG, aristocrats B, spellslinger UR,
tokens GW, counters GU, lands G, lifegain W, reanimator B).
`scripts/bench_find_commanders.py` compares the previous single-search path
(`search_cards(type_line="Legendary Creature", color_identity=..., query=strategy)`)
with `find_commanders`.

| Path | R@8 | MRR | Avg latency |
|---|---:|---:|---:|
| Before: `search_cards(query=strategy)` | 0.2083 | 0.4208 | — |
| After: `find_commanders` | **0.4792** | **0.7292** | **257 ms** |

The expected sets are hand-picked canonical commanders, not exhaustive; some
strategy queries still return mechanically valid but less-popular commanders
(e.g. aristocrats/counters), which is why recall is below 1.0. The tool's note
and `matchedOn` make the mechanical basis auditable.

## Effect benchmark

`benchmarks/effect_queries.json` has 8 effect queries with hand-picked real
answers (artifact cost reducers, activated-ability cost reducers, BW
reanimation, BW return-to-hand, UG haste granters, scry triggers, token-on-draw,
asymmetric wipes). `scripts/bench_find_effects.py` compares one exact oracle
substring search with `find_cards_by_effect`.

| Path | R@8 | MRR | Avg latency |
|---|---:|---:|---:|
| Before: one `search_cards(oracle=effect)` | 0.0000 | 0.0000 | — |
| After: `find_cards_by_effect` | **0.8667** | **0.8750** | **315 ms** |

The exact-phrase path returned zero for all eight natural-language effect
queries; the composed path returns the expected artifact cost reducers,
activated-ability cost reducers, BW reanimation/return-to-hand legends, UG haste
granters, scry triggers, token-on-draw cards, and asymmetric wipes. The
natural-language synonym audit (including "reduces the cost of casting
artifacts") left recall unchanged at 0.8667/MRR 0.8750 while fixing the
previously unmatched phrasing. The one
lower-recall case is BW reanimation/return-to-hand: the tools surface
mechanically valid legends, but some canonical names rank below the 8-result
window; raise `limit` to see them.

## Rules benchmark

The rules/glossary layer has its own benchmark:
`benchmarks/rules_questions.json` (20 questions) and `scripts/bench_rules.py`.
Current: `search_rules` R@5 **0.8000**, MRR **0.5642**, `get_rule` exact-hit
**1.0000**. See `docs/RULES.md` for the ingest/update procedure.
