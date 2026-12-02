"""Tests for the app-owned MTG chat harness."""

from __future__ import annotations

import json

import pytest

import app as app_module
import mtg.blueprints.chat as chat
import mtg.chat_store as chat_store


@pytest.fixture()
def client(monkeypatch):
    for name in (
        "STUDIO_BASE_URL",
        "STUDIO_API_KEY",
        "STUDIO_MODEL",
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def isolated_chat(tmp_path, monkeypatch):
    """Keep every chat test off the real chat_data DB and decks/ directory."""
    monkeypatch.setattr(chat_store, "DB_PATH", str(tmp_path / "chat_sessions.sqlite"))
    monkeypatch.setattr(chat_store, "_initialized_path", None)
    chat_store.init_db()
    monkeypatch.setattr(chat, "_commander_index", lambda: [])
    monkeypatch.setattr(chat, "_COMMANDER_CACHE", None)
    yield


@pytest.fixture()
def chat_db(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_store, "DB_PATH", str(tmp_path / "chat_sessions.sqlite"))
    monkeypatch.setattr(chat_store, "_initialized_path", None)
    chat_store.init_db()
    yield


@pytest.fixture()
def commanders(monkeypatch):
    data = [
        {
            "name": "Cloud, Ex-Soldier",
            "colors": "W, U, B, R, G",
            "decks": ["Cloud, Ex-Soldier"],
        },
        {
            "name": "Alela, Artful Provocateur",
            "colors": "W, U, B",
            "decks": ["Alela, Artful Provocateur"],
        },
    ]
    monkeypatch.setattr(chat, "_commander_index", lambda: data)
    yield data


def _configure_studio(test_client):
    with test_client.session_transaction() as session:
        session["_csrf_token"] = "test-csrf"
        session["studio_base_url"] = "http://studio.test:8888/v1"
        session["studio_api_key"] = "sk-test"
        session["studio_model"] = "commander-tool-v5"


def _fake_registry(monkeypatch, funcs):
    tools = []
    properties = {}
    callables = {}
    for name, (func, schema) in funcs.items():
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": f"fake {name}",
                    "parameters": {"type": "object", "properties": schema},
                },
            }
        )
        properties[name] = schema
        callables[name] = func
    monkeypatch.setattr(chat, "_TOOLS_CACHE", tools)
    monkeypatch.setattr(chat, "_TOOL_FUNCS", callables)
    monkeypatch.setattr(chat, "_TOOL_PROPERTIES", properties)


def _events(response):
    return [
        json.loads(line)
        for line in response.get_data(as_text=True).splitlines()
        if line.strip()
    ]


def test_chat_page_renders(client):
    with client.session_transaction() as session:
        session["_csrf_token"] = "test-csrf"
    response = client.get("/chat")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "MTG Chat" in body
    assert 'id="chat-input"' in body
    assert 'id="chat-session-list"' in body
    assert 'id="chat-retry"' in body
    assert "Use MTG tools" in body
    assert "Main deck only" in body
    assert "Look up cards, decks, rules, and prices" in body
    assert 'id="chat-system"' not in body


def test_chat_status_unconfigured(client):
    response = client.get("/api/chat/status")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["configured"] is False
    assert "No Studio URL" in payload["error"]


def test_chat_status_reports_loaded_model(client, monkeypatch):
    _configure_studio(client)

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {
                        "id": "commander-tool-v5",
                        "context_length": 16384,
                        "loaded": True,
                    }
                ]
            }

    monkeypatch.setattr(chat.httpx, "get", lambda *args, **kwargs: FakeResponse())
    payload = client.get("/api/chat/status").get_json()
    assert payload["configured"] is True
    assert payload["authenticated"] is True
    assert payload["loaded"][0]["id"] == "commander-tool-v5"
    assert payload["warning"] is None


def test_chat_status_warns_on_small_context(client, monkeypatch):
    _configure_studio(client)

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {
                        "id": "commander-tool-v5",
                        "context_length": 8192,
                        "loaded": True,
                    }
                ]
            }

    monkeypatch.setattr(chat.httpx, "get", lambda *args, **kwargs: FakeResponse())
    payload = client.get("/api/chat/status").get_json()
    assert "16,384" in payload["warning"]


def test_chat_stream_requires_csrf(client):
    response = client.post(
        "/api/chat/stream",
        json={"messages": [{"role": "user", "content": "What does Sol Ring do?"}]},
    )
    assert response.status_code == 403
    assert "CSRF" in response.get_json()["error"]


