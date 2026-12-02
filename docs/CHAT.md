# MTG Chat (app-owned harness)

`/chat` is an interactive chat inside MTG Search. Unsloth Studio performs the
inference. MTG Search owns the conversation, tool schema, tool execution, result
compaction, validation, streaming, and persistent sessions.

## Architecture

```text
Browser
  -> MTG Search /api/chat/stream
       -> SQLite chat store (sessions + messages + tool events)
       -> Unsloth Studio /v1/chat/completions  (tools forwarded, not executed)
       <- OpenAI tool_calls
       -> MTG Search executes the tool in-process
            mtg.mcp_server.get_card / deck_cards / search_rules / ...
       -> compact result, append as role=tool, repeat
       <- final answer tokens
  <- NDJSON: session, start, delta, tool_start, tool_end, error, done
```

Studio never calls the MTG MCP server for this page. It only returns tool calls;
the app runs the tools and sends the results back.

## Files

| Path | Purpose |
|---|---|
| `mtg/blueprints/chat.py` | routes, agent loop, tool registry, compaction, guards |
| `mtg/chat_store.py` | SQLite sessions, messages, persisted tool events, and settings |
| `templates/chat.html` | chat page, session rail, help text |
| `static/chat.css` | chat layout and session styles |
| `static/chat.js` | streaming client, session list, tool display |
| `tests/test_chat.py` | offline loop, guard, compaction, session, and parser tests |
| `chat_data/` | generated SQLite database (gitignored) |

The chat prompt default lives in `mtg/prompts.py` as `CHAT_SYSTEM_PROMPT`. The
custom value is stored in the chat database's `settings` table under
`chat_prompt`.

## Configuration

Studio:

```dotenv
STUDIO_BASE_URL=http://192.168.50.246:8888/v1
STUDIO_MODEL=commander-tool-v5
STUDIO_API_KEY=sk-unsloth-...
```

The app falls back to `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`, so the
Configuration page also works. `STUDIO_*` wins when both are set.

MTG Chat system prompt: **Configuration → MTG Chat Prompt**. It is saved in
`chat_data/chat_sessions.sqlite` and applies to every MTG Chat session. Leave it
blank (or reset it) to use the built-in `CHAT_SYSTEM_PROMPT`.

`docker-compose.yml` mounts `./chat_data` and passes `STUDIO_*` into the
container. Restart after changing them:

```bash
docker compose up -d app
```

## Studio prerequisites

