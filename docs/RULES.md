# Rules and glossary

The MCP server has a local Comprehensive Rules + keyword glossary database.
Rules text is copyrighted and must stay local; `rules.sqlite` is gitignored.

## Sources and versions

* Rules page: <https://magic.wizards.com/en/rules> — the ingest script scrapes
  the newest dated `MagicCompRules YYYYMMDD.txt` link (never hardcoded).
* Current installed version: **20260925** (effective **2026-09-25**),
  3,172 rows (3,108 general CR + 64 Commander rows), plus **55** glossary
  entries.
* Commander material: CR section 903 rows are tagged `source='commander'`, and
  the Commander format page (rules, brackets, Game Changers) is ingested as
  `CMDR.*` rows under the same source.
* Glossary: <https://magic.wizards.com/en/keyword-glossary>.
* Manifests: `rules_manifest.json`, `glossary_manifest.json`.

## Refresh procedure

```bash
# Refresh to the newest rules link (idempotent; no-op if sha256 unchanged)
python scripts/ingest_rules.py

# Refresh the keyword glossary
python scripts/ingest_glossary.py
```

Useful flags:

```bash
python scripts/ingest_rules.py --dry-run
python scripts/ingest_rules.py --force        # re-ingest same sha
python scripts/ingest_rules.py --source-url /path/to/MagicCompRules.txt
python scripts/ingest_glossary.py --dry-run
```

The scripts:

1. fetch and validate the source, parse numbered rules/sections/continuations,
2. abort if the source is not the Comprehensive Rules or the parse is <95% of
   the current count,
3. build `*_new` tables and swap them in one transaction,
4. copy the previous database to `rules.sqlite.bak` for rollback,
5. write a manifest.

Roll back with:

```bash
cp rules.sqlite.bak rules.sqlite
```

## Tools

* `search_rules(query, limit=8, source="", number_prefix="")`
* `get_rule(number)`
* `rules_version()`
* `search_glossary(query, limit=8)`
* `get_term(term)`

`source` is `""` (all), `cr` (general rules), or `commander` (section 903 plus
the format/bracket page). FTS5 uses the porter tokenizer; queries try an
all-terms match first, then an OR recall fallback. BM25 scores are exposed as
positive values (higher is better).

## Benchmark

`benchmarks/rules_questions.json` has 20 questions with expected numbers.
`scripts/bench_rules.py` reports search recall@5, MRR, and get_rule exact-hit
rate.

Current result: **search_rules R@5 = 0.8000, MRR = 0.5642; get_rule exact =
1.0000** (`benchmarks/results/rules.json`). Four questions still miss the
expected rule in the top 5: responding after blockers, casting an instant on an
opponent's turn, how many commanders are allowed, and the general definition of
a token. Those are FTS term-overlap/BM25 ranking gaps, not missing rules;
`get_rule` still finds the exact numbers.

The database is not committed. A fresh checkout must run both ingest scripts
before the rules tools return data.