def test_chat_stream_rejects_non_user_tail(client):
    _configure_studio(client)
    response = client.post(
        "/api/chat/stream",
        json={"messages": [{"role": "assistant", "content": "Hello"}]},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 400
    assert "last message" in response.get_json()["error"]


def test_chat_stream_runs_app_owned_tool_loop(client, monkeypatch):
    _configure_studio(client)
    calls = []

    def fake_get_card(name):
        calls.append(name)
        return {
            "name": "Sol Ring",
            "manaCost": "{1}",
            "manaValue": 1.0,
            "type": "Artifact",
            "text": "{T}: Add {C}{C}.",
            "legalities": {"commander": "Legal", "legacy": "Banned"},
        }

    _fake_registry(monkeypatch, {"get_card": (fake_get_card, {"name": {"type": "string"}})})

    turns = {"n": 0}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        turns["n"] += 1
        if turns["n"] == 1:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "name": "get_card",
                        "arguments": '{"name": "Sol Ring"}',
                    }
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        assert any(
            message.get("role") == "tool" and message.get("tool_call_id") == "call_0"
            for message in messages
        )
        yield {"type": "delta", "text": "Sol Ring is an artifact."}
        yield {
            "type": "turn_end",
            "text": "Sol Ring is an artifact.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "messages": [{"role": "user", "content": "What does Sol Ring do?"}],
            "use_tools": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    types = [event["type"] for event in events]
    assert types[0] == "start"
    assert "tool_start" in types
    assert "tool_end" in types
    assert "delta" in types
    assert types[-1] == "done"

    start = next(event for event in events if event["type"] == "tool_start")
    assert start["tool"] == "get_card"
    assert start["arguments"] == {"name": "Sol Ring"}

    end = next(event for event in events if event["type"] == "tool_end")
    assert end["summary"] == "card=Sol Ring, manaCost={1}, manaValue=1.0, type=Artifact"
    assert calls == ["Sol Ring"]

    answer = "".join(
        event.get("text", "") for event in events if event["type"] == "delta"
    )
    assert answer == "Sol Ring is an artifact."


def test_empty_answer_retries_without_tools(client, monkeypatch):
    _configure_studio(client)

    def fake_get_card(name):
        return {"name": name, "type": "Artifact", "text": "{T}: Add {C}{C}."}

    _fake_registry(
        monkeypatch,
        {"get_card": (fake_get_card, {"name": {"type": "string"}})},
    )
    calls = []

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        calls.append(use_tools)
        if len(calls) == 1:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "name": "get_card",
                        "arguments": '{"name": "Sol Ring"}',
                    }
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        if len(calls) == 2:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [],
                "usage": None,
                "finish_reason": "stop",
            }
            return
        yield {"type": "delta", "text": "Sol Ring is an artifact."}
        yield {
            "type": "turn_end",
            "text": "Sol Ring is an artifact.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "messages": [{"role": "user", "content": "What does Sol Ring do?"}],
            "use_tools": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    answer = "".join(
        event.get("text", "") for event in events if event["type"] == "delta"
    )
    assert answer == "Sol Ring is an artifact."
    assert calls == [True, True, False]
    assert events[-1]["type"] == "done"


def test_guessed_rule_number_is_blocked(client, monkeypatch):
    _configure_studio(client)
    rule_calls = []
    _fake_registry(
        monkeypatch,
        {"get_rule": (lambda number: rule_calls.append(number) or {"found": True}, {"number": {"type": "string"}})},
    )

    turns = {"n": 0}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        turns["n"] += 1
        if turns["n"] == 1:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "name": "get_rule",
                        "arguments": '{"number": "608.2"}',
                    }
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        yield {
            "type": "turn_end",
            "text": "I need a rule search first.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "messages": [{"role": "user", "content": "How does trample work?"}],
            "use_tools": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    end = next(event for event in events if event["type"] == "tool_end")
    assert "not returned by search_rules" in end["summary"]
    assert rule_calls == []


def test_rule_number_from_search_results_is_allowed(monkeypatch):
    calls = []
    _fake_registry(
        monkeypatch,
        {
            "get_rule": (
                lambda number: calls.append(number)
                or {"found": True, "number": number, "text": "text"},
                {"number": {"type": "string"}},
            )
        },
    )
    state = {
        "allowed_rules": {"702.19b"},
        "question": "How does trample work?",
        "seen": set(),
        "tool_chars": 0,
    }
    result = chat._execute_tool("get_rule", {"number": "702.19b"}, state)
    assert result["found"] is True
    assert calls == ["702.19b"]


def test_duplicate_tool_call_is_suppressed(monkeypatch):
    calls = []

    def fake_get_card(name):
        calls.append(name)
        return {"name": name, "type": "Artifact"}

    _fake_registry(
        monkeypatch,
        {"get_card": (fake_get_card, {"name": {"type": "string"}})},
    )
    state = {
        "allowed_rules": set(),
        "question": "What does Sol Ring do?",
        "seen": set(),
        "tool_chars": 0,
    }
    first = chat._execute_tool("get_card", {"name": "Sol Ring"}, state)
    second = chat._execute_tool("get_card", {"name": "Sol Ring"}, state)
    assert first["name"] == "Sol Ring"
    assert "Duplicate tool call" in second["error"]
    assert calls == ["Sol Ring"]


def test_compact_card_drops_full_scryfall_payload():
    card = {
        "name": "Sol Ring",
        "manaCost": "{1}",
        "manaValue": 1.0,
        "type": "Artifact",
        "text": "{T}: Add {C}{C}.",
        "artist": "Titus Lunter",
        "flavorText": "Jace could see the sunlight.",
        "legalities": {"uuid": "x", "commander": "Legal", "legacy": "Banned"},
        "rulings": [{"date": "2020-01-01", "text": "Ruling text."}],
        "unrelated": {"huge": "payload"},
    }
    compact = chat._compact_card(card)
    assert compact["name"] == "Sol Ring"
    assert compact["legalities"] == {"commander": "Legal", "legacy": "Banned"}
    assert compact["rulings"][0]["text"] == "Ruling text."
    assert "artist" not in compact
    assert "flavorText" not in compact
    assert "unrelated" not in compact


def test_studio_turn_parses_tool_call_deltas(monkeypatch):
    cfg = {
        "base_url": "http://studio.test:8888/v1",
        "api_key": "sk-test",
        "model": "commander-tool-v5",
    }

    class FakeResponse:
        status_code = 200

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"role":"assistant"}}]}'
            yield (
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
                '"id":"call_0","type":"function","function":{"name":"get_card",'
                '"arguments":"{\\"name\\": \\"Sol Ring\\"}"}}]}}]}'
            )
            yield 'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}'
            yield "data: [DONE]"

        def read(self):
            return b""

    class FakeStream:
        def __enter__(self):
            return FakeResponse()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(chat.httpx, "stream", lambda *args, **kwargs: FakeStream())
    events = list(
        chat._studio_turn(cfg, [{"role": "user", "content": "Sol Ring?"}], [], 100, True)
    )
    turn = events[-1]
    assert turn["type"] == "turn_end"
    assert turn["tool_calls"] == [
        {
            "id": "call_0",
            "name": "get_card",
            "arguments": '{"name": "Sol Ring"}',
        }
    ]
    assert turn["finish_reason"] == "tool_calls"