1. Load the adapter as a LoRA with its own chat template (`is_lora=true`,
   `chat_template_override` = the adapter's `chat_template.jinja`). Without the
   override, v5 emits malformed tool calls.
2. Use at least **16,384 context**. The 15 tool schemas are about 5,000 prompt
   tokens; 4,096 leaves no room for history or results.
3. Use an API key. Studio's keyless access does not apply when it is bound to
   `0.0.0.0`.

The chat page shows the loaded model and warns below 16k.

## Commander mentions

- Type `@` in the composer to autocomplete a commander from the saved decks.
- The mention unit is the **commander name**, not the deck name or card name.
- Selecting a commander inserts a chip and, for that session, becomes the
  active commander context shown in the chat header.
- The header chip can be cleared with `×`.
- The app passes only the commander name and the matching saved deck name(s) to
  the model. It does **not** inject deck counts, card lists, briefs, or audit
  results. The MCP deck tools remain the source of deck facts.
- Deck tools are scoped deterministically:
  - `deck_cards`, `get_deck`, and `review_deck` auto-fill the referenced saved
    deck when the model omits the name.
  - Explicit saved deck names are normalized to the exact saved name.
  - Unknown deck names get a corrective error instead of querying a
    hallucinated deck.
- `@` is intentionally limited to commanders. Cards, tags, and arbitrary decks
  are not mention types.

## Main deck only

The composer has a **Main deck only** option, enabled by default. It applies to
deck tool results before the model sees them:

- `deck_cards` drops the `sections` map.
- `get_deck` drops `sections` from JSON and rewrites the compact `Counts:` line
  to keep only `main` and `commander`.
- `list_decks` drops the per-deck `sections` map.
- `review_deck` drops `audit.counts.sections`.

Uncheck it when the question should include Maybeboard, sideboard, or other
saved sections.

## Sessions

- Sessions and messages are stored in `chat_data/chat_sessions.sqlite`.
- Each session stores its title, optional active commander, created/updated
  timestamps, user and assistant messages, message mentions, and the tool calls
  made for each assistant message.
- The session rail supports opening, creating, renaming, deleting, and retrying
  sessions.
- **Retry** re-runs the latest user message. The previous assistant answer is
  replaced only when the retry succeeds; a failed retry leaves the old answer
  intact.
- A new session is created on the first message. Its title comes from that
  message unless it was renamed first.
- The browser sends only the new user message; the server loads prior history
  from SQLite. Refreshing or reopening a session restores the conversation and
  its tool-call rows.
- Sessions are app-wide, not per-user. The app has no login; this matches its
  loopback-first posture.

## Agent loop

- Tool schemas come from the app's live `mtg.mcp_server` registry
  (`mcp.list_tools()`), not a copied JSON file.
- The app sends `tools` and `tool_choice: "auto"` to Studio. It does **not** set
  `enable_tools` or `mcp_enabled`, so Studio returns tool calls instead of
  executing them.
- Returned calls are filtered to the tool's schema, nulls are dropped, and
  compact/safe defaults are forced:
  - `get_card` is projected onto name, cost, type, oracle text, stats, rarity,
    set, legalities, and up to five rulings.
  - `deck_cards` defaults `include_oracle=false`, but an explicit
    `include_oracle=true` from the model is honored.
  - `get_deck` runs compact and defaults `include_oracle=false`, but an explicit
    request is honored.
  - `review_deck` runs compact without candidates by default.
  - list limits are capped.
- Identical calls in one request are suppressed and return a corrective message
  instead of executing twice.
- `get_rule` only accepts a number that was returned by `search_rules`, or a
  number that appears in the conversation. A guessed number gets an error, not
  a fabricated citation.
- Each result is capped at 8,000 characters and the whole turn at 24,000
  characters. The model may make at most 8 tool calls over 4 rounds.
- If Studio returns an empty turn after a successful tool result, the app
  retries once without tools and asks the model to answer from the results
  already provided.
- When the user asks to list or show cards and a card tool returns rows, the
  app renders the list deterministically from those rows. This prevents the
  model from replacing a requested list with a summary or inventing abilities.
  Oracle text is included only when the tool result contains it.
- Follow-up deck filters are composed. For “those/these/them” questions after a
  `deck_cards` query, the previous `type_line` / role / mana range is retained
  or narrowed. Asking “how many of those are creatures?” after an Artifact
  query becomes an `Artifact Creature` query, not a separate Creature query.
- Graveyard recursion questions are pre-fetched with
  `deck_cards(role="Recursion", include_oracle=true)` and filtered
  deterministically for cards that return or put an artifact card from the
  graveyard. The count and matching cards are rendered from the tool rows, not
  from the model’s memory.

## API

`GET /api/chat/status` returns the Studio URL, auth state, loaded model, context
length, and a warning when the context is too small.

`GET /api/chat/mentions?q=...` returns commander autocomplete entries with
colors and matching saved deck names.

`GET /api/chat/sessions` lists sessions. `POST /api/chat/sessions` creates one.
`GET /api/chat/sessions/<id>` returns the session and its messages.
`PATCH` renames a session and/or sets `commander_name` (send `null` to clear it).
`DELETE` removes it and its messages. Non-GET calls require the session CSRF
token.

`POST /api/chat/stream` accepts JSON:

```json
{
  "session_id": "optional-existing-session-id",
  "message": "How many lands are in @Cloud, Ex-Soldier?",
  "mentions": [{"type": "commander", "name": "Cloud, Ex-SOLDIER"}],
  "use_tools": true,
  "main_deck_only": true,
  "max_tokens": 700
}
```

Omit `session_id` to start a new session. A mention sets the session's active
commander; later turns inherit it until cleared.

To retry the latest message, send `{"session_id": "...", "retry": true}` with no
`message`. The server re-runs the last user message, skips appending a duplicate
user message, and replaces the previous assistant answer only after the new
answer is generated successfully.

The endpoint returns NDJSON:

- `{"type":"session","id":...,"title":"...","commander_name":"...","commander_colors":"..."}`
- `{"type":"start","model":...}`
- `{"type":"tool_start","id":...,"tool":"get_card","arguments":{"name":"Sol Ring"}}`
- `{"type":"tool_end","id":...,"tool":"get_card","summary":"card=Sol Ring, ..."}`
- `{"type":"delta","text":"..."}`
- `{"type":"error","error":"..."}`
- `{"type":"done","elapsed_ms":...}`

The endpoint requires the session CSRF token in `X-CSRF-Token` and rejects
cross-origin requests. The Studio API key never reaches the browser.

## Current limits

- The model still has weak rules synthesis. The harness retrieves `source="cr"`
  and blocks guessed rule numbers, but it may not combine two rules correctly.
  A deterministic rules pre-pass is the next improvement.
- Tool calls run sequentially. A review that asks for many cards is slower than
  it needs to be.
- `semantic_search` and `find_cards_by_effect` load the sentence-transformer
  model in the web process on first use. The first such query can take tens of
  seconds.
- Sessions are app-wide. Anyone who can reach the app can read them.
- Stop aborts the browser request. The in-flight tool call or Studio request is
  cancelled by the disconnect, but there is no explicit upstream cancel.
- The app uses its own card/deck data, which may differ from the trainer-side
  MCP server. That is intentional.
- One Studio model is shared by every browser session.

## Next steps

1. Add a deterministic rules evidence pre-pass for keyword-interaction questions.
2. Add quick actions on a referenced commander: Audit, Find cuts, Suggest adds,
   Mana base, Explain deck.
3. Add deck mutation with confirmation. Recommended adds go into a dedicated
   **LLM Recommended** section, never directly into the main deck.
4. Run independent tool calls concurrently.
5. Add a compact tool-result cache per session.
6. Add session search and export.
