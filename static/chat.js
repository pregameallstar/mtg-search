/* MTG Chat — Studio-backed harness with persistent sessions. */
(function () {
    'use strict';

    var messagesEl = document.getElementById('chat-messages');
    var emptyEl = document.getElementById('chat-empty');
    var inputEl = document.getElementById('chat-input');
    var sendBtn = document.getElementById('chat-send');
    var stopBtn = document.getElementById('chat-stop');
    var mcpEl = document.getElementById('chat-mcp');
    var mainDeckEl = document.getElementById('chat-main-deck-only');
    var advancedToggle = document.getElementById('chat-advanced-toggle');
    var advancedEl = document.getElementById('chat-advanced');
    var maxTokensEl = document.getElementById('chat-max-tokens');
    var statusEl = document.getElementById('chat-status');
    var sessionListEl = document.getElementById('chat-session-list');
    var sessionTitleEl = document.getElementById('chat-session-title');
    var newBtn = document.getElementById('chat-new');
    var renameBtn = document.getElementById('chat-rename');
    var deleteBtn = document.getElementById('chat-delete');
    var retryBtn = document.getElementById('chat-retry');
    var mentionChipsEl = document.getElementById('chat-mention-chips');
    var mentionMenuEl = document.getElementById('chat-mention-menu');
    var commanderEl = document.getElementById('chat-commander');
    var commanderNameEl = document.getElementById('chat-commander-name');
    var commanderColorsEl = document.getElementById('chat-commander-colors');
    var commanderClearBtn = document.getElementById('chat-commander-clear');

    if (!messagesEl || !inputEl) return;

    var state = {
        controller: null,
        busy: false,
        assistant: null,
        text: '',
        tools: new Map(),
        toolSeq: 0,
        hadError: false,
        lastError: '',
        mentions: [],
        mentionResults: [],
        mentionActive: -1,
        mentionStart: -1,
        mentionTimer: null
    };
    var activeSessionId = null;
    var activeCommander = null;
    var sessions = [];
    var sessionsHasMore = false;
    var SESSION_PAGE_SIZE = 200;

    function api(path, options) {
        options = options || {};
        var headers = Object.assign({ 'Accept': 'application/json' }, options.headers || {});
        if (options.method && options.method !== 'GET') {
            headers['X-CSRF-Token'] = window._mtgCsrf || '';
            if (options.body) headers['Content-Type'] = 'application/json';
        }
        return fetch(path, Object.assign({}, options, { headers: headers })).then(async function (response) {
            var data = null;
            try {
                data = await response.json();
            } catch (err) {
                data = null;
            }
            if (!response.ok) {
                var detail = data && (data.error || data.detail)
                    ? (data.error || data.detail)
                    : ('HTTP ' + response.status);
                throw new Error(detail);
            }
            return data || {};
        });
    }

    function scrollToBottom() {
        messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    function hideEmpty() {
        if (emptyEl) emptyEl.hidden = true;
    }

    function showEmpty() {
        if (emptyEl) emptyEl.hidden = false;
    }

    function addBubble(role, text) {
        hideEmpty();
        var el = document.createElement('div');
        el.className = 'chat-msg ' + role;
        el.textContent = text || '';
        messagesEl.appendChild(el);
        scrollToBottom();
        return el;
    }

    function addError(text) {
        addBubble('error', text || 'Something went wrong.');
    }

    function createAssistantBubble() {
        hideEmpty();
        var el = document.createElement('div');
        el.className = 'chat-msg assistant';
        var tools = document.createElement('div');
        tools.className = 'chat-tools';
        tools.hidden = true;
        var content = document.createElement('div');
        content.className = 'chat-content';
        el.appendChild(tools);
        el.appendChild(content);
        messagesEl.appendChild(el);
        scrollToBottom();
        return { el: el, tools: tools, content: content };
    }

    function toolArguments(value) {
        if (value == null) return {};
        return value;
    }

    function colorLetters(colors) {
        var letters = String(colors || '')
            .toUpperCase()
            .replace(/[^WUBRG]/g, '')
            .split('')
            .filter(function (letter, index, list) { return list.indexOf(letter) === index; });
        // Normalize to WUBRG order regardless of the CSV/input order.
        return letters.sort(function (a, b) {
            return 'WUBRG'.indexOf(a) - 'WUBRG'.indexOf(b);
        }).join('');
    }

    function renderColorPips(container, colors) {
        if (!container) return;
        container.innerHTML = '';
        var letters = colorLetters(colors) || 'C';
        letters.split('').forEach(function (letter) {
            var pip = document.createElement('span');
            pip.className = 'chat-color color-' + letter.toLowerCase();
            pip.textContent = letter;
            container.appendChild(pip);
        });
    }

    function removeMention(name) {
        state.mentions = state.mentions.filter(function (item) {
            return item.name !== name;
        });
        var escaped = String(name || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        var token = new RegExp('@\\s*' + escaped, 'i');
        inputEl.value = inputEl.value.replace(token, '').replace(/\s{2,}/g, ' ');
        renderMentionChips();
        inputEl.focus();
    }

    function makeMentionChip(item, removable) {
        var chip = document.createElement('span');
        chip.className = 'chat-mention-chip';
        var colors = document.createElement('span');
        colors.className = 'chat-mention-colors';
        renderColorPips(colors, item.colors);
        chip.appendChild(colors);
        var name = document.createElement('span');
        name.className = 'chat-mention-name';
        name.textContent = item.name || '';
        chip.appendChild(name);
        if (removable) {
            var remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'chat-mention-remove';
            remove.title = 'Remove commander reference';
            remove.textContent = '×';
            remove.addEventListener('click', function (event) {
                event.preventDefault();
                event.stopPropagation();
                removeMention(item.name);
            });
            chip.appendChild(remove);
        }
        return chip;
    }

    function renderMentionChips() {
        if (!mentionChipsEl) return;
        mentionChipsEl.innerHTML = '';
        if (!state.mentions.length) {
            mentionChipsEl.hidden = true;
            return;
        }
        mentionChipsEl.hidden = false;
        state.mentions.forEach(function (item) {
            mentionChipsEl.appendChild(makeMentionChip(item, true));
        });
    }

    function renderCommanderChip(commander) {
        if (!commanderEl) return;
        if (!commander || !commander.name) {
            commanderEl.hidden = true;
            return;
        }
        commanderEl.hidden = false;
        if (commanderNameEl) commanderNameEl.textContent = commander.name;
        renderColorPips(commanderColorsEl, commander.colors);
    }

    function addUserMessage(text, mentions) {
        var bubble = addBubble('user', '');
        var list = Array.isArray(mentions) ? mentions : [];
        if (list.length) {
            var row = document.createElement('div');
            row.className = 'chat-msg-mentions';
            list.forEach(function (item) {
                row.appendChild(makeMentionChip(item, false));
            });
            bubble.appendChild(row);
            var cleaned = text || '';
            list.forEach(function (item) {
                cleaned = cleaned.replace('@' + item.name, '');
            });
            cleaned = cleaned
                .replace(/\s+([?.!,;:])/g, '$1')
                .replace(/\s{2,}/g, ' ')
                .trim();
            var content = document.createElement('div');
            content.className = 'chat-msg-content';
            content.textContent = cleaned;
            bubble.appendChild(content);
        } else {
            bubble.textContent = text || '';
        }
        return bubble;
    }

    function hideMentionMenu() {
        if (!mentionMenuEl) return;
        mentionMenuEl.hidden = true;
        state.mentionResults = [];
        state.mentionActive = -1;
    }

    function renderMentionMenu() {
        if (!mentionMenuEl) return;
        mentionMenuEl.innerHTML = '';
        if (!state.mentionResults.length) {
            hideMentionMenu();
            return;
        }
        mentionMenuEl.hidden = false;
        state.mentionResults.forEach(function (item, index) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'chat-mention-option' + (index === state.mentionActive ? ' active' : '');
            var colors = document.createElement('span');
            colors.className = 'chat-mention-colors';
            renderColorPips(colors, item.colors);
            button.appendChild(colors);

            var text = document.createElement('span');
            text.className = 'chat-mention-text';
            var name = document.createElement('span');
            name.className = 'chat-mention-name';
            name.textContent = item.name || '';
            text.appendChild(name);
            var meta = document.createElement('span');
            meta.className = 'chat-mention-meta';
            var decks = item.decks || [];
            meta.textContent = decks.length === 1
                ? decks[0]
                : (decks.length + ' saved decks');
            text.appendChild(meta);
            button.appendChild(text);

            button.addEventListener('mousedown', function (event) {
                event.preventDefault();
            });
            button.addEventListener('click', function (event) {
                event.preventDefault();
                selectMention(item);
            });
            mentionMenuEl.appendChild(button);
        });
    }

    function loadMentions(query) {
        api('/api/chat/mentions?q=' + encodeURIComponent(query))
            .then(function (data) {
                state.mentionResults = data.commanders || [];
                state.mentionActive = state.mentionResults.length ? 0 : -1;
                renderMentionMenu();
            })
            .catch(function () {
                hideMentionMenu();
            });
    }

    function scheduleMentions(query) {
        window.clearTimeout(state.mentionTimer);
        state.mentionTimer = window.setTimeout(function () {
            loadMentions(query);
        }, 120);
    }

    function detectMention() {
        var value = inputEl.value;
        var caret = inputEl.selectionStart;
        var before = value.slice(0, caret);
        var match = before.match(/(?:^|[\s])@([^@\n]*)$/);
        if (!match) {
            hideMentionMenu();
            return;
        }
        state.mentionStart = before.lastIndexOf('@');
        if (state.mentions.length) {
            var selected = state.mentions[0];
            var token = '@' + selected.name;
            var tokenIndex = before.lastIndexOf(token);
            if (tokenIndex >= 0 && tokenIndex === state.mentionStart) {
                hideMentionMenu();
                return;
            }
        }
        scheduleMentions(match[1].trim());
    }

    function selectMention(item) {
        state.mentions = [item];
        var start = state.mentionStart;
        if (start < 0) start = inputEl.value.lastIndexOf('@');
        if (start >= 0) {
            var before = inputEl.value.slice(0, start);
            var after = inputEl.value.slice(inputEl.selectionStart);
            var insert = '@' + item.name + ' ';
            inputEl.value = before + insert + after;
            var position = before.length + insert.length;
            inputEl.setSelectionRange(position, position);
        }
        renderMentionChips();
        hideMentionMenu();
        inputEl.focus();
    }

    function clearCommanderContext() {
        if (!activeSessionId) {
            activeCommander = null;
            renderCommanderChip(null);
            return;
        }
        api('/api/chat/sessions/' + activeSessionId, {
            method: 'PATCH',
            body: JSON.stringify({ commander_name: null })
        }).then(function (data) {
            var session = data.session || {};
            activeCommander = session.commander_name
                ? { name: session.commander_name, colors: session.commander_colors || '' }
                : null;
            renderCommanderChip(activeCommander);
            return refreshSessions();
        }).catch(function (err) {
            addError(err.message);
        });
    }

    function addToolRow(evt) {
        if (!state.assistant) return;
        var key = evt.id || ('tool-' + (++state.toolSeq));
        var row = document.createElement('div');
        row.className = 'chat-tool running';

        var head = document.createElement('div');
        var spinner = document.createElement('span');
        spinner.className = 'chat-spinner';
        head.appendChild(spinner);

        var name = document.createElement('span');
        name.className = 'chat-tool-name';
        name.textContent = evt.tool || 'tool';
        head.appendChild(name);

        var text = document.createElement('span');
        text.textContent = ' · running';
        head.appendChild(text);
        row.appendChild(head);

        var details = document.createElement('details');
        var summary = document.createElement('summary');
        summary.textContent = 'arguments';
        details.appendChild(summary);
        var pre = document.createElement('pre');
        pre.textContent = JSON.stringify(toolArguments(evt.arguments), null, 2);
        details.appendChild(pre);
        row.appendChild(details);

        var result = document.createElement('div');
        result.className = 'chat-tool-summary';
        row.appendChild(result);

        state.assistant.tools.hidden = false;
        state.assistant.tools.appendChild(row);
        state.tools.set(key, { row: row, spinner: spinner, text: text, result: result });
        scrollToBottom();
    }

    function finishToolRow(evt) {
        if (!state.assistant) return;
        var entry = evt.id ? state.tools.get(evt.id) : null;
        if (!entry) {
            var candidate = null;
            state.tools.forEach(function (value, key) {
                if (value.row.classList.contains('running')) {
                    if (!evt.tool || value.row.textContent.indexOf(evt.tool) !== -1) {
                        candidate = { key: key, value: value };
                    }
                }
            });
            if (candidate) entry = candidate.value;
        }
        if (!entry) return;
        entry.row.classList.remove('running');
        entry.row.classList.add('done');
        if (entry.spinner && entry.spinner.parentNode) {
            entry.spinner.parentNode.removeChild(entry.spinner);
        }
        entry.text.textContent = ' · done';
        if (evt.summary) {
            entry.result.textContent = evt.summary;
        }
        scrollToBottom();
    }

    function renderStoredTool(container, evt) {
        if (!container) return;
        var row = document.createElement('div');
        row.className = 'chat-tool done';

        var head = document.createElement('div');
        var name = document.createElement('span');
        name.className = 'chat-tool-name';
        name.textContent = evt.tool || 'tool';
        head.appendChild(name);
        var status = document.createElement('span');
        status.textContent = ' · done';
        head.appendChild(status);
        row.appendChild(head);

        var details = document.createElement('details');
        var summary = document.createElement('summary');
        summary.textContent = 'arguments';
        details.appendChild(summary);
        var pre = document.createElement('pre');
        pre.textContent = JSON.stringify(toolArguments(evt.arguments), null, 2);
        details.appendChild(pre);
        row.appendChild(details);

        var result = document.createElement('div');
        result.className = 'chat-tool-summary';
        result.textContent = evt.summary || '';
        row.appendChild(result);

        container.hidden = false;
        container.appendChild(row);
    }

    function appendText(text) {
        if (!state.assistant || !text) return;
        state.text += text;
        state.assistant.content.textContent = state.text;
        scrollToBottom();
    }

    function setBusy(busy) {
        state.busy = busy;
        sendBtn.disabled = busy;
        inputEl.disabled = busy;
        stopBtn.hidden = !busy;
        if (retryBtn) retryBtn.disabled = busy || !activeSessionId;
    }

    function resetMessagesOnly() {
        if (state.controller) state.controller.abort();
        state.assistant = null;
        state.text = '';
        state.tools.clear();
        state.hadError = false;
        state.mentions = [];
        renderMentionChips();
        hideMentionMenu();
        messagesEl.querySelectorAll('.chat-msg').forEach(function (el) { el.remove(); });
        setBusy(false);
        showEmpty();
    }

    function finalizeTurn() {
        if (state.assistant && !state.text.trim() && !state.hadError) {
            if (state.assistant.tools.hidden) {
                state.assistant.content.textContent = 'No answer text returned.';
            }
        }
        state.assistant = null;
        state.text = '';
        state.tools.clear();
    }

    async function readNdjson(response) {
        var reader = response.body.getReader();
        var decoder = new TextDecoder();
        var buffer = '';
        while (true) {
            var chunk = await reader.read();
            if (chunk.done) break;
            buffer += decoder.decode(chunk.value, { stream: true });
            var index;
            while ((index = buffer.indexOf('\n')) >= 0) {
                var line = buffer.slice(0, index).trim();
                buffer = buffer.slice(index + 1);
                if (!line) continue;
                var evt;
                try {
                    evt = JSON.parse(line);
                } catch (err) {
                    continue;
                }
                handleEvent(evt);
            }
        }
        var tail = buffer.trim();
        if (tail) {
            try {
                handleEvent(JSON.parse(tail));
            } catch (err) {
                // Ignore an incomplete final line.
            }
        }
    }

    function handleEvent(evt) {
        switch (evt.type) {
            case 'session':
                activeSessionId = evt.id || null;
                if (sessionTitleEl) sessionTitleEl.textContent = evt.title || 'New chat';
                activeCommander = evt.commander_name
                    ? { name: evt.commander_name, colors: evt.commander_colors || '' }
                    : null;
                renderCommanderChip(activeCommander);
                refreshSessions();
                break;
            case 'start':
                if (statusEl) {
                    statusEl.title = 'Model: ' + (evt.model || 'default');
                }
                break;
            case 'status':
                break;
            case 'tool_start':
                addToolRow(evt);
                break;
            case 'tool_end':
                finishToolRow(evt);
                break;
            case 'delta':
                appendText(evt.text);
                break;
            case 'thinking':
                break;
            case 'error':
                state.hadError = true;
                state.lastError = evt.error || 'Request failed.';
                addError(state.lastError);
                break;
            case 'done':
                finalizeTurn();
                refreshSessions();
                break;
            default:
                break;
        }
    }

    async function runStream(body, options) {
        options = options || {};
        state.assistant = createAssistantBubble();
        state.text = '';
        state.tools.clear();
        state.hadError = false;
        state.lastError = '';
        setBusy(true);

        var controller = new AbortController();
        state.controller = controller;
        try {
            var response = await fetch('/api/chat/stream', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRF-Token': window._mtgCsrf || ''
                },
                body: JSON.stringify(body),
                signal: controller.signal
            });
            if (!response.ok) {
                var detail = '';
                try {
                    var data = await response.json();
                    detail = data.error || JSON.stringify(data);
                } catch (err) {
                    detail = await response.text();
                }
                throw new Error(detail || ('HTTP ' + response.status));
            }
            await readNdjson(response);
            if (state.hadError) {
                if (options.onFailure) {
                    await options.onFailure(new Error(state.lastError || 'Request failed.'));
                }
                return;
            }
            if (options.onSuccess) options.onSuccess();
        } catch (err) {
            state.hadError = true;
            if (options.onFailure) {
                try {
                    await options.onFailure(err);
                } catch (inner) {
                    addError(inner && inner.message ? inner.message : String(inner));
                }
            } else {
                if (err && err.name === 'AbortError') {
                    if (!state.text) addError('Stopped.');
                } else {
                    addError(err && err.message ? err.message : String(err));
                }
                finalizeTurn();
            }
        } finally {
            state.controller = null;
            setBusy(false);
            inputEl.focus();
        }
    }

    function maxTokensValue() {
        if (!maxTokensEl) return null;
        var raw = String(maxTokensEl.value == null ? '' : maxTokensEl.value).trim();
        if (!raw) return null;
        var value = Number(raw);
        if (!isFinite(value) || value <= 0) return null;
        return value;
    }

    async function send() {
        if (state.busy) return;
        var text = inputEl.value.trim();
        if (!text) return;
        var mentions = state.mentions.slice();

        inputEl.value = '';
        addUserMessage(text, mentions);
        state.mentions = [];
        renderMentionChips();
        hideMentionMenu();
        var body = {
            message: text,
            use_tools: mcpEl ? mcpEl.checked : true,
            main_deck_only: mainDeckEl ? mainDeckEl.checked : true
        };
        var maxTokens = maxTokensValue();
        if (maxTokens !== null) body.max_tokens = maxTokens;
        if (activeSessionId) body.session_id = activeSessionId;
        if (mentions.length) {
            body.mentions = mentions.map(function (item) {
                return { type: 'commander', name: item.name };
            });
        }
        await runStream(body);
    }

    function lastAssistantBubble() {
        var nodes = messagesEl.querySelectorAll('.chat-msg.assistant');
        return nodes.length ? nodes[nodes.length - 1] : null;
    }

    async function retryLast() {
        if (!activeSessionId || state.busy) return;
        var oldAssistant = lastAssistantBubble();
        var errors = messagesEl.querySelectorAll('.chat-msg.error');
        var oldError = errors.length ? errors[errors.length - 1] : null;
        var body = {
            session_id: activeSessionId,
            retry: true,
            use_tools: mcpEl ? mcpEl.checked : true,
            main_deck_only: mainDeckEl ? mainDeckEl.checked : true
        };
        var maxTokens = maxTokensValue();
        if (maxTokens !== null) body.max_tokens = maxTokens;
        await runStream(body, {
            onSuccess: function () {
                if (oldAssistant && oldAssistant.parentNode) oldAssistant.remove();
                if (oldError && oldError.parentNode) oldError.remove();
            },
            onFailure: function (err) {
                var message = err && err.name === 'AbortError'
                    ? 'Stopped.'
                    : (err && err.message ? err.message : 'Retry failed.');
                return loadSession(activeSessionId).then(function () {
                    addError(message);
                });
            }
        });
    }

    function renderSessions() {
        if (!sessionListEl) return;
        sessionListEl.innerHTML = '';
        if (!sessions.length) {
            var empty = document.createElement('div');
            empty.className = 'chat-session-empty';
            empty.textContent = 'No saved chats yet.';
            sessionListEl.appendChild(empty);
        }
        sessions.forEach(function (session) {
            var button = document.createElement('button');
            button.type = 'button';
            button.className = 'chat-session-item' + (session.id === activeSessionId ? ' active' : '');
            button.dataset.id = session.id;

            var title = document.createElement('span');
            title.className = 'title';
            title.textContent = session.title || 'New chat';
            button.appendChild(title);

            var meta = document.createElement('span');
            meta.className = 'meta';
            var count = session.message_count || 0;
            var when = session.updated_at
                ? new Date(session.updated_at * 1000).toLocaleDateString()
                : '';
            meta.textContent = count + (count === 1 ? ' message' : ' messages') + (when ? ' · ' + when : '');
            button.appendChild(meta);

            button.addEventListener('click', function () {
                loadSession(session.id);
            });
            sessionListEl.appendChild(button);
        });
        if (sessionsHasMore) {
            var more = document.createElement('button');
            more.type = 'button';
            more.className = 'chat-session-item chat-session-more';
            more.textContent = 'Load more chats…';
            more.addEventListener('click', loadMoreSessions);
            sessionListEl.appendChild(more);
        }
        if (renameBtn) renameBtn.disabled = !activeSessionId;
        if (deleteBtn) deleteBtn.disabled = !activeSessionId;
        if (retryBtn) retryBtn.disabled = !activeSessionId || state.busy;
    }

    function fetchSessions(offset, append) {
        return api(
            '/api/chat/sessions?limit=' + SESSION_PAGE_SIZE + '&offset=' + offset
        ).then(function (data) {
            var page = data.sessions || [];
            sessions = append ? sessions.concat(page) : page;
            sessionsHasMore = Boolean(data.has_more);
            renderSessions();
        });
    }

    function refreshSessions() {
        return fetchSessions(0, false).catch(function (err) {
            addError(err.message);
        });
    }

    function loadMoreSessions() {
        return fetchSessions(sessions.length, true).catch(function (err) {
            addError(err.message);
        });
    }

    function renderMessages(messages) {
        resetMessagesOnly();
        if (!messages || !messages.length) {
            showEmpty();
            return;
        }
        hideEmpty();
        messages.forEach(function (message) {
            if (message.role === 'user') {
                addUserMessage(message.content, message.mentions || []);
                return;
            }
            if (message.role !== 'assistant') return;
            var assistant = createAssistantBubble();
            if (Array.isArray(message.tool_events) && message.tool_events.length) {
                message.tool_events.forEach(function (evt) {
                    renderStoredTool(assistant.tools, evt);
                });
            }
            assistant.content.textContent = message.content || '';
            if (!message.content && (!message.tool_events || !message.tool_events.length)) {
                assistant.content.textContent = 'No answer text returned.';
            }
        });
        scrollToBottom();
    }

    function loadSession(sessionId) {
        return api('/api/chat/sessions/' + sessionId)
            .then(function (data) {
                activeSessionId = data.id;
                if (sessionTitleEl) sessionTitleEl.textContent = data.title || 'New chat';
                activeCommander = data.commander_name
                    ? { name: data.commander_name, colors: data.commander_colors || '' }
                    : null;
                renderCommanderChip(activeCommander);
                renderMessages(data.messages || []);
                renderSessions();
            })
            .catch(function (err) {
                addError(err.message);
            });
    }

    function newChat() {
        resetMessagesOnly();
        activeSessionId = null;
        activeCommander = null;
        renderCommanderChip(null);
        state.mentions = [];
        renderMentionChips();
        hideMentionMenu();
        if (sessionTitleEl) sessionTitleEl.textContent = 'New chat';
        renderSessions();
        inputEl.focus();
    }

    function renameSession() {
        if (!activeSessionId) return;
        var current = 'New chat';
        for (var i = 0; i < sessions.length; i += 1) {
            if (sessions[i].id === activeSessionId) {
                current = sessions[i].title || current;
                break;
            }
        }
        var title = prompt('Rename session', current);
        if (title === null) return;
        title = title.trim();
        if (!title) return;
        api('/api/chat/sessions/' + activeSessionId, {
            method: 'PATCH',
            body: JSON.stringify({ title: title })
        }).then(function (data) {
            if (sessionTitleEl) {
                sessionTitleEl.textContent = (data.session && data.session.title) || title;
            }
            return refreshSessions();
        }).catch(function (err) {
            addError(err.message);
        });
    }

    function deleteSession() {
        if (!activeSessionId) return;
        if (!confirm('Delete this chat session?')) return;
        api('/api/chat/sessions/' + activeSessionId, { method: 'DELETE' })
            .then(function () {
                activeSessionId = null;
                activeCommander = null;
                renderCommanderChip(null);
                resetMessagesOnly();
                if (sessionTitleEl) sessionTitleEl.textContent = 'New chat';
                return refreshSessions();
            })
            .then(function () {
                if (sessions.length) return loadSession(sessions[0].id);
            })
            .catch(function (err) {
                addError(err.message);
            });
    }

    async function checkStatus() {
        if (!statusEl) return;
        statusEl.className = 'chat-status';
        statusEl.textContent = 'Checking Studio…';
        try {
            var response = await fetch('/api/chat/status', { headers: { 'Accept': 'application/json' } });
            var data = await response.json();
            if (!data.configured) {
                statusEl.className = 'chat-status err';
                statusEl.textContent = 'Studio not configured — open Configuration';
                statusEl.title = data.error || '';
                return;
            }
            if (data.error) {
                statusEl.className = 'chat-status err';
                statusEl.textContent = data.error;
                statusEl.title = data.error;
                return;
            }
            var loaded = (data.loaded || [])[0];
            if (!loaded) {
                statusEl.className = 'chat-status warn';
                statusEl.textContent = 'Studio reachable · no model loaded';
                statusEl.title = data.warning || '';
                return;
            }
            var ctx = loaded.context_length
                ? ' · ' + Math.round(loaded.context_length / 1024) + 'k ctx'
                : '';
            statusEl.className = data.warning ? 'chat-status warn' : 'chat-status ok';
            statusEl.textContent = 'Studio: ' + loaded.id + ctx + (data.warning ? ' · ⚠' : '');
            statusEl.title = data.warning || ('Base URL: ' + data.base_url);
        } catch (err) {
            statusEl.className = 'chat-status err';
            statusEl.textContent = 'Cannot reach the app chat endpoint';
            statusEl.title = String(err);
        }
    }

    sendBtn.addEventListener('click', send);
    stopBtn.addEventListener('click', function () {
        if (state.controller) state.controller.abort();
    });
    if (newBtn) newBtn.addEventListener('click', newChat);
    if (renameBtn) renameBtn.addEventListener('click', renameSession);
    if (deleteBtn) deleteBtn.addEventListener('click', deleteSession);
    if (retryBtn) retryBtn.addEventListener('click', retryLast);
    document.querySelectorAll('.chat-help').forEach(function (help) {
        help.addEventListener('click', function (event) {
            event.preventDefault();
            event.stopPropagation();
        });
    });
    if (commanderClearBtn) {
        commanderClearBtn.addEventListener('click', function (event) {
            event.preventDefault();
            clearCommanderContext();
        });
    }
    advancedToggle.addEventListener('change', function () {
        advancedEl.hidden = !advancedToggle.checked;
    });
    inputEl.addEventListener('input', detectMention);
    inputEl.addEventListener('blur', function () {
        window.setTimeout(hideMentionMenu, 120);
    });
    inputEl.addEventListener('keydown', function (event) {
        var menuOpen = mentionMenuEl && !mentionMenuEl.hidden && state.mentionResults.length;
        if (menuOpen) {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                var delta = event.key === 'ArrowDown' ? 1 : -1;
                var count = state.mentionResults.length;
                state.mentionActive = (state.mentionActive + delta + count) % count;
                renderMentionMenu();
                return;
            }
            if (event.key === 'Enter' || event.key === 'Tab') {
                if (state.mentionActive >= 0) {
                    event.preventDefault();
                    selectMention(state.mentionResults[state.mentionActive]);
                    return;
                }
            }
            if (event.key === 'Escape') {
                event.preventDefault();
                hideMentionMenu();
                return;
            }
        }
        if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault();
            send();
        }
    });

    checkStatus();
    refreshSessions().then(function () {
        if (sessions.length) {
            return loadSession(sessions[0].id);
        }
        showEmpty();
    });
})();