def test_chat_stream_without_tools_is_plain_chat(client, monkeypatch):
    _configure_studio(client)
    _fake_registry(monkeypatch, {})
    seen = {}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        seen["tools"] = tools
        seen["use_tools"] = use_tools
        yield {"type": "delta", "text": "Hello."}
        yield {
            "type": "turn_end",
            "text": "Hello.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "messages": [{"role": "user", "content": "Say hello."}],
            "use_tools": False,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    assert seen == {"tools": [], "use_tools": False}
    assert events[-1]["type"] == "done"
    assert "".join(e.get("text", "") for e in events if e["type"] == "delta") == "Hello."


def test_chat_prompt_uses_configuration(monkeypatch):
    monkeypatch.setattr(
        chat_store, "get_setting", lambda key, default="": "CUSTOM CHAT PROMPT"
    )
    assert chat._system_prompt({}) == "CUSTOM CHAT PROMPT"
    assert chat._system_prompt({"system": "OVERRIDE"}) == "OVERRIDE"


def test_config_page_saves_chat_prompt(client, chat_db):
    with client.session_transaction() as session:
        session["_csrf_token"] = "test-csrf"
    response = client.post(
        "/config/",
        data={
            "csrf_token": "test-csrf",
            "save_chat_prompt": "1",
            "chat_prompt": "CUSTOM CHAT PROMPT",
        },
    )
    assert response.status_code in (302, 303)
    assert chat_store.get_setting("chat_prompt") == "CUSTOM CHAT PROMPT"
    page = client.get("/config/").get_data(as_text=True)
    assert "MTG Chat Prompt" in page
    assert "CUSTOM CHAT PROMPT" in page


def test_session_api_create_rename_delete(client, chat_db):
    _configure_studio(client)
    created = client.post(
        "/api/chat/sessions",
        json={"title": "Test chat"},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert created.status_code == 201
    session_id = created.get_json()["session"]["id"]

    listed = client.get("/api/chat/sessions").get_json()["sessions"]
    assert [item["id"] for item in listed] == [session_id]
    assert listed[0]["title"] == "Test chat"

    renamed = client.patch(
        f"/api/chat/sessions/{session_id}",
        json={"title": "Renamed chat"},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert renamed.status_code == 200
    assert renamed.get_json()["session"]["title"] == "Renamed chat"

    deleted = client.delete(
        f"/api/chat/sessions/{session_id}",
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert deleted.status_code == 200
    assert client.get("/api/chat/sessions").get_json()["sessions"] == []


def test_session_stream_persists_messages(client, chat_db, monkeypatch):
    _configure_studio(client)
    calls = []

    def fake_get_card(name):
        calls.append(name)
        return {
            "name": "Sol Ring",
            "manaCost": "{1}",
            "manaValue": 1.0,
            "type": "Artifact",
            "text": "{T}: Add {C}{C}.",
        }

    _fake_registry(
        monkeypatch,
        {"get_card": (fake_get_card, {"name": {"type": "string"}})},
    )

    turns = {"n": 0}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        turns["n"] += 1
        if turns["n"] == 1:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "name": "get_card",
                        "arguments": '{"name": "Sol Ring"}',
                    }
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        yield {"type": "delta", "text": "Sol Ring is an artifact."}
        yield {
            "type": "turn_end",
            "text": "Sol Ring is an artifact.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"message": "What does Sol Ring do?", "use_tools": True},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    session_event = next(event for event in events if event["type"] == "session")
    session_id = session_event["id"]
    assert session_event["title"] == "What does Sol Ring do?"

    listed = client.get("/api/chat/sessions").get_json()["sessions"]
    assert listed[0]["id"] == session_id
    assert listed[0]["message_count"] == 2

    detail = client.get(f"/api/chat/sessions/{session_id}").get_json()
    assert detail["title"] == "What does Sol Ring do?"
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    assistant = detail["messages"][1]
    assert assistant["content"] == "Sol Ring is an artifact."
    assert assistant["tool_events"][0]["tool"] == "get_card"
    assert calls == ["Sol Ring"]


def test_retry_requires_session(client):
    _configure_studio(client)
    response = client.post(
        "/api/chat/stream",
        json={"retry": True},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 400
    assert "session_id" in response.get_json()["error"]


def test_retry_without_user_message(client, chat_db):
    _configure_studio(client)
    session = chat_store.create_session("Empty session")
    response = client.post(
        "/api/chat/stream",
        json={"session_id": session["id"], "retry": True, "use_tools": False},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 400
    assert "no user message" in response.get_json()["error"]


def test_retry_replaces_old_assistant(client, chat_db, monkeypatch):
    _configure_studio(client)
    session = chat_store.create_session("Retry test")
    chat_store.append_message(session["id"], "user", "What does Sol Ring do?")
    chat_store.append_message(session["id"], "assistant", "OLD ANSWER")

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        assert messages[-1]["content"] == "What does Sol Ring do?"
        yield {"type": "delta", "text": "NEW ANSWER"}
        yield {
            "type": "turn_end",
            "text": "NEW ANSWER",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"session_id": session["id"], "retry": True, "use_tools": False},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    answer = "".join(
        event.get("text", "") for event in events if event["type"] == "delta"
    )
    assert answer == "NEW ANSWER"
    detail = client.get(f"/api/chat/sessions/{session['id']}").get_json()
    assert [message["role"] for message in detail["messages"]] == [
        "user",
        "assistant",
    ]
    assert detail["messages"][1]["content"] == "NEW ANSWER"


def test_retry_failure_keeps_old_assistant(client, chat_db, monkeypatch):
    _configure_studio(client)
    session = chat_store.create_session("Retry failure")
    chat_store.append_message(session["id"], "user", "What does Sol Ring do?")
    chat_store.append_message(session["id"], "assistant", "OLD ANSWER")

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        yield {"type": "error", "error": "Studio failed."}
        yield {
            "type": "turn_end",
            "text": "",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "error",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"session_id": session["id"], "retry": True, "use_tools": False},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    assert any(event["type"] == "error" for event in events)
    detail = client.get(f"/api/chat/sessions/{session['id']}").get_json()
    assert [message["role"] for message in detail["messages"]] == [
        "user",
        "assistant",
    ]
    assert detail["messages"][1]["content"] == "OLD ANSWER"


def test_commander_mentions_autocomplete(client, commanders):
    payload = client.get("/api/chat/mentions", query_string={"q": "cloud"}).get_json()
    assert [item["name"] for item in payload["commanders"]] == [
        "Cloud, Ex-Soldier"
    ]
    assert payload["commanders"][0]["decks"] == ["Cloud, Ex-Soldier"]


def test_mention_entries_from_payload_and_text(commanders):
    assert chat._mention_entries(
        {"mentions": [{"type": "commander", "name": "Cloud, Ex-Soldier"}]}, None
    )[0]["name"] == "Cloud, Ex-Soldier"
    assert chat._mention_entries(
        {}, "What about @Cloud, Ex-Soldier?"
    )[0]["name"] == "Cloud, Ex-Soldier"
    with pytest.raises(ValueError):
        chat._mention_entries({"mentions": "Unknown Commander"}, None)
    with pytest.raises(ValueError):
        chat._mention_entries(
            {"mentions": [{"type": "card", "name": "Cloud, Ex-Soldier"}]}, None
        )


def test_commander_mention_scopes_deck_tools(client, chat_db, commanders, monkeypatch):
    _configure_studio(client)
    calls = []

    def fake_deck_cards(name, **kwargs):
        calls.append((name, kwargs))
        return {
            "deck": name,
            "count": 37,
            "returnedCount": 37,
            "cards": [],
        }

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {"name": {"type": "string"}, "type_line": {"type": "string"}},
            )
        },
    )

    turns = {"n": 0}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        turns["n"] += 1
        if turns["n"] == 1:
            assert "REFERENCED COMMANDER: Cloud, Ex-Soldier" in messages[0]["content"]
            assert "Cloud, Ex-Soldier" in messages[0]["content"]
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {"id": "call_0", "name": "deck_cards", "arguments": "{}"}
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        yield {"type": "delta", "text": "37 lands."}
        yield {
            "type": "turn_end",
            "text": "37 lands.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "message": "How many lands are in @Cloud, Ex-Soldier?",
            "mentions": [{"type": "commander", "name": "Cloud, Ex-Soldier"}],
            "use_tools": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    session_event = next(event for event in events if event["type"] == "session")
    assert session_event["commander_name"] == "Cloud, Ex-Soldier"
    assert session_event["commander_colors"].startswith("W")
    assert calls and calls[0][0] == "Cloud, Ex-Soldier"

    session_id = session_event["id"]
    detail = client.get(f"/api/chat/sessions/{session_id}").get_json()
    assert detail["commander_name"] == "Cloud, Ex-Soldier"
    assert detail["messages"][0]["mentions"][0]["name"] == "Cloud, Ex-Soldier"

    cleared = client.patch(
        f"/api/chat/sessions/{session_id}",
        json={"commander_name": None},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["session"]["commander_name"] is None


def test_deck_tool_guard_rejects_unknown_deck(monkeypatch, commanders):
    calls = []

    def fake_deck_cards(name, **kwargs):
        calls.append(name)
        return {"deck": name, "count": 0, "cards": []}

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {"name": {"type": "string"}, "type_line": {"type": "string"}},
            )
        },
    )
    state = {
        "allowed_rules": set(),
        "question": "How many lands?",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
    }
    result = chat._execute_tool("deck_cards", {"name": "Wrong Deck"}, state)
    assert "Unknown saved deck" in result["error"]
    assert calls == []

    result = chat._execute_tool("deck_cards", {}, state)
    assert result["deck"] == "Cloud, Ex-Soldier"
    assert calls == ["Cloud, Ex-Soldier"]


def test_deck_oracle_request_is_respected():
    on = chat._prepare_arguments(
        "deck_cards", {"name": "Alela, Artful Provocateur", "include_oracle": True}
    )
    assert on["include_oracle"] is True
    off = chat._prepare_arguments(
        "deck_cards", {"name": "Alela, Artful Provocateur"}
    )
    assert off["include_oracle"] is False
    get_on = chat._prepare_arguments(
        "get_deck", {"name": "Alela, Artful Provocateur", "include_oracle": True}
    )
    assert get_on["include_oracle"] is True
    assert "Never invent card abilities" in chat.DEFAULT_SYSTEM
    assert "Do not replace a requested list" in chat.DEFAULT_SYSTEM


def test_list_intent_renders_actual_card_list(client, monkeypatch):
    _configure_studio(client)

    def fake_deck_cards(name, role="", **kwargs):
        if role == "Ramp":
            return json.dumps(
                {
                    "deck": name,
                    "count": 1,
                    "cards": [
                        {
                            "name": "Arcane Signet",
                            "type": "Artifact",
                            "manaValue": 2,
                            "colorIdentity": "",
                            "setCode": "FRC",
                            "roles": ["Ramp"],
                            "text": (
                                "{T}: Add one mana of any color in your "
                                "commander's color identity."
                            ),
                        }
                    ],
                }
            )
        return json.dumps(
            {
                "deck": name,
                "count": 1,
                "cards": [
                    {
                        "name": "Dismal Backwater",
                        "type": "Land",
                        "manaValue": 0,
                        "colorIdentity": "B, U",
                        "setCode": "TDM",
                        "roles": ["Lands", "Lifegain"],
                        "text": (
                            "This land enters tapped. When this land enters, "
                            "you gain 1 life. {T}: Add {U} or {B}."
                        ),
                    }
                ],
            }
        )

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "type_line": {"type": "string"},
                    "include_oracle": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
            )
        },
    )
    calls = []

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        calls.append(use_tools)
        if len(calls) == 1:
            yield {
                "type": "turn_end",
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "name": "deck_cards",
                        "arguments": (
                            '{"name": "Alela, Artful Provocateur", '
                            '"role": "Ramp", "include_oracle": true}'
                        ),
                    },
                    {
                        "id": "call_1",
                        "name": "deck_cards",
                        "arguments": (
                            '{"name": "Alela, Artful Provocateur", '
                            '"role": "Lifegain", "include_oracle": true}'
                        ),
                    },
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        yield {"type": "delta", "text": "MODEL SUMMARY"}
        yield {
            "type": "turn_end",
            "text": "MODEL SUMMARY",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "message": "List out my Lifegain and Ramp cards. Include oracle text.",
            "use_tools": True,
            "main_deck_only": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    answer = "".join(
        event.get("text", "") for event in events if event["type"] == "delta"
    )
    assert "Ramp (1 card):" in answer
    assert "Arcane Signet" in answer
    assert "Add one mana of any color" in answer
    assert "Lifegain (1 card):" in answer
    assert "Dismal Backwater" in answer
    assert "This land enters tapped" in answer
    assert "MODEL SUMMARY" not in answer
    assert calls == [True]


def test_followup_deck_filters_are_combined(monkeypatch, commanders):
    seen = []

    def fake_deck_cards(name, type_line="", role="", **kwargs):
        seen.append({"type_line": type_line, "role": role})
        return json.dumps({"deck": name, "count": 0, "cards": []})

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "type_line": {"type": "string"},
                    "role": {"type": "string"},
                },
            )
        },
    )
    state = {
        "allowed_rules": set(),
        "question": "How many of those are creatures?",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Alela, Artful Provocateur",
        "commander_decks": ["Alela, Artful Provocateur"],
        "follow_up": True,
        "previous_deck_filters": {"type_line": "Artifact"},
    }
    chat._execute_tool(
        "deck_cards",
        {"name": "Alela, Artful Provocateur", "type_line": "Creature"},
        state,
    )
    assert seen[-1]["type_line"] == "Artifact Creature"

    assert chat._previous_deck_filters(
        [
            {
                "role": "assistant",
                "tool_events": [
                    {
                        "tool": "deck_cards",
                        "arguments": {"type_line": "Artifact"},
                    }
                ],
            }
        ]
    ) == {"type_line": "Artifact"}


