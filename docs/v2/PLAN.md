# MTG Search 2.0: draft plan (2026-12-29)

**Status: approved to start** (owner, 2026-12-29). Work happens on the `v2` branch; `main` stays the live 1.0.

## Goal
Rebuild MTG Search on a more modern base, keeping what it does today and the data already in it. It is mainly a tool for organising, building, updating and analysing Commander decks.

**Scope (owner, 2026-12-29):** every current function is used and stays, except Compare Decks, which is dropped. Comparing a deck with its own earlier snapshots (History) stays.

## Design direction
Owner: minimal, but clear; the current layout feels squished. Layout approved by the owner; the mockup is kept locally (it holds real deck data).

- **The deck is the workspace.** Its commander and key figures stay at the top; tools are tabs on that deck.
- **Card tools sit beside the deck** (owner requirement, 2026-12-29): search, similar, commander and templates in a panel that stays open and can be closed. Drag cards from it onto the deck or any section, and between the deck and sections.
- **Larger tools use the deck area** as tabs; the card panel can stay open next to them.
- **Manage tags where you use them** (owner question, 2026-12-29): "+ New tag" in the tag bar, the card menu and the multi-select bar (the last two apply it at once); right-click a tag to rename, recolour or delete it. Tags are shared across decks, as today.
- **Act on several cards at once** (owner requirement, 2026-12-29): Ctrl-click or Shift-click to select, then add or remove tags, or move them together.
- **Right-click any card** (owner requirement, 2026-12-29) for its actions: tags, move to, copies, note, mark for removal, details, similar cards, remove. The three-dot button opens the same menu. The hover preview never covers the row.
- **Tags readable at a glance** (owner, 2026-12-29): two views, switchable and remembered. **One line** puts short coloured badges next to the mana cost; **Two lines** puts full tag names under the card name. No fixed tag columns. A tag bar with counts highlights matching cards, including untagged ones.
- **Each tag gets its own colour and editable short code.** Today 11 of 22 tags share one green. Import should offer new colours and a merge of duplicates such as "Draw" and "Card Draw".
- **Suggested tags:** offer the automatically detected role for untagged cards, applied only when accepted.
- **Cards first.** A multi-column list with a card preview on hover. Row controls appear when needed.
- **One navigation bar**, replacing the sidebar plus tool panel.
- Designed for a laptop screen (1440 × 900) first.

## What exists today
From the repository docs, file measurements and a test run. Most source files have not been read yet.

- Flask, Jinja templates, plain JavaScript, SQLite card database, JSON files for user data.
- 80 web routes, 15 MCP tools, about 63,000 lines including tests and styles.
- `static/deck-builder.js` is about 9,400 lines; templates hold about 4,000 lines of inline script.
- Tests on a copy of the local code with the real card database: 820 passed, 5 skipped.

## Approach
Rewrite the web layer and the interface. **Port** the rules and analysis code (roles, brackets, deck rules, deck stats, power profile, similarity, card query) instead of rewriting it: it encodes hard-won behaviour and much of it is separate from Flask.

Build on the `v2` branch of the same repository, run it beside 1.0 on different ports with a **copy** of the data, and switch only when it matches.

## Proposed stack
| Layer | 1.0 | 2.0 |
| --- | --- | --- |
| API | Flask | FastAPI with typed request and response models |
| Interface | Jinja and plain JavaScript | React, TypeScript, Vite |
| Card data | SQLite, read-only | Same |
| Your data | JSON files | SQLite, with JSON export |
| Checks | pytest, QuickJS | pytest, linting, type checks, a few browser tests |
| Running | One container supervising three processes | One process per Compose service |

A lighter option for the interface is server-rendered pages with HTMX. It suits search well and the deck builder poorly.

## Improvements
**Built into the rewrite**
1. The server checks every deck change, so the browser, chat and MCP follow the same rules.
2. One implementation of card roles, rather than separate ones in the browser and server.
3. Real APIs between tools; no reading one page's HTML from another.
4. Long AI jobs saved to disk, so a restart does not lose them.
5. Settings and API keys kept on the server, not in the browser cookie.
6. **Other devices on the home network can use it, without a password** (owner decision: nothing sensitive is stored). Saved API keys are never sent back to the browser. Not for exposure to the internet.
7. The deck builder split into small, testable parts.

**After it matches 1.0 (choose any)**
- Track cards you own and filter searches and suggestions by them.
- Phone-friendly layout.
- Import a deck from a deck-site link.
- Choose which printing of a card a deck shows (needs more card data).

## Phases
Each ends with something you can try or verify.

| Phase | Work | Done when |
| --- | --- | --- |
| 0. Protect | Commit and push local changes, tag 1.0, back up data | Tag on GitHub; a restore of decks is tested |
| 1. Record behaviour | List every feature; save 1.0 outputs for fixed searches, deck audits, brackets and MCP calls | You confirm the list and mark what you no longer need |
| 2. First slice | Open a deck in the new workspace; search and add a card | The layout works for you; results match 1.0 |
| 3. Core and data | Port analysis code; import decks, versions, history, templates, tags and reports | Counts and audits match; import can be rerun |
| 4. Deck builder | Editing, sections, history, outline, hand simulator, power profile | You build and edit a real deck in it |
| 5. Analysis tools | Similarity, Commander Eval, Deck Doctor, Deep Dive | Outputs checked against 1.0 |
| 6. Agents and settings | MCP (same tool names), chat, configuration, card database updates | Your MCP clients work unchanged |
| 7. Switch | Side-by-side use, final import, cutover | You accept it; 1.0 stays available to go back to |

While 2.0 is being built, limit 1.0 to bug fixes so the target stops moving.

## Using this to test Foreman
The cloud model writes a short specification and checks; the local model implements one small piece; the checks and you judge it. Ported modules are a good start. Large interface files are a poor one.

**Proposed first task:** port `mtg/similarity.py` (about 300 lines, no internal imports) with type hints and the same behaviour. Check: the existing `tests/test_similarity.py` passes unchanged. It needs the new repository set up first and a test container image that includes pytest.

## Decisions (owner, 2026-12-29)
1. Interface: React with TypeScript.
2. Every current tool stays except Compare Decks.
3. Reachable from other devices on the home network, with no password.
4. A `v2` branch in this repository.
5. First local-model task accepted.