def test_recursion_question_uses_deck_evidence(client, chat_db, commanders, monkeypatch):
    _configure_studio(client)
    session = chat_store.create_session(
        "Recursion test", commander_name="Alela, Artful Provocateur"
    )
    cards = [
        {
            "name": "Auriok Salvagers",
            "type": "Creature",
            "manaValue": 2,
            "text": (
                "{1}{W}: Return target artifact card with mana value 1 or less "
                "from your graveyard to your hand."
            ),
        },
        {
            "name": "Dross Skullbomb",
            "type": "Artifact",
            "manaValue": 1,
            "text": (
                "{2}{B}, Sacrifice this artifact: Return target creature card "
                "from your graveyard to your hand."
            ),
        },
        {
            "name": "Trading Post",
            "type": "Artifact",
            "manaValue": 4,
            "text": (
                "{1}, {T}, Sacrifice a creature: Return target artifact card "
                "from your graveyard to your hand."
            ),
        },
    ]

    def fake_deck_cards(name, role="", **kwargs):
        assert role == "Recursion"
        return json.dumps({"deck": name, "count": len(cards), "cards": cards})

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "include_oracle": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
            )
        },
    )
    called = []

    def fake_turn(*args, **kwargs):
        called.append(True)
        yield {"type": "delta", "text": "MODEL ANSWER"}
        yield {
            "type": "turn_end",
            "text": "MODEL ANSWER",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={
            "session_id": session["id"],
            "message": (
                "How many cards in the deck will allow me to pull artifacts "
                "out of the graveyard?"
            ),
            "use_tools": True,
            "main_deck_only": True,
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 200
    events = _events(response)
    answer = "".join(
        event.get("text", "") for event in events if event["type"] == "delta"
    )
    assert "2 cards" in answer
    assert "Auriok Salvagers" in answer
    assert "Trading Post" in answer
    assert "Dross Skullbomb" not in answer
    assert "MODEL ANSWER" not in answer
    assert called == []
    detail = client.get(f"/api/chat/sessions/{session['id']}").get_json()
    assert "Auriok Salvagers" in detail["messages"][-1]["content"]


def test_main_deck_only_strips_sections(monkeypatch, commanders):
    def fake_deck_cards(name, **kwargs):
        return {
            "deck": name,
            "count": 99,
            "sections": {"Maybeboard": 32},
            "cards": [],
        }

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {"name": {"type": "string"}, "type_line": {"type": "string"}},
            )
        },
    )
    base_state = {
        "allowed_rules": set(),
        "question": "How many lands?",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
    }
    on = dict(base_state, main_deck_only=True, seen=set())
    off = dict(base_state, main_deck_only=False, seen=set())
    result_on = chat._execute_tool("deck_cards", {"name": "Cloud, Ex-Soldier"}, on)
    result_off = chat._execute_tool("deck_cards", {"name": "Cloud, Ex-Soldier"}, off)
    assert "sections" not in result_on
    assert result_off["sections"] == {"Maybeboard": 32}


def test_main_deck_only_strips_sections_from_json_string(monkeypatch, commanders):
    def fake_deck_cards(name, **kwargs):
        return json.dumps(
            {
                "deck": name,
                "count": 99,
                "sections": {"Maybeboard": 32},
                "cards": [],
            }
        )

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {"name": {"type": "string"}, "type_line": {"type": "string"}},
            )
        },
    )
    state = {
        "allowed_rules": set(),
        "question": "How many lands?",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
        "main_deck_only": True,
    }
    result = chat._execute_tool("deck_cards", {"name": "Cloud, Ex-Soldier"}, state)
    parsed = json.loads(result)
    assert "sections" not in parsed
    assert parsed["deck"] == "Cloud, Ex-Soldier"


def test_main_deck_only_strips_list_decks_sections(monkeypatch, commanders):
    def fake_list_decks(name=""):
        return [
            {
                "name": "Cloud, Ex-Soldier",
                "commander": "Cloud, Ex-SOLDIER",
                "card_count": 99,
                "sections": {"Maybeboard": 32},
            }
        ]

    _fake_registry(monkeypatch, {"list_decks": (fake_list_decks, {"name": {"type": "string"}})})
    state = {
        "allowed_rules": set(),
        "question": "What decks do I have?",
        "seen": set(),
        "tool_chars": 0,
        "main_deck_only": True,
    }
    result = chat._execute_tool("list_decks", {}, state)
    assert isinstance(result, list)
    assert result[0]["name"] == "Cloud, Ex-Soldier"
    assert "sections" not in result[0]

    state_off = dict(state, main_deck_only=False, seen=set())
    result_off = chat._execute_tool("list_decks", {}, state_off)
    assert result_off[0]["sections"] == {"Maybeboard": 32}


def test_main_deck_only_strips_review_deck_sections(monkeypatch, commanders):
    def fake_review_deck(name, **kwargs):
        return {
            "name": name,
            "audit": {
                "counts": {
                    "total": 100,
                    "main": 99,
                    "sections": {"Maybeboard": 32},
                }
            },
        }

    _fake_registry(
        monkeypatch,
        {"review_deck": (fake_review_deck, {"name": {"type": "string"}})},
    )
    state = {
        "allowed_rules": set(),
        "question": "Audit this deck",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
        "main_deck_only": True,
    }
    result = chat._execute_tool("review_deck", {"name": "Cloud, Ex-Soldier"}, state)
    assert "sections" not in result["audit"]["counts"]
    assert result["audit"]["counts"]["main"] == 99


def test_main_deck_only_strips_get_deck_counts(monkeypatch, commanders):
    def fake_get_deck(name, **kwargs):
        return (
            "Deck: Cloud, Ex-Soldier\n"
            "Counts: main=99, commander=1, Maybeboard=32, Sideboard=0\n"
            "Columns: qty|name|type|mv|ci|set\n"
            "1|Sol Ring|Artifact|1|-|LTC"
        )

    _fake_registry(
        monkeypatch,
        {"get_deck": (fake_get_deck, {"name": {"type": "string"}})},
    )
    state = {
        "allowed_rules": set(),
        "question": "Show the deck",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
        "main_deck_only": True,
    }
    result = chat._execute_tool("get_deck", {"name": "Cloud, Ex-Soldier"}, state)
    assert "Maybeboard" not in result
    assert "Sideboard" not in result
    assert "main=99" in result
    assert "commander=1" in result


def test_chat_stream_reports_upstream_error(client, monkeypatch):
    _configure_studio(client)
    _fake_registry(monkeypatch, {})

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        yield {"type": "error", "error": "Studio rejected the API key."}
        yield {
            "type": "turn_end",
            "text": "",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "error",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"messages": [{"role": "user", "content": "Hello"}]},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    error = next(event for event in events if event["type"] == "error")
    assert "rejected the API key" in error["error"]
    assert events[-1]["type"] == "done"


# --------------------------------------------------------------------------- #
# QA deep-dive regressions (C-1 through C-15)
# --------------------------------------------------------------------------- #


def test_trim_messages_keeps_newest_user_message():
    history = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"message {index} " + ("x" * 7000),
        }
        for index in range(5)
    ]
    history.append({"role": "user", "content": "NEWEST QUESTION"})

    trimmed = chat._trim_messages(history)

    assert trimmed[-1] == {"role": "user", "content": "NEWEST QUESTION"}
    assert len(trimmed) < len(history)


def test_chat_stream_trims_oldest_not_newest(client, monkeypatch):
    _configure_studio(client)
    _fake_registry(monkeypatch, {})
    seen = {}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        seen["messages"] = list(messages)
        yield {"type": "delta", "text": "ok"}
        yield {
            "type": "turn_end",
            "text": "ok",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    history = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"old {index} " + ("y" * 7000),
        }
        for index in range(5)
    ]
    history.append({"role": "user", "content": "NEWEST QUESTION"})
    response = client.post(
        "/api/chat/stream",
        json={"messages": history, "use_tools": False},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    assert response.status_code == 200
    assert events[-1]["type"] == "done"
    assert seen["messages"][-1]["content"] == "NEWEST QUESTION"
    assert all("old 0" not in item["content"] for item in seen["messages"])


@pytest.mark.parametrize(
    "path,method",
    [
        ("/api/chat/sessions", "post"),
        ("/api/chat/sessions/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "patch"),
        ("/api/chat/stream", "post"),
    ],
)
def test_non_object_json_bodies_return_400(client, chat_db, path, method):
    _configure_studio(client)
    response = getattr(client, method)(
        path,
        data='"not an object"',
        content_type="application/json",
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert response.status_code == 400
    assert "JSON body must be an object" in response.get_json()["error"]


def test_main_deck_only_forces_include_sections_false(monkeypatch, commanders):
    seen = []

    def fake_deck_cards(name, **kwargs):
        seen.append(("deck_cards", kwargs))
        return json.dumps({"deck": name, "count": 1, "cards": []})

    def fake_get_deck(name, **kwargs):
        seen.append(("get_deck", kwargs))
        return "Deck: x"

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "include_sections": {"type": "boolean"},
                },
            ),
            "get_deck": (
                fake_get_deck,
                {
                    "name": {"type": "string"},
                    "include_sections": {"type": "boolean"},
                },
            ),
        },
    )
    state = {
        "allowed_rules": set(),
        "question": "How many lands?",
        "seen": set(),
        "tool_chars": 0,
        "commander_name": "Cloud, Ex-Soldier",
        "commander_decks": ["Cloud, Ex-Soldier"],
        "main_deck_only": True,
    }
    chat._execute_tool(
        "deck_cards",
        {"name": "Cloud, Ex-Soldier", "include_sections": True},
        state,
    )
    chat._execute_tool(
        "get_deck",
        {"name": "Cloud, Ex-Soldier", "include_sections": True},
        dict(state, seen=set()),
    )
    assert seen[0][0] == "deck_cards"
    assert seen[0][1]["include_sections"] is False
    assert seen[1][1]["include_sections"] is False


def test_cards_from_sectioned_deck_payload_reads_main_board():
    payload = {
        "main": {"cards": [{"name": "Sol Ring"}]},
        "sections": {"Maybeboard": {"cards": [{"name": "Secret Card"}]}},
    }
    cards = chat._cards_from_result(payload)
    assert [card["name"] for card in cards] == ["Sol Ring"]


def test_recursion_shortcut_declines_to_claim_a_negative(monkeypatch, commanders):
    cards = [
        {
            "name": "Grafdigger's Cage",
            "text": "Creature cards in graveyards can't enter the battlefield.",
        }
    ]

    def fake_deck_cards(name, **kwargs):
        return json.dumps({"deck": name, "count": len(cards), "cards": cards})

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "include_oracle": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
            )
        },
    )
    state = {"main_deck_only": False}
    answer, _ = chat._recursion_answer("Cloud, Ex-Soldier", state)
    assert answer is None


def test_recursion_shortcut_matches_exchange_wording(monkeypatch, commanders):
    cards = [
        {
            "name": "Goblin Welder",
            "quantity": 2,
            "text": (
                "{T}: Exchange target artifact card in your graveyard with "
                "target artifact card you control."
            ),
        }
    ]

    def fake_deck_cards(name, **kwargs):
        return json.dumps({"deck": name, "count": 2, "cards": cards})

    _fake_registry(
        monkeypatch,
        {
            "deck_cards": (
                fake_deck_cards,
                {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "include_oracle": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
            )
        },
    )
    answer, _ = chat._recursion_answer("Cloud, Ex-Soldier", {"main_deck_only": False})
    assert "Goblin Welder" in answer
    assert "2 cards" in answer


def test_replace_messages_after_refuses_to_clobber_newer_messages(chat_db):
    session = chat_store.create_session("Retry safety")
    user = chat_store.append_message(session["id"], "user", "old question")
    old = chat_store.append_message(session["id"], "assistant", "old answer")
    newer = chat_store.append_message(session["id"], "user", "newer question")

    result = chat_store.replace_messages_after(
        session["id"], user["id"], "assistant", "retried answer", max_id=old["id"]
    )

    assert result is None
    detail = chat_store.get_session(session["id"])
    assert [item["id"] for item in detail["messages"]] == [
        user["id"],
        old["id"],
        newer["id"],
    ]


def test_replace_messages_after_deletes_and_appends_atomically(chat_db):
    session = chat_store.create_session("Retry replace")
    user = chat_store.append_message(session["id"], "user", "question")
    old = chat_store.append_message(session["id"], "assistant", "old answer")

    result = chat_store.replace_messages_after(
        session["id"], user["id"], "assistant", "new answer", max_id=old["id"]
    )

    assert result is not None
    detail = chat_store.get_session(session["id"])
    assert [item["role"] for item in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["content"] == "new answer"


def test_studio_turn_tolerates_mixed_tool_call_indices(monkeypatch):
    cfg = {"base_url": "http://studio.test:8888/v1", "api_key": "k", "model": "m"}

    class FakeResponse:
        status_code = 200

        def iter_lines(self):
            yield (
                'data: {"choices":[{"delta":{"tool_calls":[{"index":"0",'
                '"id":"call_x","function":{"name":"get_card",'
                '"arguments":"{\\"name\\": \\"Sol Ring\\"}"}}]}}]}'
            )
            yield (
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
                '"function":{"arguments":""}}]}}]}'
            )
            yield 'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}'
            yield "data: [DONE]"

        def read(self):
            return b""

    class FakeStream:
        def __enter__(self):
            return FakeResponse()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(chat.httpx, "stream", lambda *args, **kwargs: FakeStream())
    events = list(
        chat._studio_turn(cfg, [{"role": "user", "content": "x"}], [], 100, True)
    )
    turn = events[-1]
    assert turn["tool_calls"][0]["id"] == "call_x"
    assert turn["tool_calls"][0]["name"] == "get_card"


def test_persisted_answer_includes_streamed_commentary(
    client, chat_db, monkeypatch
):
    _configure_studio(client)

    def fake_get_card(name):
        return {"name": name, "type": "Artifact", "text": "{T}: Add {C}."}

    _fake_registry(
        monkeypatch,
        {"get_card": (fake_get_card, {"name": {"type": "string"}})},
    )
    turns = {"n": 0}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        turns["n"] += 1
        if turns["n"] == 1:
            yield {"type": "delta", "text": "Let me check."}
            yield {
                "type": "turn_end",
                "text": "Let me check.",
                "tool_calls": [
                    {"id": "call_0", "name": "get_card", "arguments": '{"name":"Sol Ring"}'}
                ],
                "usage": None,
                "finish_reason": "tool_calls",
            }
            return
        yield {"type": "delta", "text": "Final answer."}
        yield {
            "type": "turn_end",
            "text": "Final answer.",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"message": "What does Sol Ring do?", "use_tools": True},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    session_id = next(event for event in events if event["type"] == "session")["id"]
    detail = client.get(f"/api/chat/sessions/{session_id}").get_json()
    assistant = detail["messages"][-1]
    assert "Let me check." in assistant["content"]
    assert "Final answer." in assistant["content"]


def test_get_cards_name_cleaning_drops_non_strings(monkeypatch):
    _fake_registry(
        monkeypatch,
        {"get_cards": (lambda **kwargs: kwargs, {"names": {"type": "array"}})},
    )
    prepared = chat._prepare_arguments(
        "get_cards", {"names": [None, {"name": "Sol Ring"}, "  ", "Lightning Bolt"]}
    )
    assert prepared == {"names": ["Lightning Bolt"], "compact": True}


def test_bool_arg_handles_numeric_booleans():
    assert chat._bool_arg(1) is True
    assert chat._bool_arg(0) is False
    assert chat._bool_arg(1.0) is True
    assert chat._bool_arg("false") is False
    assert chat._bool_arg("on") is True
    assert chat._bool_arg(None, True) is True


def test_empty_max_tokens_uses_default(client, monkeypatch):
    _configure_studio(client)
    _fake_registry(monkeypatch, {})
    seen = {}

    def fake_turn(cfg, messages, tools, max_tokens, use_tools):
        seen["max_tokens"] = max_tokens
        yield {"type": "delta", "text": "ok"}
        yield {
            "type": "turn_end",
            "text": "ok",
            "tool_calls": [],
            "usage": None,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(chat, "_studio_turn", fake_turn)
    response = client.post(
        "/api/chat/stream",
        json={"messages": [{"role": "user", "content": "hi"}], "max_tokens": 0},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    events = _events(response)
    assert response.status_code == 200
    assert events[-1]["type"] == "done"
    assert seen["max_tokens"] == chat.DEFAULT_MAX_TOKENS


def test_session_list_supports_pagination(client, chat_db):
    for index in range(3):
        chat_store.create_session(f"Chat {index}")

    first = client.get(
        "/api/chat/sessions", query_string={"limit": 2, "offset": 0}
    ).get_json()
    second = client.get(
        "/api/chat/sessions", query_string={"limit": 2, "offset": 2}
    ).get_json()

    assert len(first["sessions"]) == 2
    assert first["has_more"] is True
    assert len(second["sessions"]) == 1
    assert second["has_more"] is False
    assert first["total"] == 3
    first_ids = {item["id"] for item in first["sessions"]}
    second_ids = {item["id"] for item in second["sessions"]}
    assert first_ids.isdisjoint(second_ids)


def test_patch_validates_all_fields_before_writing(client, chat_db, commanders):
    _configure_studio(client)
    session = chat_store.create_session("Original")

    rejected = client.patch(
        f"/api/chat/sessions/{session['id']}",
        json={"title": "Renamed", "commander_name": "No Such Commander"},
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert rejected.status_code == 400
    assert chat_store.get_session_meta(session["id"])["title"] == "Original"

    accepted = client.patch(
        f"/api/chat/sessions/{session['id']}",
        json={
            "title": "Renamed",
            "commander_name": "Cloud, Ex-Soldier",
        },
        headers={"X-CSRF-Token": "test-csrf"},
    )
    assert accepted.status_code == 200
    meta = chat_store.get_session_meta(session["id"])
    assert meta["title"] == "Renamed"
    assert meta["commander_name"] == "Cloud, Ex-Soldier"
