/* MTG Search — Deck Builder
   ponytail: vanilla JS, no framework, no build step.
   Manages a Commander deck: commander slot, card sections by type,
   localStorage persistence, drag-and-drop from any card in the app. */

(function () {
    'use strict';

    /* ─── Constants ─── */
    var STORAGE_PREFIX = 'mtg-search-deck-';
    var MAX_CARDS = 100;
    var DEFAULT_OVERFLOW_SECTION = 'Maybeboard';
    var CARD_COLORS = 'WUBRG';
    // Utility glyphs that are not mana and should not get the cost pip style.
    var NON_MANA_SYMBOL_CLASSES = {
        tap: true, untap: true, e: true, pw: true,
        p: true, y: true, z: true, infinity: true
    };
    var TYPE_ORDER = [
        'Creature', 'Instant', 'Sorcery', 'Artifact',
        'Enchantment', 'Planeswalker', 'Battle', 'Land',
    ];

    // Standalone stylesheet for the presentation export (self-contained, no CDN).
    var PRESENTATION_CSS = [
        ':root{--bg:#0d1117;--bg-card:#161b22;--border:#30363d;--text:#c9d1d9;--text-dim:#8b949e;--accent:#58a6ff;}',
        '*{box-sizing:border-box;}',
        'body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;line-height:1.5;padding:2rem 1.25rem 4rem;}',
        'h1,h2,h3{margin:0 0 0.5rem;}',
        'h2{font-size:1.25rem;color:var(--text);border-bottom:1px solid var(--border);padding-bottom:0.35rem;margin-top:2rem;}',
        '.hero{display:flex;gap:1.5rem;align-items:flex-start;flex-wrap:wrap;background:var(--bg-card);border:1px solid var(--border);border-radius:12px;padding:1.5rem;margin-bottom:0.5rem;max-width:1000px;margin-left:auto;margin-right:auto;}',
        '.cmdr-img{width:244px;height:340px;object-fit:cover;border-radius:10px;flex-shrink:0;}',
        '.cmdr-ph{width:244px;height:340px;display:flex;align-items:center;justify-content:center;background:var(--bg-card);border:1px dashed var(--border);border-radius:10px;color:var(--text-dim);text-align:center;padding:1rem;flex-shrink:0;}',
        '.hero-body{flex:1;min-width:260px;}',
        '.hero-body h1{font-size:1.8rem;margin:0;}',
        '.cmdr-mana{display:flex;flex-wrap:wrap;gap:0.2rem;margin:0.4rem 0;}',
        '.cmdr-type{color:var(--text-dim);font-size:0.95rem;margin-bottom:0.25rem;}',
        '.cmdr-ci{color:var(--text-dim);font-size:0.85rem;}',
        '.oracle{font-size:0.9rem;color:var(--text);background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:0.75rem;margin:0.5rem 0 0;}',
        '.block{max-width:1000px;margin:0 auto;}',
        '.outline-text{color:var(--text);font-size:0.95rem;line-height:1.6;margin:0.25rem 0 0.5rem;}',
        '.expand-all{background:var(--bg-card);border:1px solid var(--border);color:var(--text-dim);border-radius:6px;padding:0.3rem 0.7rem;font-size:0.8rem;cursor:pointer;}',
        '.expand-all:hover{border-color:var(--accent);color:var(--text);}',
        '.card-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:0.75rem;margin-bottom:0.5rem;}',
        'button.card{display:flex;gap:0.6rem;align-items:center;padding:0.5rem;cursor:pointer;background:var(--bg-card);border:1px solid var(--border);border-radius:8px;color:var(--text);font:inherit;text-align:left;}',
        'button.card:hover{border-color:var(--accent);}',
        '.card-thumb{width:40px;height:56px;object-fit:cover;border-radius:4px;flex-shrink:0;background:var(--bg);}',
        '.card-name{font-weight:600;font-size:0.9rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
        '.modal{position:fixed;inset:0;background:rgba(0,0,0,0.8);display:none;align-items:center;justify-content:center;z-index:1000;padding:2rem;}',
        '.modal.open{display:flex;}',
        '.modal img{max-width:min(360px,90vw);max-height:90vh;border-radius:12px;box-shadow:0 8px 40px rgba(0,0,0,0.6);}',
        '.mc{display:inline-flex;align-items:center;justify-content:center;min-width:1.35rem;height:1.35rem;padding:0 0.25rem;border-radius:999px;font-size:0.72rem;font-weight:700;background:#2a2f38;color:#e6edf3;}',
        '.mc-w{background:#f8f6e3;color:#1a1a1a;}',
        '.mc-u{background:#4a90d9;color:#fff;}',
        '.mc-b{background:#2a2a2a;color:#e6e6e6;}',
        '.mc-r{background:#d94a4a;color:#fff;}',
        '.mc-g{background:#3f9d58;color:#fff;}',
        '.mc-c{background:#b0b8c0;color:#1a1a1a;}',
        '.mc-tap{background:#a0a0a0;color:#1a1a1a;}',
        '.mc-x,.mc-y,.mc-z{background:#5a6572;color:#fff;}'
    ].join('\n');

    // Standalone stylesheet for the removal / replacement report export.
    var REMOVAL_REPORT_CSS = [
        ':root{--bg:#0d1117;--bg-card:#161b22;--border:#30363d;--text:#c9d1d9;--text-dim:#8b949e;--accent:#58a6ff;--cut:#f85149;--add:#3fb950;}',
        '*{box-sizing:border-box;}',
        'body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;line-height:1.5;padding:2rem 1.25rem 4rem;}',
        '.report{max-width:1200px;margin:0 auto;}',
        '.report-header{background:var(--bg-card);border:1px solid var(--border);border-radius:12px;padding:1.25rem 1.5rem;margin-bottom:1rem;}',
        '.report-header h1{margin:0 0 0.35rem;font-size:1.7rem;}',
        '.report-summary{color:var(--text-dim);font-size:0.9rem;}',
        '.report-summary strong{color:var(--text);}',
        '.type-block{margin-top:1.5rem;}',
        '.type-title{display:flex;align-items:baseline;gap:0.75rem;border-bottom:1px solid var(--border);padding-bottom:0.4rem;margin:0 0 0.75rem;font-size:1.2rem;}',
        '.type-count{font-size:0.78rem;color:var(--text-dim);font-weight:400;}',
        '.report-columns{display:grid;grid-template-columns:1fr 1fr;gap:1rem;}',
        '.report-column{background:var(--bg-card);border:1px solid var(--border);border-radius:10px;padding:0.75rem;}',
        '.report-column h3{margin:0 0 0.65rem;font-size:0.78rem;text-transform:uppercase;letter-spacing:0.06em;}',
        '.report-column.cuts h3{color:var(--cut);}',
        '.report-column.replacements h3{color:var(--add);}',
        '.card-list{display:flex;flex-direction:column;gap:0.7rem;}',
        '.card-tile{display:flex;gap:0.75rem;background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:0.5rem;}',
        '.card-tile.cut{border-left:3px solid var(--cut);}',
        '.card-tile.replacement{border-left:3px solid var(--add);}',
        '.card-img{width:150px;height:208px;object-fit:cover;border-radius:6px;flex:0 0 auto;background:var(--bg-card);cursor:zoom-in;transition:filter 0.15s;}',
        '.card-img:hover{filter:brightness(1.08);}',
        '.card-img.placeholder{display:flex;align-items:center;justify-content:center;text-align:center;padding:0.5rem;color:var(--text-dim);font-size:0.78rem;border:1px dashed var(--border);cursor:default;}',
        '.card-image-preview{position:fixed;z-index:1000;top:50%;left:50%;transform:translate(-50%,-50%);display:none;pointer-events:none;}',
        '.card-image-preview.open{display:block;}',
        '.card-image-preview img{display:block;width:min(380px,80vw);max-height:88vh;object-fit:contain;border-radius:12px;border:2px solid var(--border);box-shadow:0 12px 48px rgba(0,0,0,0.75);}',
        '.card-body{min-width:0;}',
        '.card-body h4{margin:0;font-size:0.98rem;}',
        '.card-meta{color:var(--text-dim);font-size:0.78rem;margin:0.2rem 0;}',
        '.mana{display:flex;flex-wrap:wrap;gap:0.2rem;margin:0.35rem 0;}',
        '.badge{display:inline-block;font-size:0.62rem;font-weight:700;letter-spacing:0.05em;text-transform:uppercase;border-radius:999px;padding:0.08rem 0.42rem;margin-top:0.35rem;}',
        '.badge.cut{color:var(--cut);border:1px solid color-mix(in srgb,var(--cut) 55%,transparent);background:color-mix(in srgb,var(--cut) 12%,transparent);}',
        '.badge.replace{color:var(--add);border:1px solid color-mix(in srgb,var(--add) 55%,transparent);background:color-mix(in srgb,var(--add) 12%,transparent);}',
        '.note{margin-top:0.45rem;background:var(--bg-card);border:1px solid var(--border);border-radius:6px;padding:0.4rem 0.5rem;font-size:0.8rem;}',
        '.note-label{display:block;font-size:0.6rem;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:var(--text-dim);margin-bottom:0.15rem;}',
        '.empty{color:var(--text-dim);font-size:0.82rem;font-style:italic;padding:0.25rem 0;}',
        '.mc{display:inline-flex;align-items:center;justify-content:center;min-width:1.35rem;height:1.35rem;padding:0 0.25rem;border-radius:999px;font-size:0.72rem;font-weight:700;background:#2a2f38;color:#e6edf3;}',
        '.mc-w{background:#f8f6e3;color:#1a1a1a;}.mc-u{background:#4a90d9;color:#fff;}.mc-b{background:#2a2a2a;color:#e6e6e6;}',
        '.mc-r{background:#d94a4a;color:#fff;}.mc-g{background:#3f9d58;color:#fff;}.mc-c{background:#b0b8c0;color:#1a1a1a;}',
        '.mc-tap{background:#a0a0a0;color:#1a1a1a;}.mc-x,.mc-y,.mc-z{background:#5a6572;color:#fff;}',
        '@media(max-width:800px){.report-columns{grid-template-columns:1fr;}}',
        '@media(max-width:520px){.card-tile{flex-direction:column;}.card-img{width:100%;height:auto;max-height:340px;}}'
    ].join('\n');

    /* ─── Card Classification ─── */
    // ponytail: history buffer — flushed to server on add/remove events
    var historyBuffer = [];
    var historyWarningDays = 30;

    function recordHistoryEvent(action, cardData, sectionName) {
        if (!deck.name) return;
        var event = {
            timestamp: new Date().toISOString(),
            action: action,
            card: {
                name: cardData.name,
                uuid: cardData.uuid,
                setCode: cardData.setCode || '',
                number: cardData.number || '',
            },
            section: sectionName || 'main',
            quantity: cardData.quantity || 1,
        };
        historyBuffer.push(event);
    }

    function flushHistory(useBeacon) {
        if (!historyBuffer.length || !deck.name) return;
        var events = historyBuffer.splice(0);
        var payload = JSON.stringify({ name: deck.name, events: events });
        if (useBeacon && navigator.sendBeacon) {
            var queued = navigator.sendBeacon(
                '/api/deck/history/save',
                new Blob([payload], { type: 'application/json' })
            );
            if (!queued) {
                // Re-queue so the debounced save / next flush can retry.
                historyBuffer = events.concat(historyBuffer);
            }
            return;
        }
        fetch('/api/deck/history/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: payload,
            keepalive: true,
        }).catch(function () { /* silent — history is nice-to-have */ });
    }
    /* Split the comma-separated `types` field into trimmed, lowercase tokens.
       Shared by classifyCard() and getSectionKey() so both parse types identically. */
    function parseTypes(typesField) {
        return (typesField || '').split(',').map(function (t) { return t.trim().toLowerCase(); }).filter(Boolean);
    }

    function isSingletonExempt(card) {
        /* Commander allows one copy of a card, except basic lands and cards
           that explicitly permit any number (e.g. Hare Apparent). */
        if (!card) return false;
        if ((card.supertypes || '').indexOf('Basic') !== -1) return true;
        var basicNames = {
            'Plains': 1, 'Island': 1, 'Swamp': 1, 'Mountain': 1,
            'Forest': 1, 'Wastes': 1
        };
        if (basicNames[card.name] === 1) return true;
        return /a deck can have any number of cards named/i.test(card.text || '');
    }

    function classifyCard(card) {
        /* Classify a card into one of: Lands, Ramp, Removal, Draw, Core.
           Evaluated in priority order — first match wins.

           Tags override regex: if a card has a tag matching a category name
           (case-insensitive, any of: Lands, Ramp, Removal, Draw, Core),
           that tag's category wins the match, skipping regex classification. */
        var types = parseTypes(card.types);
        var text  = (card.text  || '').toLowerCase();
        var typeLine = (card.type || '').toLowerCase();
        var tags = (card.tags || []);

        // 0. Tag override — user-assigned tags take priority over regex
        var CAT_KEYS = ['Lands', 'Ramp', 'Removal', 'Draw', 'Core'];
        for (var ti = 0; ti < CAT_KEYS.length; ti++) {
            for (var tj = 0; tj < tags.length; tj++) {
                if (tags[tj].toLowerCase() === CAT_KEYS[ti].toLowerCase()) {
                    return CAT_KEYS[ti];
                }
            }
        }

        // 1. Lands — basic and non-basic lands
        if (types.indexOf('land') !== -1) return 'Lands';

        // 2. Ramp — mana acceleration
        if (/search.*library.*for.*land/.test(text)) return 'Ramp';
        if (types.indexOf('artifact') !== -1 && /add.*\{/.test(text)) return 'Ramp'; // mana rock
        if (types.indexOf('creature') !== -1 && /\{t\}.*add/.test(text)) return 'Ramp'; // mana dork
        if (/(instant|sorcery)/.test(typeLine) && /add.*\{/.test(text)) return 'Ramp'; // ritual
        if (/put.*land.*onto the battlefield/.test(text)) return 'Ramp';
        if (/create.*treasure/.test(text)) return 'Ramp'; // treasure generation

        // 3. Removal — targeted removal and board wipes
        if (/destroy target/.test(text)) return 'Removal';
        if (/exile target/.test(text)) return 'Removal';
        if (/deal.*damage to.*target/.test(text)) return 'Removal';
        if (/counter target spell/.test(text)) return 'Removal';
        if (/destroy all/.test(text)) return 'Removal';
        if (/exile all/.test(text)) return 'Removal'; // exile-based board wipes
        if (/target player sacrifices/.test(text)) return 'Removal'; // edict effects

        // 4. Draw — card advantage, exclude loot/rummage and draw-hate
        if (/draw/.test(text) && !/discard/.test(text)
            && !/can'?t draw|draw step|draw more than/.test(text)) return 'Draw';

        // 5. Core — everything else
        return 'Core';
    }

    /* ─── Hand Simulator ─── */
    // Monte Carlo opening-hand simulation. The simulator is pure (deck object +
    // options in, plain result object out) so it can be exercised by the
    // QuickJS test harness without a DOM.
    var HAND_SIM_DEFAULT_ROLES = [
        'Lands', 'Ramp', 'Card Draw', 'Card Selection', 'Targeted Removal',
        'Board Wipe', 'Counterspell', 'Tutor', 'Protection', 'Recursion',
        'Win Condition'
    ];
    var HAND_SIM_STORAGE_PREFIX = 'mtg-search-hand-sim:';
    var HAND_SIM_DEFAULT_KEEP = 5;

    function handSimDefaultRoles() {
        // The server injects the canonical DEFAULT_ROLE_TARGETS keys. The
        // fallback keeps the simulator usable if the config is missing.
        var configured = window._mtgConfig && window._mtgConfig.defaultRoles;
        if (Array.isArray(configured) && configured.length) return configured.slice();
        return HAND_SIM_DEFAULT_ROLES.slice();
    }

    function handSimRoleKey(role) {
        return String(role || '').trim().toLowerCase();
    }

    function handSimAddRole(list, role, seen) {
        var name = String(role || '').trim();
        var key = handSimRoleKey(name);
        if (!key || seen[key]) return;
        seen[key] = true;
        list.push(name);
    }

    function handSimLegacyRoles(card) {
        // Map the legacy single-bucket classifier to the default analysis roles.
        var legacy = classifyCard(card);
        if (legacy === 'Lands') return ['Lands'];
        if (legacy === 'Ramp') return ['Ramp'];
        if (legacy === 'Draw') return ['Card Draw'];
        if (legacy === 'Removal') return ['Targeted Removal'];
        return [];
    }

    function handSimCardRoles(card, tagLookup) {
        var roles = [];
        var seen = {};
        var enriched = card && (card.rolesVersion ||
            (Array.isArray(card.roles) && card.roles.length > 0));
        var base = enriched && Array.isArray(card.roles) ? card.roles : handSimLegacyRoles(card);
        base.forEach(function (role) { handSimAddRole(roles, role, seen); });

        var tags = card && Array.isArray(card.tags) ? card.tags : [];
        tags.forEach(function (tag) {
            var name = String(tag || '').trim();
            if (name && tagLookup[handSimRoleKey(name)]) {
                handSimAddRole(roles, name, seen);
            }
        });
        return roles;
    }

    function handSimRng(seed) {
        // Deterministic xorshift32. A seed makes a dataset reproducible.
        var state = (seed >>> 0) || 1;
        return function () {
            state ^= state << 13; state >>>= 0;
            state ^= state >>> 17;
            state ^= state << 5; state >>>= 0;
            return state / 4294967296;
        };
    }

    function buildHandSimPool(deck, options) {
        // Expand the main deck by quantity. The commander and custom sections
        // (Maybeboard, Sideboard, …) are not part of the library.
        options = options || {};
        var tagLookup = {};
        (options.tagRoles || []).forEach(function (tag) {
            var key = handSimRoleKey(tag);
            if (key) tagLookup[key] = true;
        });

        var pool = [];
        var cards = (deck && deck.cards) || [];
        var commanderColors = handSimDeckColors(deck);
        cards.forEach(function (card) {
            if (!card) return;
            var qty = Math.max(1, parseInt(card.quantity, 10) || 1);
            var roles = handSimCardRoles(card, tagLookup);
            var isLand = classifyCard(card) === 'Lands';
            var landColors = isLand ? handSimLandColors(card, commanderColors) : [];
            var key = card.uuid || card.name || ('card-' + pool.length);
            for (var i = 0; i < qty; i++) {
                pool.push({
                    key: key,
                    name: card.name || '',
                    roles: roles,
                    isLand: isLand,
                    landColors: landColors
                });
            }
        });
        return pool;
    }

    function handSimTake(pool, indices, start, count, rng) {
        // Partial Fisher-Yates from `start`. Positions before `start` are
        // already-drawn cards, so a first-turn draw cannot duplicate the hand.
        var n = indices.length;
        var take = Math.min(count, Math.max(0, n - start));
        var drawn = [];
        for (var i = 0; i < take; i++) {
            var pos = start + i;
            var j = pos + Math.floor(rng() * (n - pos));
            var tmp = indices[pos];
            indices[pos] = indices[j];
            indices[j] = tmp;
            drawn.push(pool[indices[pos]]);
        }
        return drawn;
    }

    function handSimLandCount(hand) {
        var count = 0;
        for (var i = 0; i < hand.length; i++) {
            if (hand[i].isLand) count++;
        }
        return count;
    }

    var HAND_SIM_COLORS = [
        { key: 'W', name: 'White' },
        { key: 'U', name: 'Blue' },
        { key: 'B', name: 'Black' },
        { key: 'R', name: 'Red' },
        { key: 'G', name: 'Green' },
        { key: 'C', name: 'Colorless' }
    ];

    function handSimColorList(value) {
        var out = [];
        var seen = {};
        String(value || '').toUpperCase().replace(/[WUBRG]/g, function (color) {
            if (!seen[color]) {
                seen[color] = true;
                out.push(color);
            }
            return color;
        });
        return out;
    }

    function handSimDeckColors(deck) {
        var colors = [];
        var seen = {};
        function add(color) {
            if (!seen[color]) {
                seen[color] = true;
                colors.push(color);
            }
        }
        function collect(card) {
            if (!card) return;
            handSimColorList(card.colorIdentity || card.colors).forEach(add);
        }
        if (deck && deck.commander) collect(deck.commander);
        if (!colors.length) {
            (deck && deck.cards || []).forEach(collect);
        }
        return colors;
    }

    function handSimLandColors(card, commanderColors) {
        var colors = [];
        var seen = {};
        function add(color) {
            if (!seen[color]) {
                seen[color] = true;
                colors.push(color);
            }
        }

        handSimColorList(card.colorIdentity || card.colors).forEach(add);
        var text = String(card.text || '');
        var addClauses = text.match(/\badd[^.\n]*/gi) || [];
        addClauses.forEach(function (clause) {
            var symbols = clause.match(/\{[WUBRGC]\}/gi) || [];
            symbols.forEach(function (symbol) {
                add(symbol.charAt(1).toUpperCase());
            });
            if (/any color/i.test(clause)) {
                var anyColors = commanderColors && commanderColors.length
                    ? commanderColors : ['W', 'U', 'B', 'R', 'G'];
                anyColors.forEach(add);
            }
        });
        if (!colors.length) colors.push('C');
        return colors;
    }

    function handSimLandColorCounts(hand) {
        var counts = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
        for (var i = 0; i < hand.length; i++) {
            var colors = hand[i].landColors || [];
            for (var j = 0; j < colors.length; j++) {
                if (counts[colors[j]] === undefined) counts[colors[j]] = 0;
                counts[colors[j]]++;
            }
        }
        return counts;
    }

    function handSimColorMinimums(options) {
        var raw = (options && options.colorMinimums) || {};
        var mins = {};
        HAND_SIM_COLORS.forEach(function (color) {
            mins[color.key] = Math.max(0, Math.min(7, parseInt(raw[color.key], 10) || 0));
        });
        return mins;
    }

    function handSimHasColorMinimums(mins) {
        for (var i = 0; i < HAND_SIM_COLORS.length; i++) {
            if (mins[HAND_SIM_COLORS[i].key] > 0) return true;
        }
        return false;
    }

    function handSimMeetsMulligan(hand, minLands, colorMins, hasColorMins) {
        if (minLands > 0 && handSimLandCount(hand) < minLands) return false;
        if (!hasColorMins) return true;
        var counts = handSimLandColorCounts(hand);
        for (var i = 0; i < HAND_SIM_COLORS.length; i++) {
            var key = HAND_SIM_COLORS[i].key;
            if (colorMins[key] > 0 && counts[key] < colorMins[key]) return false;
        }
        return true;
    }

    function applyHandSimAdjustments(deck, adjustments) {
        // Work on a copy so the real deck is never mutated. Supports both the
        // current { added, removed } shape and the legacy delta-array shape.
        var added = [];
        var removed = [];
        if (Array.isArray(adjustments)) {
            adjustments.forEach(function (adj) {
                if (!adj) return;
                var delta = parseInt(adj.delta, 10) || 0;
                if (delta > 0) {
                    added.push({ name: adj.name, quantity: delta, card: adj.card });
                } else if (delta < 0) {
                    removed.push({ name: adj.name, quantity: -delta, card: adj.card });
                }
            });
        } else if (adjustments) {
            added = adjustments.added || [];
            removed = adjustments.removed || [];
        }

        var cards = ((deck && deck.cards) || []).map(function (card) {
            return Object.assign({}, card, {
                tags: Array.isArray(card.tags) ? card.tags.slice() : []
            });
        });
        var byName = {};
        cards.forEach(function (card) {
            byName[String(card.name || '').toLowerCase()] = card;
        });

        removed.forEach(function (adj) {
            if (!adj) return;
            var key = String(adj.name || '').toLowerCase();
            var existing = byName[key];
            if (!existing) return;
            var qty = parseInt(adj.quantity, 10) || 0;
            existing.quantity = Math.max(0,
                (parseInt(existing.quantity, 10) || 1) - qty);
        });

        added.forEach(function (adj) {
            if (!adj) return;
            var key = String(adj.name || '').toLowerCase();
            if (!key) return;
            var qty = parseInt(adj.quantity, 10) || 0;
            if (qty <= 0) return;
            var existing = byName[key];
            if (existing) {
                existing.quantity = (parseInt(existing.quantity, 10) || 1) + qty;
            } else if (adj.card) {
                var card = Object.assign({}, adj.card, {
                    quantity: qty,
                    tags: Array.isArray(adj.card.tags) ? adj.card.tags.slice() : []
                });
                cards.push(card);
                byName[key] = card;
            }
        });

        return {
            name: deck && deck.name ? deck.name : '',
            commander: deck ? deck.commander : null,
            cards: cards.filter(function (card) {
                var qty = parseInt(card.quantity, 10);
                if (isNaN(qty)) qty = 1;
                return qty > 0;
            })
        };
    }

    function handSimDistribution(counts, simulations, maxValue) {
        var out = [];
        for (var i = 0; i <= maxValue; i++) {
            var n = counts[i] || 0;
            out.push({
                value: i,
                count: n,
                rate: simulations ? n / simulations : 0
            });
        }
        return out;
    }

    function handSimSignature(deck) {
        // Cheap fingerprint used only to flag stale UI results after edits.
        var parts = [];
        var cards = (deck && deck.cards) || [];
        cards.forEach(function (card) {
            if (!card) return;
            var tags = Array.isArray(card.tags) ? card.tags.join('|') : String(card.tags || '');
            var roles = Array.isArray(card.roles) ? card.roles.join('|') : String(card.roles || '');
            parts.push([
                card.uuid || card.name || '',
                parseInt(card.quantity, 10) || 1,
                tags,
                card.rolePrimary || '',
                roles
            ].join(':'));
        });
        parts.sort();
        return parts.join(';');
    }

    function powerSimSignature(deck, brief) {
        // The goldfish depends on the decklist and the declared plan cards.
        // Include mana/color data because the hand-sim signature does not.
        var parts = [];
        (deck && deck.cards || []).forEach(function (card) {
            if (!card) return;
            parts.push([
                card.uuid || card.name || '',
                parseInt(card.quantity, 10) || 1,
                card.manaCost || '',
                parseInt(card.manaValue, 10) || 0,
                card.colorIdentity || card.colors || '',
                String(card.types || card.type || '').toLowerCase()
            ].join(':'));
        });
        parts.sort();
        var commander = deck && deck.commander;
        var commanderPart = commander ? [
            'cmdr',
            commander.uuid || commander.name || '',
            commander.manaCost || '',
            parseInt(commander.manaValue, 10) || 0,
            commander.colorIdentity || commander.colors || ''
        ].join(':') : '';
        var planCards = ((brief && brief.plan_cards) || []).map(function (name) {
            return String(name || '').trim().toLowerCase();
        }).filter(Boolean).sort().join('|');
        return parts.join(';') + '|' + commanderPart + '|' + planCards;
    }

    function simulateHands(deck, options) {
        options = options || {};
        var pool = buildHandSimPool(deck, options);
        if (!pool.length) return { error: 'Add cards to the main deck first.' };

        var simulations = parseInt(options.simulations, 10);
        if (!(simulations > 0)) simulations = 10000;
        simulations = Math.min(200000, Math.max(1, simulations));

        var handSize = 7;
        var minLands = parseInt(options.minLands, 10);
        if (isNaN(minLands)) minLands = 0;
        minLands = Math.max(0, Math.min(handSize, minLands));
        var maxMulligans = parseInt(options.maxMulligans, 10);
        if (isNaN(maxMulligans)) maxMulligans = 0;
        maxMulligans = Math.max(0, Math.min(handSize, maxMulligans));

        var freeMulligan = !!options.freeMulligan;
        var drawFirstTurn = !!options.drawFirstTurn;
        var colorMinimums = handSimColorMinimums(options);
        var hasColorMinimums = handSimHasColorMinimums(colorMinimums);
        if (minLands === 0 && !hasColorMinimums) maxMulligans = 0;

        var seed = options.seed;
        if (typeof seed === 'string' && seed.trim() !== '') {
            seed = parseInt(seed, 10);
        }
        if (typeof seed !== 'number' || !isFinite(seed)) {
            seed = Math.floor(Math.random() * 4294967296);
        }
        seed = seed >>> 0;

        var rng = handSimRng(seed);
        var indices = [];
        for (var i = 0; i < pool.length; i++) indices.push(i);

        var maxHand = handSize + (drawFirstTurn ? 1 : 0);
        var categoryNames = [];
        var initialSeen = {};
        var configuredRoles = Array.isArray(options.defaultRoles) && options.defaultRoles.length
            ? options.defaultRoles : handSimDefaultRoles();
        configuredRoles.forEach(function (name) { handSimAddRole(categoryNames, name, initialSeen); });
        (options.tagRoles || []).forEach(function (name) {
            handSimAddRole(categoryNames, name, initialSeen);
        });

        var categories = {};
        categoryNames.forEach(function (name) {
            categories[name] = {
                name: name,
                deckCount: 0,
                openingCopies: 0,
                openingHands: 0,
                turnCopies: 0,
                turnHands: 0
            };
        });

        var landColorStats = {};
        HAND_SIM_COLORS.forEach(function (color) {
            landColorStats[color.key] = {
                key: color.key,
                name: color.name,
                deckCount: 0,
                openingCopies: 0,
                openingHands: 0,
                turnCopies: 0,
                turnHands: 0
            };
        });

        var cardsByKey = {};
        pool.forEach(function (entry) {
            entry.roles.forEach(function (role) {
                if (categories[role]) categories[role].deckCount++;
            });
            if (entry.isLand) {
                entry.landColors.forEach(function (color) {
                    if (landColorStats[color]) landColorStats[color].deckCount++;
                });
            }
            if (!cardsByKey[entry.key]) {
                var visibleRoles = entry.roles.filter(function (role) {
                    return !!categories[role];
                });
                cardsByKey[entry.key] = {
                    key: entry.key,
                    name: entry.name,
                    roles: visibleRoles,
                    category: visibleRoles.length ? visibleRoles[0] : 'Core',
                    isLand: entry.isLand,
                    landColors: entry.landColors.slice(),
                    quantity: 0,
                    openingHands: 0,
                    openingCopies: 0,
                    turnHands: 0,
                    turnCopies: 0
                };
            }
            cardsByKey[entry.key].quantity++;
        });

        var openingLandCounts = [];
        var turnLandCounts = [];
        var openingHandSizes = [];
        var mulliganCounts = [];
        var b;
        for (b = 0; b <= maxHand; b++) {
            openingLandCounts.push(0);
            turnLandCounts.push(0);
        }
        for (b = 0; b <= handSize; b++) {
            openingHandSizes.push(0);
            mulliganCounts.push(0);
        }

        var totalMulligans = 0;
        var mulliganGames = 0;
        var drawnCount = Math.min(handSize, pool.length);

        for (var sim = 0; sim < simulations; sim++) {
            // London mulligan: draw a fresh 7, then bottom one card per
            // mulligan taken. The keep decision is made on the full 7.
            var hand = handSimTake(pool, indices, 0, handSize, rng);
            var mulligans = 0;
            while (mulligans < maxMulligans &&
                   (minLands > 0 || hasColorMinimums) &&
                   !handSimMeetsMulligan(hand, minLands, colorMinimums, hasColorMinimums)) {
                mulligans++;
                hand = handSimTake(pool, indices, 0, handSize, rng);
            }

            var bottom = freeMulligan ? Math.max(0, mulligans - 1) : mulligans;
            if (bottom > 0) {
                hand = hand.slice(0, Math.max(0, hand.length - bottom));
            }

            mulliganCounts[mulligans] = (mulliganCounts[mulligans] || 0) + 1;
            totalMulligans += mulligans;
            if (mulligans > 0) mulliganGames++;

            var openingLands = handSimLandCount(hand);
            openingHandSizes[hand.length] = (openingHandSizes[hand.length] || 0) + 1;
            openingLandCounts[openingLands]++;
            var openingColorCounts = handSimLandColorCounts(hand);
            HAND_SIM_COLORS.forEach(function (color) {
                var count = openingColorCounts[color.key] || 0;
                landColorStats[color.key].openingCopies += count;
                if (count > 0) landColorStats[color.key].openingHands++;
            });

            var catSeen = {};
            var cardSeen = {};
            for (var h = 0; h < hand.length; h++) {
                var entry = hand[h];
                entry.roles.forEach(function (role) {
                    var cat = categories[role];
                    if (!cat) return;
                    cat.openingCopies++;
                    if (!catSeen[role]) {
                        catSeen[role] = true;
                        cat.openingHands++;
                    }
                });
                cardsByKey[entry.key].openingCopies++;
                if (!cardSeen[entry.key]) {
                    cardSeen[entry.key] = true;
                    cardsByKey[entry.key].openingHands++;
                }
            }

            if (drawFirstTurn) {
                // Draw the top card after mulligans. `drawnCount` skips the
                // seven cards already seen, so the turn draw cannot duplicate.
                var turnHand = hand.concat(handSimTake(pool, indices, drawnCount, 1, rng));
                turnLandCounts[handSimLandCount(turnHand)]++;
                var turnColorCounts = handSimLandColorCounts(turnHand);
                HAND_SIM_COLORS.forEach(function (color) {
                    var count = turnColorCounts[color.key] || 0;
                    landColorStats[color.key].turnCopies += count;
                    if (count > 0) landColorStats[color.key].turnHands++;
                });

                var turnCatSeen = {};
                var turnCardSeen = {};
                for (var t = 0; t < turnHand.length; t++) {
                    var turnEntry = turnHand[t];
                    turnEntry.roles.forEach(function (role) {
                        var turnCat = categories[role];
                        if (!turnCat) return;
                        turnCat.turnCopies++;
                        if (!turnCatSeen[role]) {
                            turnCatSeen[role] = true;
                            turnCat.turnHands++;
                        }
                    });
                    cardsByKey[turnEntry.key].turnCopies++;
                    if (!turnCardSeen[turnEntry.key]) {
                        turnCardSeen[turnEntry.key] = true;
                        cardsByKey[turnEntry.key].turnHands++;
                    }
                }
            }
        }

        var openingHandTotal = 0;
        var openingLandTotal = 0;
        var turnLandTotal = 0;
        for (b = 0; b <= handSize; b++) {
            openingHandTotal += b * (openingHandSizes[b] || 0);
        }
        for (b = 0; b <= maxHand; b++) {
            openingLandTotal += b * (openingLandCounts[b] || 0);
            turnLandTotal += b * (turnLandCounts[b] || 0);
        }

        function summarizeCategory(cat) {
            return {
                name: cat.name,
                deckCount: cat.deckCount,
                deckRate: pool.length ? cat.deckCount / pool.length : 0,
                opening: {
                    average: simulations ? cat.openingCopies / simulations : 0,
                    atLeastOneRate: simulations ? cat.openingHands / simulations : 0
                },
                turn: drawFirstTurn ? {
                    average: simulations ? cat.turnCopies / simulations : 0,
                    atLeastOneRate: simulations ? cat.turnHands / simulations : 0
                } : null
            };
        }

        function summarizeColor(stat) {
            return {
                key: stat.key,
                name: stat.name,
                deckCount: stat.deckCount,
                opening: {
                    average: simulations ? stat.openingCopies / simulations : 0,
                    atLeastOneRate: simulations ? stat.openingHands / simulations : 0
                },
                turn: drawFirstTurn ? {
                    average: simulations ? stat.turnCopies / simulations : 0,
                    atLeastOneRate: simulations ? stat.turnHands / simulations : 0
                } : null
            };
        }

        var cardList = Object.keys(cardsByKey).map(function (key) {
            var c = cardsByKey[key];
            return {
                key: c.key,
                name: c.name,
                roles: c.roles.slice(),
                category: c.category,
                isLand: c.isLand,
                landColors: c.landColors.slice(),
                quantity: c.quantity,
                opening: {
                    inclusionRate: simulations ? c.openingHands / simulations : 0,
                    averageCopies: simulations ? c.openingCopies / simulations : 0
                },
                turn: drawFirstTurn ? {
                    inclusionRate: simulations ? c.turnHands / simulations : 0,
                    averageCopies: simulations ? c.turnCopies / simulations : 0
                } : null
            };
        }).filter(function (card) {
            // Singleton non-land cards all share essentially the same opening
            // odds, so the frequency table is limited to lands.
            return card.isLand;
        });
        cardList.sort(function (a, c) {
            var ar = drawFirstTurn ? a.turn.inclusionRate : a.opening.inclusionRate;
            var cr = drawFirstTurn ? c.turn.inclusionRate : c.opening.inclusionRate;
            if (cr !== ar) return cr - ar;
            return String(a.name).localeCompare(String(c.name));
        });

        return {
            simulations: simulations,
            seed: seed,
            poolSize: pool.length,
            handSize: handSize,
            drawFirstTurn: drawFirstTurn,
            mulligan: {
                minLands: minLands,
                maxMulligans: maxMulligans,
                freeMulligan: freeMulligan,
                rate: simulations ? mulliganGames / simulations : 0,
                average: simulations ? totalMulligans / simulations : 0,
                distribution: handSimDistribution(mulliganCounts, simulations, handSize)
            },
            opening: {
                averageHandSize: simulations ? openingHandTotal / simulations : 0,
                handSizes: handSimDistribution(openingHandSizes, simulations, handSize),
                averageLands: simulations ? openingLandTotal / simulations : 0,
                lands: handSimDistribution(openingLandCounts, simulations, maxHand),
                categories: categoryNames.map(function (name) {
                    return summarizeCategory(categories[name]);
                })
            },
            turn: drawFirstTurn ? {
                averageLands: simulations ? turnLandTotal / simulations : 0,
                lands: handSimDistribution(turnLandCounts, simulations, maxHand),
                categories: categoryNames.map(function (name) {
                    return summarizeCategory(categories[name]);
                })
            } : null,
            landColors: {
                minimums: colorMinimums,
                colors: HAND_SIM_COLORS.map(function (color) {
                    return summarizeColor(landColorStats[color.key]);
                })
            },
            cards: cardList
        };
    }

    /* ─── Turn Goldfish ─── */
    // The opening-hand simulator answers "what am I likely to draw?". This
    // answers "when does the mana work?" It is deliberately a *mana* model:
    // it plays lands, tracks colors and tapped lands, and asks whether the
    // commander or a declared plan card could be cast. It does not model
    // opponents, interaction, or the value of the spells, so every result is
    // an optimistic bound, not a prediction.

    function turnSimParseCost(manaCost) {
        var pips = { W: 0, U: 0, B: 0, R: 0, G: 0 };
        var hybrid = [];
        var generic = 0;
        var symbols = String(manaCost || '').match(/\{[^}]+\}/g) || [];
        symbols.forEach(function (raw) {
            var symbol = raw.slice(1, -1).toUpperCase();
            if (/^\d+$/.test(symbol)) {
                generic += parseInt(symbol, 10) || 0;
                return;
            }
            if (symbol === 'X' || symbol === 'Y' || symbol === 'Z') return;
            if (symbol.indexOf('/') !== -1) {
                var parts = symbol.split('/');
                var colors = parts.filter(function (part) {
                    return 'WUBRG'.indexOf(part) !== -1;
                });
                if (colors.length === 2) {
                    hybrid.push([colors[0], colors[1]]);
                } else if (colors.length === 1) {
                    pips[colors[0]]++;
                } else {
                    generic += 1;
                }
                return;
            }
            if ('WUBRG'.indexOf(symbol) !== -1) {
                pips[symbol]++;
                return;
            }
            generic += 1;
        });
        return { pips: pips, hybrid: hybrid, generic: generic };
    }

    function turnSimEntersTapped(card) {
        var text = String((card && card.text) || '');
        return /enters (?:the battlefield )?tapped/i.test(text);
    }

    function turnSimBuildPool(deck, options) {
        options = options || {};
        var commanderColors = handSimDeckColors(deck);
        var pool = [];
        function entryFor(card, isCommander) {
            var isLand = classifyCard(card) === 'Lands';
            var parsed = turnSimParseCost(card.manaCost || '');
            var mv = parseInt(card.manaValue, 10);
            if (isNaN(mv)) {
                mv = parsed.generic;
                Object.keys(parsed.pips).forEach(function (color) {
                    mv += parsed.pips[color];
                });
                mv += parsed.hybrid.length;
            }
            return {
                key: card.uuid || card.name || ('card-' + pool.length),
                name: card.name || '',
                roles: handSimCardRoles(card, {}),
                isLand: isLand,
                colors: isLand ? handSimLandColors(card, commanderColors) : [],
                entersTapped: isLand ? turnSimEntersTapped(card) : false,
                pips: parsed.pips,
                hybrid: parsed.hybrid,
                generic: parsed.generic,
                mv: mv,
                isCommander: !!isCommander
            };
        }
        (deck.cards || []).forEach(function (card) {
            if (!card) return;
            var qty = Math.max(1, parseInt(card.quantity, 10) || 1);
            var entry = entryFor(card, false);
            for (var i = 0; i < qty; i++) pool.push(entry);
        });
        var commander = null;
        if (options.includeCommander !== false && deck.commander) {
            commander = entryFor(deck.commander, true);
        }
        return { pool: pool, commander: commander };
    }

    function turnSimCanPay(entry, usableLands) {
        if (!entry) return false;
        if (usableLands.length < entry.mv) return false;
        var sources = { W: 0, U: 0, B: 0, R: 0, G: 0, any: 0 };
        usableLands.forEach(function (land) {
            var colors = land.colors || [];
            if (colors.length >= 5) {
                sources.any++;
                return;
            }
            colors.forEach(function (color) {
                if (sources[color] !== undefined) sources[color]++;
            });
        });
        var ok = true;
        Object.keys(entry.pips).forEach(function (color) {
            if (entry.pips[color] > 0 && sources[color] + sources.any < entry.pips[color]) {
                ok = false;
            }
        });
        (entry.hybrid || []).forEach(function (pair) {
            if (sources[pair[0]] + sources[pair[1]] + sources.any < 1) {
                ok = false;
            }
        });
        return ok;
    }

    function turnSimChooseLand(hand, lands) {
        var existing = {};
        lands.forEach(function (land) {
            (land.colors || []).forEach(function (color) { existing[color] = true; });
        });
        var best = -1;
        var bestScore = -1;
        for (var i = 0; i < hand.length; i++) {
            var land = hand[i];
            if (!land.isLand) continue;
            var score = land.entersTapped ? 0 : 2;
            (land.colors || []).forEach(function (color) {
                if (!existing[color]) score += 1;
            });
            if (score > bestScore) {
                bestScore = score;
                best = i;
            }
        }
        return best;
    }

    function turnSimMedian(values) {
        var sorted = values.slice().sort(function (a, b) { return a - b; });
        if (!sorted.length) return null;
        var mid = Math.floor(sorted.length / 2);
        if (sorted.length % 2) return sorted[mid];
        return (sorted[mid - 1] + sorted[mid]) / 2;
    }

    function turnSimZeroes(size) {
        var out = [];
        for (var i = 0; i <= size; i++) out.push(0);
        return out;
    }

    function simulateTurns(deck, options) {
        options = options || {};
        var built = turnSimBuildPool(deck, options);
        var pool = built.pool;
        var commander = built.commander;
        if (!pool.length) return { error: 'Add cards to the main deck first.' };

        var simulations = parseInt(options.simulations, 10);
        if (!(simulations > 0)) simulations = 2000;
        simulations = Math.min(50000, Math.max(1, simulations));

        var turns = parseInt(options.turns, 10);
        if (!(turns > 0)) turns = 8;
        turns = Math.min(15, Math.max(1, turns));

        var handSize = 7;
        var minLands = parseInt(options.minLands, 10);
        if (isNaN(minLands)) minLands = 2;
        minLands = Math.max(0, Math.min(handSize, minLands));
        var maxMulligans = parseInt(options.maxMulligans, 10);
        if (isNaN(maxMulligans)) maxMulligans = 1;
        maxMulligans = Math.max(0, Math.min(handSize, maxMulligans));
        var freeMulligan = options.freeMulligan !== false;
        var drawFirstTurn = options.drawFirstTurn !== false;

        var seed = options.seed;
        if (typeof seed === 'string' && seed.trim() !== '') seed = parseInt(seed, 10);
        if (typeof seed !== 'number' || !isFinite(seed)) {
            seed = Math.floor(Math.random() * 4294967296);
        }
        seed = seed >>> 0;
        var rng = handSimRng(seed);

        var planNames = {};
        var planCardList = [];
        (options.planCards || []).forEach(function (name) {
            var trimmed = String(name || '').trim();
            var key = trimmed.toLowerCase();
            if (key && !planNames[key]) {
                planNames[key] = true;
                planCardList.push(trimmed);
            }
        });
        var planCardCount = planCardList.length;

        var indices = [];
        for (var i = 0; i < pool.length; i++) indices.push(i);

        var landDrops = turnSimZeroes(turns);
        var manaTotals = turnSimZeroes(turns);
        var manaAtLeast = turnSimZeroes(turns);
        var commanderCasts = turnSimZeroes(turns);
        var planOnline = turnSimZeroes(turns);
        var colorSources = {};
        HAND_SIM_COLORS.forEach(function (color) {
            colorSources[color.key] = turnSimZeroes(turns);
        });

        var totalMulligans = 0;
        var mulliganGames = 0;
        var commanderTurns = [];
        var planTurns = [];
        var screwGames = 0;
        var commanderScrewGames = 0;
        var fastStarts = 0;
        var commanderSeen = 0;

        for (var sim = 0; sim < simulations; sim++) {
            var hand = handSimTake(pool, indices, 0, handSize, rng);
            var mulligans = 0;
            while (mulligans < maxMulligans &&
                   minLands > 0 &&
                   handSimLandCount(hand) < minLands) {
                mulligans++;
                hand = handSimTake(pool, indices, 0, handSize, rng);
            }
            var bottom = freeMulligan ? Math.max(0, mulligans - 1) : mulligans;
            if (bottom > 0) hand = hand.slice(0, Math.max(0, hand.length - bottom));
            totalMulligans += mulligans;
            if (mulligans > 0) mulliganGames++;

            var libraryPos = handSize;
            if (drawFirstTurn) {
                hand = hand.concat(handSimTake(pool, indices, libraryPos, 1, rng));
                libraryPos++;
            }

            var lands = [];
            var commanderTurn = 0;
            var planTurn = 0;
            var screwed = false;
            var commanderScrewed = false;
            if (commander) commanderSeen++;

            for (var turn = 1; turn <= turns; turn++) {
                if (turn > 1) {
                    hand = hand.concat(handSimTake(pool, indices, libraryPos, 1, rng));
                    libraryPos++;
                }

                var landIndex = turnSimChooseLand(hand, lands);
                if (landIndex >= 0) {
                    var land = hand.splice(landIndex, 1)[0];
                    land.playedTurn = turn;
                    lands.push(land);
                    landDrops[turn]++;
                }

                var usable = [];
                var untapped = 0;
                lands.forEach(function (played) {
                    if (!played.entersTapped || played.playedTurn < turn) {
                        usable.push(played);
                        untapped++;
                    }
                });
                manaTotals[turn] += untapped;
                if (untapped >= turn) manaAtLeast[turn]++;

                var turnSources = { W: 0, U: 0, B: 0, R: 0, G: 0 };
                usable.forEach(function (played) {
                    var colors = played.colors || [];
                    if (colors.length >= 5) {
                        turnSources.W++; turnSources.U++; turnSources.B++;
                        turnSources.R++; turnSources.G++;
                        return;
                    }
                    colors.forEach(function (color) {
                        if (turnSources[color] !== undefined) turnSources[color]++;
                    });
                });
                HAND_SIM_COLORS.forEach(function (color) {
                    if (turnSources[color.key] > 0) colorSources[color.key][turn]++;
                });

                if (commander && commanderTurn === 0 && untapped >= commander.mv) {
                    if (turnSimCanPay(commander, usable)) {
                        commanderTurn = turn;
                        commanderCasts[turn]++;
                    } else {
                        commanderScrewed = true;
                    }
                }

                if (planTurn === 0) {
                    var foundPlan = false;
                    if (planCardCount) {
                        for (var p = 0; p < hand.length && !foundPlan; p++) {
                            var card = hand[p];
                            if (planNames[String(card.name).toLowerCase()] &&
                                untapped >= card.mv && turnSimCanPay(card, usable)) {
                                foundPlan = true;
                            }
                        }
                        if (!foundPlan && commander && planNames[String(commander.name).toLowerCase()] &&
                            untapped >= commander.mv && turnSimCanPay(commander, usable)) {
                            foundPlan = true;
                        }
                    } else {
                        for (var q = 0; q < hand.length && !foundPlan; q++) {
                            var candidate = hand[q];
                            if (candidate.roles.indexOf('Win Condition') !== -1 &&
                                untapped >= candidate.mv && turnSimCanPay(candidate, usable)) {
                                foundPlan = true;
                            }
                        }
                        if (!foundPlan && commander &&
                            commander.roles.indexOf('Win Condition') !== -1 &&
                            untapped >= commander.mv && turnSimCanPay(commander, usable)) {
                            foundPlan = true;
                        }
                    }
                    if (foundPlan) {
                        planTurn = turn;
                        planOnline[turn]++;
                    }
                }

                for (var s = 0; s < hand.length; s++) {
                    var spell = hand[s];
                    if (spell.isLand || spell.mv > turn + 1) continue;
                    if (untapped >= spell.mv && !turnSimCanPay(spell, usable)) {
                        screwed = true;
                    }
                }

                if (turn === 3 && untapped >= 3) fastStarts++;
            }

            if (commanderTurn) commanderTurns.push(commanderTurn);
            if (planTurn) planTurns.push(planTurn);
            if (screwed) screwGames++;
            if (commanderScrewed) commanderScrewGames++;
        }

        function rate(count) {
            return simulations ? count / simulations : 0;
        }

        var mana = [];
        var colors = {};
        for (var t = 1; t <= turns; t++) {
            mana.push({
                turn: t,
                pLandDrop: rate(landDrops[t]),
                avgMana: simulations ? manaTotals[t] / simulations : 0,
                pManaAtLeast: rate(manaAtLeast[t])
            });
        }
        HAND_SIM_COLORS.forEach(function (color) {
            colors[color.key] = [];
            for (var ct = 1; ct <= turns; ct++) {
                colors[color.key].push(rate(colorSources[color.key][ct]));
            }
        });

        function cumulative(byTurn, turn) {
            var total = 0;
            for (var i = 1; i <= turn; i++) total += byTurn[i];
            return rate(total);
        }

        var commanderSummary = null;
        if (commander) {
            var pCastableBy = [];
            for (var c = 1; c <= turns; c++) pCastableBy.push(cumulative(commanderCasts, c));
            commanderSummary = {
                name: commander.name,
                mv: commander.mv,
                pips: commander.pips,
                hybrid: commander.hybrid,
                pCastableBy: pCastableBy,
                pCastableBy4: cumulative(commanderCasts, Math.min(4, turns)),
                castRate: rate(commanderTurns.length),
                medianTurn: turnSimMedian(commanderTurns),
                colorScrewRate: rate(commanderScrewGames)
            };
        }

        var planSummary = null;
        if (planCardCount || commander) {
            var pOnlineBy = [];
            for (var o = 1; o <= turns; o++) pOnlineBy.push(cumulative(planOnline, o));
            planSummary = {
                cards: planCardList,
                pOnlineBy: pOnlineBy,
                pOnlineBy6: cumulative(planOnline, Math.min(6, turns)),
                onlineRate: rate(planTurns.length),
                medianTurn: turnSimMedian(planTurns)
            };
        }

        return {
            simulations: simulations,
            seed: seed,
            turns: turns,
            handSize: handSize,
            poolSize: pool.length,
            drawFirstTurn: drawFirstTurn,
            includeCommander: !!commander,
            mulligan: {
                minLands: minLands,
                maxMulligans: maxMulligans,
                freeMulligan: freeMulligan,
                rate: rate(mulliganGames),
                average: simulations ? totalMulligans / simulations : 0
            },
            mana: mana,
            colors: colors,
            commander: commanderSummary,
            plan: planSummary,
            metrics: {
                keepRate: 1 - rate(mulliganGames),
                colorScrewRate: rate(screwGames),
                commanderColorScrewRate: rate(commanderScrewGames),
                pFastStart: rate(fastStarts),
                pOnCurveBy: (function () {
                    var out = [];
                    for (var i = 1; i <= turns; i++) out.push(rate(manaAtLeast[i]));
                    return out;
                }())
            },
            note: (
                'Mana-only goldfish: it ignores interaction and other spends, ' +
                'so cast turns are an optimistic bound, not a prediction.'
            )
        };
    }

    /* ─── Deck Data Model ─── */
    function isUnsafeSectionName(name) {
        /* These keys trip JavaScript's prototype setters instead of creating an
           own property, silently losing cards on export/import round-trips. */
        var lowered = String(name || '').toLowerCase();
        return lowered === '__proto__' || lowered === 'constructor' || lowered === 'prototype';
    }

    function hasOwn(obj, key) {
        // sections is a null-prototype map, so it has no hasOwnProperty method.
        return Object.prototype.hasOwnProperty.call(obj, key);
    }

    function Deck() {
        this.name = '';
        this.commander = null;    // { uuid, setCode, number, name, ... }
        this.cards = [];          // [{ uuid, setCode, number, name, quantity, ... }]
        this.evalData = null;     // Commander eval analysis (from embedded eval iframe)
        this.sections = Object.create(null); // { "Sideboard": [card, ...], "Maybeboard": [card, ...], custom: [...] }
        this.overflowSection = DEFAULT_OVERFLOW_SECTION; // where full-main-deck adds go
        this.outline = [];        // [{ name, text, cards: [card, ...] }, ...] — Deck Outline sections
        this.guideline = null;    // Guideline template name string (or null)
        this.reviewNotes = '';    // Deck Doctor brief / Rule 0 notes
        this.reviewNotesUpdatedAt = ''; // Written by Deck Doctor only
        this.deckBrief = null;    // Structured Deck Doctor brief (owned by Deck Doctor)
        this.goldfish = null;     // Latest goldfish run for this deck (replaced, not versioned)
        this.pricingStore = null; // Per-deck pricing override (null = use global)
        this.pricingSections = {}; // Section include toggles for cost { "main": true, "Sideboard": false, ... }
        this._savedName = null;   // Last name successfully persisted (rename tracking)
        this._serverHash = null;  // Last saved content hash (optimistic concurrency)
    }

    Deck.prototype.addCard = function (cardData) {
        if (!cardData || !cardData.uuid) return { error: 'Invalid card data.' };

        // Commander logic
        if (cardData.isLegendary && cardData.isCreature) {
            if (!this.commander) {
                // A card can already be in the 99 (e.g. loaded from an older
                // save or added before the commander was set). It becomes the
                // commander, so drop that main-deck copy instead of counting
                // the same card twice.
                this._removeMainCard(cardData.uuid);
                this.commander = cardData;
                recordHistoryEvent('add', cardData, 'commander');
                return { ok: true, isCommander: true };
            } else if (this.commander.uuid === cardData.uuid) {
                this._removeMainCard(cardData.uuid);
                return { ok: true, isCommander: true }; // already set
            }
            // Try to replace commander
            return { error: 'Commander slot already filled. Clear it first to change commander.' };
        }

        return this._addToMain(cardData);
    };

    Deck.prototype._addToMain = function (cardData) {
        // Regular card — a full main deck overflows instead of rejecting.
        var currentTotal = this.getTotalCount();
        if (currentTotal >= MAX_CARDS) {
            return this._addToOverflow(cardData);
        }

        // Check if card already in deck
        var existing = this.cards.find(function (c) { return c.uuid === cardData.uuid; });
        if (existing) {
            if (!isSingletonExempt(cardData) && (existing.quantity || 1) >= 1) {
                return { error: 'Only one copy of this card is allowed in a Commander deck.' };
            }
            existing.quantity = (parseInt(existing.quantity, 10) || 1) + 1;
            recordHistoryEvent('add', cardData, 'main');
            return { ok: true };
        }

        cardData.quantity = 1;
        cardData.tags = [];
        this.cards.push(cardData);
        recordHistoryEvent('add', cardData, 'main');
        return { ok: true };
    };

    Deck.prototype.addCardTo99 = function (cardData) {
        if (!cardData || !cardData.uuid) return { error: 'Invalid card data.' };

        // The commander is a separate card, not part of the 99. Adding its
        // uuid to the main deck would make the UI show it in the creature list
        // and count the deck twice.
        if (this.commander && this.commander.uuid === cardData.uuid) {
            return { error: 'This card is already your commander.' };
        }

        // Other legendary creatures can be in the 99 — skip commander logic.
        return this._addToMain(cardData);
    };

    Deck.prototype._addToOverflow = function (cardData) {
        /* Main deck is full: put the card in the configured overflow section
           (Maybeboard by default), creating that section if needed. Explicit
           section targets never reach this path — they are handled by
           addToSection/moveCardBetweenSections. */
        if (!this.sections) this.sections = Object.create(null);
        var sectionName = this.overflowSection || DEFAULT_OVERFLOW_SECTION;
        var created = false;
        if (!hasOwn(this.sections, sectionName)) {
            this.sections[sectionName] = [];
            created = true;
        }
        var result = this.addToSection(sectionName, cardData);
        if (result.error) return result;
        result.overflow = true;
        result.section = sectionName;
        result.createdSection = created;
        return result;
    };

    /* ── Custom Sections ── */
    Deck.prototype.addToSection = function (sectionName, cardData) {
        if (!cardData || !cardData.uuid) return { error: 'Invalid card data.' };
        if (!this.sections) this.sections = Object.create(null);
        var section = this.sections[sectionName];
        if (!section) return { error: 'Section "' + sectionName + '" does not exist. Create it first.' };
        var existing = section.find(function (c) { return c.uuid === cardData.uuid; });
        if (existing) {
            existing.quantity = (parseInt(existing.quantity, 10) || 1) + 1;
        } else {
            cardData.quantity = 1;
            cardData.tags = [];
            section.push(cardData);
        }
        recordHistoryEvent('add', cardData, sectionName);
        return { ok: true };
    };

    Deck.prototype.removeFromSection = function (sectionName, uuid) {
        var section = this.sections[sectionName];
        if (!section) return false;
        var idx = section.findIndex(function (c) { return c.uuid === uuid; });
        if (idx === -1) return false;
        var removed = section[idx];
        section.splice(idx, 1);
        recordHistoryEvent('remove', removed, sectionName);
        return true;
    };

    Deck.prototype.setSectionQuantity = function (sectionName, uuid, qty) {
        if (qty < 1) return false;
        var section = this.sections[sectionName];
        if (!section) return false;
        var card = section.find(function (c) { return c.uuid === uuid; });
        if (!card) return false;
        card.quantity = qty;
        return true;
    };

    Deck.prototype.getSectionCount = function (sectionName) {
        var section = this.sections[sectionName];
        if (!section) return 0;
        return section.reduce(function (sum, c) { return sum + (c.quantity || 1); }, 0);
    };

    Deck.prototype.createSection = function (name) {
        if (!name || !name.trim()) return { error: 'Section name is required.' };
        var key = name.trim();
        var reserved = ['main', 'commander'];
        if (reserved.indexOf(key.toLowerCase()) !== -1) return { error: 'Reserved name.' };
        if (isUnsafeSectionName(key)) return { error: 'Reserved name.' };
        if (!this.sections) this.sections = Object.create(null);
        if (hasOwn(this.sections, key)) return { error: 'Section already exists.' };
        this.sections[key] = [];
        return { ok: true, name: key };
    };

    Deck.prototype.deleteSection = function (name) {
        if (!this.sections || !hasOwn(this.sections, name)) return { error: 'Section not found.' };
        delete this.sections[name];
        return { ok: true };
    };

    Deck.prototype.moveCardBetweenSections = function (cardData, fromSection, toSection) {
        // fromSection or toSection can be '' for main deck, or a section name
        // Preserve card quantity and tags across the move
        var movedCard = Object.assign({}, cardData);

        // Validate target BEFORE removing from source (otherwise a missing
        // section silently destroys the card).
        var target = null;
        if (toSection) {
            target = this.sections[toSection];
            if (!target) return { error: 'Section "' + toSection + '" does not exist.' };
        } else {
            target = this.cards;
            if (this.commander && this.commander.uuid === movedCard.uuid) {
                return { error: 'This card is already your commander.' };
            }
            var alreadyInMain = target.find(function (c) { return c.uuid === movedCard.uuid; });
            if (this.getTotalCount() + (movedCard.quantity || 1) > MAX_CARDS) {
                return { error: 'Moving this card would exceed the ' + MAX_CARDS + '-card limit.' };
            }
            if (!isSingletonExempt(movedCard) && (movedCard.quantity || 1) > 1) {
                return { error: 'Only one copy of this card is allowed in a Commander deck.' };
            }
            if (!isSingletonExempt(movedCard) && alreadyInMain) {
                return { error: 'Only one copy of this card is allowed in a Commander deck.' };
            }
        }

        // Remove from source
        if (fromSection) {
            this.removeFromSection(fromSection, cardData.uuid);
        } else {
            this.removeCard(cardData.uuid);
        }

        // Add to target (preserving quantity/tags). Merge on duplicate uuid so a
        // card already present in the target increments instead of duplicating.
        var existing = target.find(function (c) { return c.uuid === movedCard.uuid; });
        if (existing) {
            existing.quantity = (existing.quantity || 1) + (movedCard.quantity || 1);
            recordHistoryEvent('add', movedCard, toSection || 'main');
        } else {
            target.push(movedCard);
            recordHistoryEvent('add', movedCard, toSection || 'main');
        }
        return { ok: true };
    };

    Deck.prototype.setCardNote = function (uuid, sectionName, note) {
        // Persist a free-text note onto a single card. sectionName '' = main
        // deck, otherwise the named custom section. Cards with duplicate uuids
        // across the main deck and a section are disambiguated by section.
        var list = sectionName ? (this.sections && this.sections[sectionName]) : this.cards;
        if (!list) return { error: 'Card not found.' };
        var card = list.find(function (c) { return c.uuid === uuid; });
        if (!card) return { error: 'Card not found.' };
        card.note = note || '';
        return { ok: true };
    };

    Deck.prototype.setRemovalMark = function (uuid, sectionName, marked) {
        // Mark a card as a replacement candidate without removing it. The flag
        // is persisted with the deck and survives section moves.
        var list = sectionName ? (this.sections && this.sections[sectionName]) : this.cards;
        if (!list) return { error: 'Card not found.' };
        var card = list.find(function (c) { return c.uuid === uuid; });
        if (!card) return { error: 'Card not found.' };
        if (marked) {
            card.markedForRemoval = true;
        } else {
            delete card.markedForRemoval;
        }
        return { ok: true, marked: !!marked, card: card };
    };

    Deck.prototype._removeMainCard = function (uuid) {
        /* Remove a main-deck copy without touching the commander slot. Used
           when a card is promoted to commander so it does not remain in the
           99 and get counted twice. */
        var idx = this.cards.findIndex(function (c) { return c.uuid === uuid; });
        if (idx === -1) return null;
        var removed = this.cards[idx];
        this.cards.splice(idx, 1);
        return removed;
    };

    Deck.prototype.removeCard = function (uuid) {
        if (this.commander && this.commander.uuid === uuid) {
            recordHistoryEvent('remove', this.commander, 'commander');
            this.commander = null;
            return true;
        }
        var idx = this.cards.findIndex(function (c) { return c.uuid === uuid; });
        if (idx === -1) return false;
        var removed = this.cards[idx];
        this.cards.splice(idx, 1);
        recordHistoryEvent('remove', removed, 'main');
        return true;
    };

    Deck.prototype.addWithQuantity = function (cardData, qty) {
        /* Bulk add for text/template imports. Basic lands and explicit
           "any number" cards may exceed one copy; other cards are still
           singleton. Enforces the deck size limit. Always goes to 99. */
        if (!cardData || !cardData.uuid) return { error: 'Invalid card data.' };
        qty = parseInt(qty, 10);
        if (!qty || qty < 1) return { error: 'Quantity must be at least 1.' };
        if (this.commander && this.commander.uuid === cardData.uuid) {
            return { error: 'This card is already your commander.' };
        }

        var currentTotal = this.getTotalCount();
        if (currentTotal + qty > MAX_CARDS) {
            return { error: 'Adding ' + qty + '× ' + cardData.name + ' would exceed the ' + MAX_CARDS + '-card limit.' };
        }

        var existing = this.cards.find(function (c) { return c.uuid === cardData.uuid; });
        if (!isSingletonExempt(cardData)) {
            if (existing) {
                return { error: 'Only one copy of this card is allowed in a Commander deck.' };
            }
            if (qty > 1) {
                return { error: 'Only one copy of this card is allowed in a Commander deck.' };
            }
        }
        if (existing) {
            existing.quantity = (parseInt(existing.quantity, 10) || 1) + qty;
            recordHistoryEvent('add', Object.assign({}, cardData, { quantity: qty }), 'main');
            return { ok: true };
        }

        cardData.quantity = qty;
        cardData.tags = [];
        this.cards.push(cardData);
        recordHistoryEvent('add', cardData, 'main');
        return { ok: true };
    };

    Deck.prototype.setQuantity = function (uuid, qty) {
        qty = parseInt(qty, 10);
        if (!qty || qty < 1) return false;
        var card = this.cards.find(function (c) { return c.uuid === uuid; });
        if (!card) return false;
        if (!isSingletonExempt(card) && qty > 1) return false;
        var oldQty = card.quantity;
        card.quantity = qty;
        // Check max deck size
        if (this.getTotalCount() > MAX_CARDS) {
            card.quantity = oldQty;
            return false;
        }
        return true;
    };

    Deck.prototype.getTotalCount = function () {
        var total = this.cards.reduce(function (sum, c) { return sum + c.quantity; }, 0);
        // Defensive: old saves may still have the commander in the 99 until
        // fromImport normalizes them. Never count that same card twice.
        if (this.commander) {
            var commanderUuid = this.commander.uuid;
            var commanderInMain = this.cards.some(function (c) {
                return c.uuid === commanderUuid;
            });
            if (!commanderInMain) total += 1;
        }
        return total;
    };

    Deck.prototype.clear = function () {
        this.name = '';
        this.commander = null;
        this.cards = [];
        this.evalData = null;
        this.sections = Object.create(null);
        this.overflowSection = DEFAULT_OVERFLOW_SECTION;
        this.outline = [];
        this.guideline = null;
        this.reviewNotes = '';
        this.reviewNotesUpdatedAt = '';
        this.deckBrief = null;
        this.goldfish = null;
        this.pricingStore = null;
        this.pricingSections = {};
        this._savedName = null;
        this._serverHash = null;
    };

    Deck.prototype.clearContents = function () {
        /* Replace the deck's card contents while preserving its identity and
           presentation metadata (name, outline, guideline, pricing options).
           Used by the "Replace current deck contents" text import. */
        this.commander = null;
        this.cards = [];
        this.evalData = null;
        this.sections = Object.create(null);
        this.overflowSection = DEFAULT_OVERFLOW_SECTION;
        this.goldfish = null;
    };

    Deck.prototype.getCommanderCI = function () {
        return (this.commander && this.commander.colorIdentity) || '';
    };

    Deck.prototype.toExport = function () {
        var cardMapper = function (c) {
            return {
                uuid: c.uuid,
                setCode: c.setCode,
                number: c.number,
                name: c.name,
                types: c.types,
                manaCost: c.manaCost,
                manaValue: c.manaValue,
                colors: c.colors,
                colorIdentity: c.colorIdentity,
                imageUrl: c.imageUrl,
                quantity: c.quantity,
                text: c.text,
                supertypes: c.supertypes,
                tags: c.tags || [],
                note: c.note || '',
                markedForRemoval: !!c.markedForRemoval,
                scryfallId: c.scryfallId || '',
                roles: c.roles || [],
                rolePrimary: c.rolePrimary || '',
                rolesVersion: c.rolesVersion || 0,
            };
        };

        var sectionsExport = Object.create(null);
        if (this.sections) {
            Object.keys(this.sections).forEach(function (key) {
                sectionsExport[key] = this.sections[key].map(cardMapper);
            }.bind(this));
        }

        var outlineExport = (this.outline || []).map(function (sec) {
            return {
                name: sec.name || '',
                text: sec.text || '',
                cards: (sec.cards || []).map(cardMapper),
            };
        });

        return {
            name: this.name,
            commander: this.commander,
            evalData: this.evalData,
            cards: this.cards.map(cardMapper),
            sections: sectionsExport,
            overflowSection: this.overflowSection || DEFAULT_OVERFLOW_SECTION,
            outline: outlineExport,
            guideline: this.guideline,
            reviewNotes: this.reviewNotes || '',
            reviewNotesUpdatedAt: this.reviewNotesUpdatedAt || '',
            deckBrief: this.deckBrief || null,
            pricingStore: this.pricingStore || null,
            pricingSections: this.pricingSections || {},
        };
    };

    Deck.prototype.toTextExport = function () {
        // Plain-text "deckbox" list, importable by Moxfield / Archidekt.
        // Commander first (auto-detected), then the main deck, then each
        // non-empty section as a header line followed by its cards.
        var lines = [];

        if (this.commander && this.commander.name) {
            lines.push('1 ' + this.commander.name);
            lines.push('');  // blank line separates commander from main deck
        }

        (this.cards || []).forEach(function (c) {
            lines.push((c.quantity || 1) + ' ' + c.name);
        });

        if (this.sections) {
            Object.keys(this.sections).forEach(function (key) {
                var cards = this.sections[key] || [];
                if (!cards.length) return;
                lines.push('');
                lines.push(key);
                cards.forEach(function (c) {
                    lines.push((c.quantity || 1) + ' ' + c.name);
                });
            }.bind(this));
        }

        return lines.join('\n') + '\n';
    };

    Deck.prototype.toOutlineTextExport = function () {
        // Plain-text export of the Deck Outline: each section's name as a
        // header, its narrative text, and (when present) a list of example
        // card names. Empty sections are skipped so pasting stays clean.
        var lines = [];
        this.ensureOutline().forEach(function (sec) {
            var text = (sec.text || '').trim();
            var cards = (sec.cards || []).map(function (c) { return c.name || ''; }).filter(Boolean);
            if (!text && !cards.length) return;
            if (lines.length) lines.push('');
            lines.push((sec.name || 'Untitled').trim());
            if (text) lines.push(text);
            if (cards.length) lines.push('Example cards: ' + cards.join(', '));
        });
        return lines.join('\n') + '\n';
    };

    Deck.prototype.toPresentationHTML = function (imgResolver) {
        /* Self-contained presentation page (no external deps). `imgResolver`
           is (size, scryfallId) -> dataURI string or '' for a placeholder. */
        function typeLine(card) {
            if (card.type) return card.type;  // full type line when present (commander / card-lookup)
            var parts = [];
            if (card.supertypes) parts.push(card.supertypes);
            if (card.types) parts.push(card.types.replace(/,/g, ' '));
            return parts.join(' ');
        }

        function imgTag(size, scryfallId, alt) {
            var uri = imgResolver(size, scryfallId);
            if (!uri) return '';
            var cls = size === 'normal' ? 'cmdr-img' : 'card-thumb';
            return '<img class="' + cls + '" src="' + uri + '" alt="' + escapeAttr(alt) + '" loading="lazy">';
        }

        var parts = [];

        // ── Commander hero ──
        parts.push('<header class="hero">');
        if (this.commander) {
            var cmdr = this.commander;
            var img = imgTag('normal', cmdr.scryfallId, cmdr.name);
            parts.push(img || '<div class="cmdr-ph">' + escapeHtml(cmdr.name) + '</div>');
            parts.push('<div class="hero-body">');
            parts.push('<h1>' + escapeHtml(cmdr.name) + '</h1>');
            parts.push('<div class="cmdr-mana">' + renderManaChips(cmdr.manaCost) + '</div>');
            parts.push('<div class="cmdr-type">' + escapeHtml(typeLine(cmdr)) + '</div>');
            if (cmdr.colorIdentity) {
                parts.push('<div class="cmdr-ci">Color identity: ' + escapeHtml(cmdr.colorIdentity) + '</div>');
            }
            if (cmdr.text) parts.push('<p class="oracle">' + escapeHtml(cmdr.text) + '</p>');
            parts.push('</div>');
        }
        parts.push('</header>');

        // ── Deck Outline sections ──
        // Each example card is a clickable thumbnail: no mana cost, type, or
        // oracle text — clicking opens a modal with the enlarged card image.
        var outline = this.ensureOutline();
        outline.forEach(function (sec) {
            var cards = sec.cards || [];

            parts.push('<section class="block"><h2>' + escapeHtml(sec.name || '') + '</h2>');
            if (sec.text) {
                parts.push('<div class="outline-text">' + escapeHtml(sec.text).replace(/\n/g, '<br>') + '</div>');
            }
            if (cards.length) {
                parts.push('<div class="card-grid">');
                cards.forEach(function (c) {
                    var img = imgTag('small', c.scryfallId, c.name);
                    var large = imgResolver('normal', c.scryfallId) || '';
                    parts.push('<button type="button" class="card" data-large="' + escapeAttr(large) + '" data-name="' + escapeAttr(c.name) + '">'
                        + img
                        + '<span class="card-name">' + escapeHtml(c.name) + '</span>'
                        + '</button>');
                });
                parts.push('</div>');
            }
            parts.push('</section>');
        });

        parts.push('<div class="modal" id="card-modal" role="dialog" aria-modal="true">'
            + '<img id="card-modal-img" alt="">'
            + '</div>');

        var title = (this.name || 'Deck') + ' — Deck Presentation';
        var body = parts.join('\n');

        return '<!DOCTYPE html>\n<html lang="en">\n<head>\n'
            + '<meta charset="UTF-8">\n'
            + '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
            + '<title>' + escapeHtml(title) + '</title>\n'
            + '<style>\n' + PRESENTATION_CSS + '\n</style>\n'
            + '</head>\n<body>\n'
            + body
            + '\n<script>\n'
            + '(function(){'
            + 'var modal=document.getElementById("card-modal");'
            + 'var img=document.getElementById("card-modal-img");'
            + 'if(!modal||!img)return;'
            + 'var cards=document.querySelectorAll("button.card");'
            + 'for(var i=0;i<cards.length;i++){'
            + 'cards[i].addEventListener("click",function(){'
            + 'var large=this.getAttribute("data-large");'
            + 'if(!large)return;'
            + 'img.src=large;'
            + 'img.alt=this.getAttribute("data-name")||"";'
            + 'modal.classList.add("open");'
            + '});}'
            + 'modal.addEventListener("click",function(e){'
            + 'if(e.target===modal)modal.classList.remove("open");'
            + '});'
            + 'document.addEventListener("keydown",function(e){'
            + 'if(e.key==="Escape")modal.classList.remove("open");'
            + '});'
            + '})();'
            + '\n</script>\n</body>\n</html>\n';
    };

    Deck.prototype.removalReportData = function () {
        /* Collect cards marked for removal (main deck + sections) and the
           unmarked cards from non-main sections that could replace them.
           Replacements are matched to cut candidates by card type. */
        var cuts = [];
        var candidates = [];
        var self = this;

        (this.cards || []).forEach(function (card) {
            if (card && card.markedForRemoval) cuts.push({ card: card, section: '' });
        });
        Object.keys(this.sections || {}).forEach(function (sectionName) {
            (self.sections[sectionName] || []).forEach(function (card) {
                if (!card) return;
                if (card.markedForRemoval) {
                    cuts.push({ card: card, section: sectionName });
                } else {
                    candidates.push({ card: card, section: sectionName });
                }
            });
        });

        var groups = {};
        cuts.forEach(function (entry) {
            var key = getSectionKey(entry.card);
            if (!groups[key]) groups[key] = { type: key, cuts: [], replacements: [] };
            groups[key].cuts.push(entry);
        });
        candidates.forEach(function (entry) {
            var key = getSectionKey(entry.card);
            if (groups[key]) groups[key].replacements.push(entry);
        });

        var order = TYPE_ORDER.concat(['Other']);
        var ordered = [];
        order.forEach(function (typeName) {
            if (groups[typeName]) ordered.push(groups[typeName]);
        });
        Object.keys(groups).forEach(function (typeName) {
            if (order.indexOf(typeName) === -1) ordered.push(groups[typeName]);
        });

        function byName(a, b) {
            return String(a.card.name || '').localeCompare(String(b.card.name || ''));
        }

        var replacementCount = 0;
        ordered.forEach(function (group) {
            group.cuts.sort(byName);
            group.replacements.sort(byName);
            replacementCount += group.replacements.length;
        });

        return {
            groups: ordered,
            cutCount: cuts.length,
            replacementCount: replacementCount
        };
    };

    Deck.prototype.toRemovalReportHTML = function (imgResolver) {
        /* Self-contained removal / replacement report. Images are inlined by
           the caller's imgResolver(size, scryfallId) -> data URI. */
        var report = this.removalReportData();

        function typeLine(card) {
            if (card.type) return card.type;
            var parts = [];
            if (card.supertypes) parts.push(card.supertypes);
            if (card.types) parts.push(card.types.replace(/,/g, ' '));
            return parts.join(' ');
        }

        function tile(entry, role) {
            var card = entry.card;
            var uri = imgResolver ? imgResolver('normal', card.scryfallId) : '';
            var img = uri
                ? '<img class="card-img" src="' + escapeAttr(uri) + '" alt="' + escapeAttr(card.name || '') + '" loading="lazy">'
                : '<div class="card-img placeholder">' + escapeHtml(card.name || 'Card image unavailable') + '</div>';
            var mana = renderManaChips(card.manaCost || '');
            var meta = typeLine(card);
            var source = entry.section ? ' · ' + entry.section : '';
            var badge = role === 'cut' ? 'Cut candidate' + source : 'Replacement' + source;
            // The stylesheet targets `.badge.replace`; the tile class is
            // `.card-tile.replacement`. Emit the badge class the CSS expects.
            var badgeClass = role === 'cut' ? 'cut' : 'replace';
            var note = card.note
                ? '<div class="note"><span class="note-label">Note</span>' +
                  escapeHtml(card.note).replace(/\n/g, '<br>') + '</div>'
                : '';

            return '<article class="card-tile ' + role + '">' +
                img +
                '<div class="card-body">' +
                    '<h4>' + escapeHtml(card.name || '') + '</h4>' +
                    (mana ? '<div class="mana">' + mana + '</div>' : '') +
                    (meta ? '<div class="card-meta">' + escapeHtml(meta) + '</div>' : '') +
                    '<span class="badge ' + badgeClass + '">' + escapeHtml(badge) + '</span>' +
                    note +
                '</div>' +
            '</article>';
        }

        function countText(n, singular, plural) {
            return n + ' ' + (n === 1 ? singular : plural);
        }

        var parts = [];
        parts.push('<div class="report">');
        parts.push('<header class="report-header">');
        parts.push('<h1>' + escapeHtml((this.name || 'Deck') + ' — Removal & Replacement Report') + '</h1>');
        parts.push('<div class="report-summary">' +
            countText(report.cutCount, 'card', 'cards') + ' marked for removal · ' +
            countText(report.replacementCount, 'potential replacement', 'potential replacements') +
            ' in matching types · Hover a card image to enlarge it</div>');
        parts.push('</header>');

        if (!report.groups.length) {
            parts.push('<p class="empty">No cards are marked for removal.</p>');
        }

        report.groups.forEach(function (group) {
            var cutTiles = group.cuts.map(function (entry) {
                return tile(entry, 'cut');
            }).join('');
            var replacementTiles = group.replacements.map(function (entry) {
                return tile(entry, 'replacement');
            }).join('');

            parts.push('<section class="type-block">');
            parts.push('<h2 class="type-title">' + escapeHtml(group.type) +
                ' <span class="type-count">' +
                countText(group.cuts.length, 'cut', 'cuts') + ' · ' +
                countText(group.replacements.length, 'replacement', 'replacements') +
                '</span></h2>');
            parts.push('<div class="report-columns">');
            parts.push('<div class="report-column cuts"><h3>Marked for removal</h3>' +
                '<div class="card-list">' + cutTiles + '</div></div>');
            parts.push('<div class="report-column replacements"><h3>Potential replacements</h3>' +
                '<div class="card-list">' +
                (replacementTiles || '<div class="empty">No potential replacements of this type.</div>') +
                '</div></div>');
            parts.push('</div></section>');
        });

        parts.push('</div>');
        parts.push('<div class="card-image-preview" id="card-image-preview" aria-hidden="true">' +
            '<img id="card-image-preview-img" alt="">' +
        '</div>');
        parts.push('<script>\n(function(){' +
            'var preview=document.getElementById("card-image-preview");' +
            'var image=document.getElementById("card-image-preview-img");' +
            'if(!preview||!image)return;' +
            'var cards=document.querySelectorAll("img.card-img");' +
            'for(var i=0;i<cards.length;i++){' +
                'cards[i].addEventListener("mouseenter",function(){' +
                    'image.src=this.src;image.alt=this.alt||"";preview.classList.add("open");' +
                '});' +
                'cards[i].addEventListener("mouseleave",function(){' +
                    'preview.classList.remove("open");' +
                '});' +
            '}' +
            'document.addEventListener("keydown",function(e){' +
                'if(e.key==="Escape")preview.classList.remove("open");' +
            '});' +
            'window.addEventListener("scroll",function(){preview.classList.remove("open");},true);' +
        '})();\n<\/script>');

        return '<!DOCTYPE html>\n<html lang="en">\n<head>\n' +
            '<meta charset="UTF-8">\n' +
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n' +
            '<title>' + escapeHtml((this.name || 'Deck') + ' — Removal & Replacement Report') + '</title>\n' +
            '<style>\n' + REMOVAL_REPORT_CSS + '\n</style>\n' +
            '</head>\n<body>\n' +
            parts.join('\n') +
            '\n</body>\n</html>\n';
    };

    Deck.prototype.fromImport = function (data) {
        this.name = data.name || '';
        this.commander = data.commander || null;
        this.evalData = data.evalData || null;
        this.guideline = data.guideline || null;
        this.reviewNotes = data.reviewNotes || '';
        this.reviewNotesUpdatedAt = data.reviewNotesUpdatedAt || '';
        this.deckBrief = data.deckBrief || null;
        this.goldfish = data.goldfish || null;
        this.pricingStore = data.pricingStore || null;
        this.pricingSections = data.pricingSections || {};
        this.overflowSection = data.overflowSection || DEFAULT_OVERFLOW_SECTION;
        this._serverHash = data._contentHash || null;
        // Heal older saves that stored the commander in the 99 as well as the
        // commander slot. Keeping it would show it as a creature and count the
        // deck one card too high.
        var commanderUuid = this.commander && this.commander.uuid;
        this.cards = (data.cards || [])
            .filter(function (c) { return !commanderUuid || c.uuid !== commanderUuid; })
            .map(function (c) {
                var card = Object.assign({}, c, {
                    quantity: parseInt(c.quantity, 10) || 1
                });
                if (!card.tags) card.tags = [];
                if (!card.note) card.note = '';
                return card;
            });
        this.sections = Object.create(null);
        var sectionsData = data.sections || {};
        var self = this;
        Object.keys(sectionsData).forEach(function (key) {
            if (isUnsafeSectionName(key)) return;
            self.sections[key] = (sectionsData[key] || []).map(function (c) {
                var card = Object.assign({}, c, {
                    quantity: parseInt(c.quantity, 10) || 1
                });
                if (!card.tags) card.tags = [];
                if (!card.note) card.note = '';
                return card;
            });
        });

        // Deck Outline — ordered array of { name, text, cards[] }. Seed the
        // three defaults when absent so the editor/export never start blank.
        this.outline = (data.outline || []).map(function (sec) {
            return {
                name: sec.name || '',
                text: sec.text || '',
                cards: (sec.cards || []).map(function (c) {
                    var card = Object.assign({}, c, {
                        quantity: parseInt(c.quantity, 10) || 1
                    });
                    if (!card.tags) card.tags = [];
                    if (!card.note) card.note = '';
                    return card;
                }),
            };
        });
        if (!this.outline.length) {
            this.outline = self.defaultOutline();
        }
    };

    Deck.prototype.defaultOutline = function () {
        /* Seed the three default Deck Outline sections. A fresh section carries
           a name, an empty narrative body, and an empty example-card list. */
        return [
            { name: 'Description', text: '', cards: [] },
            { name: 'Strategy', text: '', cards: [] },
            { name: 'How to Win', text: '', cards: [] },
        ];
    };

    Deck.prototype.ensureOutline = function () {
        /* Return the current outline, seeding the three defaults when empty.
           The seed must be written into the model: every editor/drop handler
           looks up deck.outline[idx], so returning a detached default array
           made the visible sections impossible to edit. clear() can still set
           an empty outline; the defaults reappear on the next read. */
        if (!this.outline || !this.outline.length) {
            this.outline = this.defaultOutline();
        }
        return this.outline;
    };

    /* ─── Server-side Persistence ─── */

    var saveTimer = null;
    var needsSave = false;

    function saveDeckToServer(deck, useBeacon, keepaliveOnly) {
        if (!deck.name) {
            updateSaveStatus('unsaved', 'Name your deck to save');
            return;
        }
        var exportData = deck.toExport();
        if (deck._savedName && deck._savedName !== deck.name) {
            exportData.previousName = deck._savedName;
        }
        // Send the last loaded/saved content hash so the server can reject a
        // stale full-deck write instead of silently erasing a server-side
        // add-card (or another tab's edit).
        if (deck._serverHash) {
            exportData.baseHash = deck._serverHash;
        }
        var payload = JSON.stringify(exportData);

        if (useBeacon && navigator.sendBeacon) {
            var queued = navigator.sendBeacon(
                '/api/deck/save',
                new Blob([payload], {type: 'application/json'})
            );
            if (queued) {
                needsSave = false;
                return;
            }
            // Beacon queue rejected the payload (often > ~64 KB). Fall through
            // to a keepalive fetch; the visibility handler leaves the debounce
            // timer alive as a second chance.
        }

        updateSaveStatus('saving', 'Saving…');
        fetch('/api/deck/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: payload,
            keepalive: !!(useBeacon || keepaliveOnly),
        })
        .then(function (r) {
            return r.json().then(function (data) {
                return { status: r.status, data: data };
            });
        })
        .then(function (result) {
            var data = result.data || {};
            if (data.success) {
                deck._savedName = deck.name;
                if (data.hash) deck._serverHash = data.hash;
                updateSaveStatus('saved', 'Saved');
                needsSave = false;
            } else if (result.status === 409 && data.code === 'conflict') {
                handleSaveConflict(data);
            } else {
                updateSaveStatus('error', data.error || 'Save failed');
            }
        })
        .catch(function (e) {
            updateSaveStatus('error', 'Save failed');
        });
    }

    function handleSaveConflict(data) {
        /* Optimistic concurrency: the server refused a stale full-deck write.
           Offer the only safe resolution — reload the changed deck. */
        needsSave = true;
        updateSaveStatus('error', 'Deck changed elsewhere');
        var reload = window.confirm(
            'This deck was changed in another tab or page (for example, a card ' +
            'added from Search). Reload the saved deck and discard your unsaved ' +
            'changes?'
        );
        if (!reload) return;
        if (data && data.deck) {
            deck.fromImport(data.deck);
            deck.name = data.deck.name || deck.name;
            deck._savedName = deck.name;
            deck._serverHash = data.hash || null;
            needsSave = false;
            handSimAddedCards = [];
            handSimRemovedCards = [];
            handSimTagSelection = {};
            resetHandSimResults();
            renderAll();
            updateSaveStatus('saved', 'Reloaded');
        } else {
            loadSavedDeckByName(deck.name);
        }
    }

    function updateSaveStatus(state, text) {
        var el = $('#deck-save-status');
        if (!el) return;
        el.textContent = text;
        el.className = 'deck-save-status ' + state;
    }

    function loadDeckFromServer(name) {
        var xhr = new XMLHttpRequest();
        xhr.open('GET', '/api/deck/list', false);
        xhr.send();
        if (xhr.status === 200) {
            var decks = JSON.parse(xhr.responseText);
            for (var i = 0; i < decks.length; i++) {
                if (decks[i].name === name) return decks[i];
            }
        }
        return null;
    }

    function listSavedDecksFromServer() {
        try {
            var xhr = new XMLHttpRequest();
            xhr.open('GET', '/api/deck/list', false);
            xhr.send();
            if (xhr.status === 200) {
                var decks = JSON.parse(xhr.responseText);
                return decks.map(function (d) {
                    return {
                        name: d.name,
                        count: (d.cards || []).length,
                        commander: d.commander ? d.commander.name : ''
                    };
                }).sort(function (a, b) { return a.name.localeCompare(b.name); });
            }
        } catch (e) { /* ignore */ }
        return [];
    }

    /* ─── State ─── */
    var deck = new Deck();
    var currentSearchResults = [];
    var searchPage = 1;
    var searchTotalPages = 0;
    var searchParams = null;  // cached URLSearchParams for page navigation
    var similarPage = 1;
    var similarTotalPages = 0;
    var similarCardUrl = null;  // base URL for similar pagination
    var deckAnalysis = null;
    var deckPowerProfile = null;
    var deckPowerSim = null;
    var powerRunInProgress = false;
    var powerBriefSaveTimer = null;
    var powerBriefSaving = false;
    var powerBriefPending = false;
    var analysisTimer = null;
    var analysisRequestId = 0;

    /* ─── DOM References ─── */
    var $ = function (sel) { return document.querySelector(sel); };
    var $$ = function (sel) { return document.querySelectorAll(sel); };

    /* ─── Sort State ─── */
    var currentSort = 'name'; // 'name' | 'mv'

    /* ─── Tag State ─── */
    var tagCatalog = [];       // [{name, color}, ...] loaded from server
    var currentGroupBy = 'type'; // 'type' | 'tag' | 'type-mv' | 'type-color'

    /* Tag color palette for custom tags (cycles through 12 colors) */
    var TAG_COLORS = [
        '#4caf50', '#f44336', '#2196f3', '#9c27b0', '#ff9800', '#009688',
        '#795548', '#ffc107', '#e91e63', '#00bcd4', '#8bc34a', '#ff5722'
    ];

    /* ── Tag Catalog Management ─── */
    function loadTagCatalog(callback) {
        fetch('/api/tags/list')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                tagCatalog = (data.tags || []).slice();
                showTagUI(tagCatalog.length > 0);
                if (callback) callback();
            })
            .catch(function () {
                // Offline fallback
                if (callback) callback();
            });
    }

    function saveTagCatalog() {
        fetch('/api/tags/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ tags: tagCatalog }),
        }).catch(function () { /* ignore */ });
    }

    function addCustomTag(name) {
        // Pick a color — cycle through palette, avoiding already-used colors
        var usedColors = {};
        tagCatalog.forEach(function (t) { usedColors[t.color] = true; });
        var color = TAG_COLORS[0];
        for (var i = 0; i < TAG_COLORS.length; i++) {
            if (!usedColors[TAG_COLORS[i]]) { color = TAG_COLORS[i]; break; }
        }
        tagCatalog.push({ name: name, color: color });
        saveTagCatalog();
    }

    function findTagByName(name) {
        for (var i = 0; i < tagCatalog.length; i++) {
            if (tagCatalog[i].name === name) return tagCatalog[i];
        }
        return null;
    }

    function showTagUI(show) {
        // Grouping is always available (Type / Mana Value / Color); only the
        // Tag group option depends on a tag catalog. The filter bar hides
        // itself when the deck has no tagged cards.
        var tagOption = document.querySelector('#deck-group-select option[value="tag"]');
        if (tagOption) tagOption.disabled = !show;
        if (!show && currentGroupBy === 'tag') {
            currentGroupBy = 'type';
            var sel = $('#deck-group-select');
            if (sel) sel.value = 'type';
        }
    }

    /* ── Tag Popover ─── */
    var activePopoverCard = null;

    function openTagPopover(uuid, event) {
        var card = deck.cards.find(function (c) { return c.uuid === uuid; });
        if (!card) return;
        hideTagHoverPreview();
        closeTagPopover();

        activePopoverCard = uuid;

        var popover = document.createElement('div');
        popover.className = 'tag-popover';
        popover.id = 'tag-popover';

        // Card name header
        var html = '<div class="tag-popover-header">' + escapeHtml(card.name) + '</div>';
        html += '<div class="tag-popover-list">';

        tagCatalog.forEach(function (tag) {
            var checked = (card.tags || []).indexOf(tag.name) !== -1 ? ' checked' : '';
            html += '<label class="tag-option">' +
                '<input type="checkbox" class="tag-cb" data-tag="' + escapeAttr(tag.name) + '"' + checked + '>' +
                '<span class="tag-option-dot" style="background:' + safeColor(tag.color) + '"></span>' +
                '<span class="tag-option-name">' + escapeHtml(tag.name) + '</span>' +
            '</label>';
        });

        html += '</div>';
        // Add new tag input
        html += '<div class="tag-popover-add">' +
            '<input type="text" class="tag-popover-input" placeholder="New tag…" maxlength="24">' +
            '<button class="tag-popover-add-btn">+</button>' +
        '</div>';

        popover.innerHTML = html;
        document.body.appendChild(popover);

        // Position near the trigger element
        var btn = event.target.closest('.card-tag-btn');
        if (btn) {
            var rect = btn.getBoundingClientRect();
            popover.style.position = 'fixed';
            popover.style.top = (rect.bottom + 4) + 'px';
            popover.style.left = Math.min(rect.left, window.innerWidth - 250) + 'px';
        }

        // Checkbox change handler
        popover.querySelectorAll('.tag-cb').forEach(function (cb) {
            cb.addEventListener('change', function () {
                var tagName = this.dataset.tag;
                if (this.checked) {
                    if (card.tags.indexOf(tagName) === -1) card.tags.push(tagName);
                } else {
                    var idx = card.tags.indexOf(tagName);
                    if (idx !== -1) card.tags.splice(idx, 1);
                }
                renderTagFilterBar();
                renderSections();
                saveCurrentDeck();
            });
        });

        // Add new tag
        var addInput = popover.querySelector('.tag-popover-input');
        var addBtn = popover.querySelector('.tag-popover-add-btn');

        function submitNewTag() {
            var name = addInput.value.trim();
            if (!name) return;
            // Check for duplicates
            if (findTagByName(name)) {
                addInput.value = '';
                return;
            }
            addCustomTag(name);
            // Re-open popover with updated catalog
            var idx = card.tags.indexOf(name);
            if (idx === -1) card.tags.push(name);
            openTagPopover(uuid, event);
            renderTagFilterBar();
            renderSections();
            saveCurrentDeck();
        }

        addBtn.addEventListener('click', submitNewTag);
        addInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); submitNewTag(); }
        });

        // Close on outside click
        setTimeout(function () {
            document.addEventListener('click', closeTagPopoverOnOutside);
        }, 0);
    }

    function closeTagPopoverOnOutside(e) {
        var popover = document.getElementById('tag-popover');
        if (!popover) return;
        if (!popover.contains(e.target) && !e.target.closest('.card-tag-btn')) {
            closeTagPopover();
        }
    }

    function closeTagPopover() {
        var popover = document.getElementById('tag-popover');
        if (popover) popover.remove();
        activePopoverCard = null;
        document.removeEventListener('click', closeTagPopoverOnOutside);
    }

    /* ── Tag Hover Preview ─── */
    function _ensureTagHoverPreview() {
        var preview = document.getElementById('tag-hover-preview');
        if (!preview) {
            preview = document.createElement('div');
            preview.id = 'tag-hover-preview';
            preview.className = 'tag-hover-preview';
            preview.hidden = true;
            document.body.appendChild(preview);
        }
        return preview;
    }

    function showTagHoverPreview(btn) {
        var peek = btn.querySelector('.card-tag-summary-peek');
        if (!peek) return;

        var preview = _ensureTagHoverPreview();
        if (preview._tagBtn === btn && !preview.hidden) return;

        preview.innerHTML = peek.innerHTML;
        preview.hidden = false;
        preview.style.visibility = 'hidden';
        preview.style.left = '0px';
        preview.style.top = '0px';

        var rect = btn.getBoundingClientRect();
        var left = Math.max(8, Math.min(rect.left, window.innerWidth - preview.offsetWidth - 8));
        var top = rect.top - preview.offsetHeight - 8;
        if (top < 8) top = rect.bottom + 8;
        preview.style.left = left + 'px';
        preview.style.top = top + 'px';
        preview.style.visibility = 'visible';
        preview._tagBtn = btn;
    }

    function hideTagHoverPreview() {
        var preview = document.getElementById('tag-hover-preview');
        if (!preview) return;
        preview.hidden = true;
        preview._tagBtn = null;
    }

    function initTagHoverPreview() {
        document.addEventListener('pointerover', function (e) {
            var btn = e.target.closest ? e.target.closest('.card-tag-btn.has-tags') : null;
            if (btn) showTagHoverPreview(btn);
        });
        document.addEventListener('pointerout', function (e) {
            var btn = e.target.closest ? e.target.closest('.card-tag-btn.has-tags') : null;
            if (!btn) return;
            if (e.relatedTarget && btn.contains(e.relatedTarget)) return;
            hideTagHoverPreview();
        });
        document.addEventListener('focusin', function (e) {
            var btn = e.target.closest ? e.target.closest('.card-tag-btn.has-tags') : null;
            if (btn) showTagHoverPreview(btn);
        });
        document.addEventListener('focusout', function (e) {
            var btn = e.target.closest ? e.target.closest('.card-tag-btn.has-tags') : null;
            if (!btn) return;
            if (e.relatedTarget && btn.contains(e.relatedTarget)) return;
            hideTagHoverPreview();
        });
        window.addEventListener('scroll', hideTagHoverPreview, true);
    }

    /* ── Power Profile ── */
    var POWER_WIN_PLANS = [
        ['combat', 'Combat'], ['commander_damage', 'Commander damage'],
        ['combo', 'Combo'], ['drain', 'Drain'], ['mill', 'Mill'],
        ['alt_win', 'Alternate win'], ['other', 'Other']
    ];
    var POWER_COMMANDER_ROLES = [
        ['engine', 'Engine / repeatable value'],
        ['enabler', 'Enabler / synergy payoff'],
        ['combo', 'Combo piece'],
        ['wincon', 'Win condition'],
        ['support', 'Support / utility'],
        ['none', 'Not central to the plan']
    ];
    var POWER_FIELD_WHY = {
        win_plans: 'The speed axis needs to know what "online" means for this deck.',
        commander_role: 'Resilience cannot tell whether losing the commander is fatal without this.',
        archetype: 'Labels the deck for cohort comparison; current references are bracket-level placeholders.',
        plan_cards: 'List the engine/payoff cards that make the plan work, not only the final finishers.'
    };
    var POWER_REQUIRED = { win_plans: true, commander_role: true, archetype: true };

    function ensureBrief() {
        if (!deck.deckBrief || typeof deck.deckBrief !== 'object') {
            deck.deckBrief = {
                version: 1,
                archetype: '',
                themes: [],
                win_plans: [],
                commander_role: '',
                plan_cards: [],
                constraints: {},
                must_keep: [],
                avoid: [],
                notes: deck.reviewNotes || ''
            };
        }
        return deck.deckBrief;
    }

    function goldfishSignatureMatches(saved, current) {
        if (!saved || !current) return false;
        if (saved === current) return true;
        // Older signatures appended the commander role. The role changes the
        // profile interpretation, not the simulation, so accept that suffix.
        return saved.indexOf(current + '|') === 0;
    }

    function goldfishIsFresh() {
        return !!(deck.goldfish && deck.goldfish.result &&
            goldfishSignatureMatches(
                deck.goldfish.signature,
                powerSimSignature(deck, ensureBrief())
            ));
    }

    function powerIntentStatusMap() {
        var map = {};
        var intent = deckPowerProfile && deckPowerProfile.intent;
        (intent && intent.fields || []).forEach(function (field) {
            map[field.key] = field;
        });
        return map;
    }

    function powerIntentHasValue(brief, key) {
        if (key === 'win_plans') return (brief.win_plans || []).length > 0;
        if (key === 'plan_cards') return (brief.plan_cards || []).length > 0;
        return !!String(brief[key] || '').trim();
    }

    function powerIntentHtml() {
        var brief = ensureBrief();
        var status = powerIntentStatusMap();
        function hasValue(key) {
            return powerIntentHasValue(brief, key);
        }
        function fieldClass(key) {
            var field = status[key];
            if (field) {
                if (field.status === 'missing') return ' missing';
                if (field.status === 'ok') return ' ok';
                return '';
            }
            if (POWER_REQUIRED[key]) return hasValue(key) ? ' ok' : ' missing';
            return '';
        }
        function why(key) {
            return (status[key] && status[key].why) || POWER_FIELD_WHY[key] || '';
        }
        function required(key) {
            var isRequired = status[key] ? status[key].required : !!POWER_REQUIRED[key];
            return isRequired ? '<span class="power-field-req">required</span>' : '';
        }
        var plans = Array.isArray(brief.win_plans) ? brief.win_plans : [];
        var planHtml = POWER_WIN_PLANS.map(function (plan) {
            return '<label><input type="checkbox" data-power-plan="' + plan[0] + '"' +
                (plans.indexOf(plan[0]) !== -1 ? ' checked' : '') + '> ' + plan[1] + '</label>';
        }).join('');
        var roleOptions = '<option value="">Choose…</option>' +
            POWER_COMMANDER_ROLES.map(function (role) {
                return '<option value="' + role[0] + '"' +
                    (brief.commander_role === role[0] ? ' selected' : '') + '>' +
                    role[1] + '</option>';
            }).join('');

        return '' +
            '<div class="power-field' + fieldClass('archetype') + '" data-power-key="archetype">' +
                '<div class="power-field-label"><span>Archetype</span>' + required('archetype') + '</div>' +
                '<input type="text" id="power-archetype" maxlength="80" ' +
                    'placeholder="e.g. aristocrats, control, combo" value="' +
                    escapeAttr(brief.archetype || '') + '">' +
                '<p class="power-why">' + escapeHtml(why('archetype')) + '</p>' +
            '</div>' +
            '<div class="power-field' + fieldClass('win_plans') + '" data-power-key="win_plans">' +
                '<div class="power-field-label"><span>Win plan</span>' + required('win_plans') + '</div>' +
                '<div class="power-plans">' + planHtml + '</div>' +
                '<p class="power-why">' + escapeHtml(why('win_plans')) + '</p>' +
            '</div>' +
            '<div class="power-field' + fieldClass('commander_role') + '" data-power-key="commander_role">' +
                '<div class="power-field-label"><span>Commander role</span>' + required('commander_role') + '</div>' +
                '<select id="power-commander-role">' + roleOptions + '</select>' +
                '<p class="power-why">' + escapeHtml(why('commander_role')) + '</p>' +
            '</div>' +
            '<div class="power-field' + fieldClass('plan_cards') + '" data-power-key="plan_cards">' +
                '<div class="power-field-label"><span>Key plan cards</span>' + required('plan_cards') + '</div>' +
                '<ul id="power-plan-list" class="power-plan-list"></ul>' +
                '<div class="power-plan-input-wrap">' +
                    '<input type="text" id="power-plan-cards" maxlength="120" ' +
                        'placeholder="Search for a card…" autocomplete="off">' +
                    '<ul id="power-plan-autocomplete" class="autocomplete-list" hidden></ul>' +
                '</div>' +
                '<p class="power-why">' + escapeHtml(why('plan_cards')) + '</p>' +
            '</div>';
    }

    function powerPlanListHtml(cards) {
        if (!cards.length) {
            return '<li class="power-plan-empty">No key cards added yet.</li>';
        }
        return cards.map(function (name) {
            return '<li class="power-plan-chip">' +
                '<span>' + escapeHtml(name) + '</span>' +
                '<button type="button" class="power-plan-remove" ' +
                    'data-power-remove-card="' + escapeAttr(name) + '" ' +
                    'title="Remove ' + escapeAttr(name) + '">×</button>' +
            '</li>';
        }).join('');
    }

    function renderPowerPlanList() {
        var list = $('#power-plan-list');
        if (!list) return;
        list.innerHTML = powerPlanListHtml(ensureBrief().plan_cards || []);
    }

    function powerPlanAdd(cards, name) {
        var trimmed = String(name || '').trim();
        if (!trimmed) return cards.slice();
        var exists = false;
        cards.forEach(function (card) {
            if (String(card).toLowerCase() === trimmed.toLowerCase()) exists = true;
        });
        return exists ? cards.slice() : cards.concat([trimmed]);
    }

    function addPowerPlanCard(name) {
        var brief = ensureBrief();
        var current = brief.plan_cards || [];
        var next = powerPlanAdd(current, name);
        if (next.length === current.length) return false;
        brief.plan_cards = next;
        renderPowerPlanList();
        updatePowerIntentStatus();
        scheduleDeckAnalysis();
        schedulePowerBriefSave();
        return true;
    }

    function removePowerPlanCard(name) {
        var brief = ensureBrief();
        var target = String(name || '').toLowerCase();
        brief.plan_cards = (brief.plan_cards || []).filter(function (card) {
            return String(card).toLowerCase() !== target;
        });
        renderPowerPlanList();
        updatePowerIntentStatus();
        scheduleDeckAnalysis();
        schedulePowerBriefSave();
    }

    function initPowerPlanPicker() {
        var input = $('#power-plan-cards');
        var chips = $('#power-plan-list');
        if (!input) return;
        renderPowerPlanList();
        initToolAutocomplete('power-plan-cards', 'power-plan-autocomplete', {
            onSelect: function (card) {
                addPowerPlanCard(card.name);
                input.value = '';
                input.focus();
            }
        });
        input.addEventListener('keydown', function (e) {
            if (e.key !== 'Enter') return;
            // Let the autocomplete's own Enter handler select first; only add
            // free text when the input still has a value after that.
            setTimeout(function () {
                var text = input.value.trim();
                if (text) {
                    addPowerPlanCard(text);
                    input.value = '';
                }
            }, 0);
        });
        if (chips) {
            chips.addEventListener('click', function (e) {
                var button = e.target && e.target.closest
                    ? e.target.closest('[data-power-remove-card]') : null;
                if (!button) return;
                removePowerPlanCard(button.getAttribute('data-power-remove-card'));
            });
        }
    }

    function renderPowerIntent(force) {
        var panel = $('#power-intent');
        if (!panel) return;
        if (!force && panel.getAttribute('data-rendered') === '1') return;
        panel.innerHTML = powerIntentHtml();
        panel.setAttribute('data-rendered', '1');
        initPowerPlanPicker();
    }

    function readPowerIntent() {
        var brief = ensureBrief();
        var archetype = $('#power-archetype');
        if (archetype) brief.archetype = archetype.value.trim();
        var role = $('#power-commander-role');
        if (role) brief.commander_role = role.value;
        var plans = [];
        $$('#power-intent input[data-power-plan]').forEach(function (input) {
            if (input.checked) plans.push(input.getAttribute('data-power-plan'));
        });
        brief.win_plans = plans;
        brief.version = 1;
        return brief;
    }

    function updatePowerIntentStatus() {
        var status = powerIntentStatusMap();
        var brief = ensureBrief();
        $$('#power-intent .power-field').forEach(function (field) {
            var key = field.getAttribute('data-power-key');
            var info = status[key];
            field.classList.remove('missing', 'ok');
            if (info) {
                if (info.status === 'missing') field.classList.add('missing');
                else if (info.status === 'ok') field.classList.add('ok');
                return;
            }
            if (POWER_REQUIRED[key]) {
                field.classList.add(powerIntentHasValue(brief, key) ? 'ok' : 'missing');
            }
        });
        var readiness = $('#power-readiness');
        if (!readiness) return;
        var intent = deckPowerProfile && deckPowerProfile.intent;
        if (!intent) {
            var answered = 0;
            var missingRequired = [];
            if (powerIntentHasValue(brief, 'win_plans')) answered++;
            else missingRequired.push('win plan');
            if (powerIntentHasValue(brief, 'commander_role')) answered++;
            else missingRequired.push('commander role');
            if (powerIntentHasValue(brief, 'archetype')) answered++;
            else missingRequired.push('archetype');
            var readinessText = 'Intent ' + answered + ' / 3 required fields answered.';
            if (missingRequired.length) {
                readinessText += ' Missing: ' + missingRequired.join(', ') +
                    '. Dependent axes stay blank until answered.';
            } else {
                readinessText += ' Intent complete. Add cards to build the profile.';
            }
            readiness.textContent = readinessText;
            return;
        }
        var missing = (intent.missing || []).map(function (key) {
            var field = status[key];
            return field ? field.label : key;
        });
        var text = 'Intent ' + intent.requiredAnswered + ' / ' + intent.requiredTotal + ' required fields answered.';
        if (missing.length) {
            text += ' Missing: ' + missing.join(', ') + '. Dependent axes stay blank until answered.';
        } else {
            text += ' Intent complete.';
        }
        var profile = deckPowerProfile;
        if (profile && profile.readiness) {
            text += profile.readiness.simulationRan
                ? ' Goldfish included.'
                : ' Goldfish not run yet; speed is unmeasured.';
        }
        readiness.textContent = text;
    }

    function powerFormatValue(value) {
        if (value === null || value === undefined) return '—';
        return Math.round(value * 100) + '%';
    }

    function powerSourceBadge(axis) {
        var source = axis.source || axis.status || 'measured';
        var label = source === 'needs_input' ? 'needs input'
            : source === 'needs_sim' ? 'needs goldfish'
            : source;
        return '<span class="power-source ' + escapeAttr(source) + '">' + escapeHtml(label) + '</span>';
    }

    function powerRadarSvg(axes) {
        var width = 420;
        var height = 380;
        var cx = width / 2;
        var cy = height / 2;
        var radius = 110;
        var count = axes.length || 1;
        function point(index, value) {
            var angle = -Math.PI / 2 + index * (2 * Math.PI / count);
            return [
                cx + Math.cos(angle) * radius * value,
                cy + Math.sin(angle) * radius * value
            ];
        }
        function polygon(getValue, color) {
            var points = [];
            axes.forEach(function (axis, index) {
                var value = getValue(axis);
                var p = point(index, value === null || value === undefined ? 0 : value);
                points.push(p[0].toFixed(1) + ',' + p[1].toFixed(1));
            });
            return '<polygon points="' + points.join(' ') + '" fill="' + color +
                '" fill-opacity="0.18" stroke="' + color + '" stroke-width="1.5"/>';
        }
        var rings = '';
        [0.25, 0.5, 0.75, 1].forEach(function (value) {
            var points = [];
            for (var i = 0; i < count; i++) {
                var p = point(i, value);
                points.push(p[0].toFixed(1) + ',' + p[1].toFixed(1));
            }
            rings += '<polygon points="' + points.join(' ') +
                '" fill="none" stroke="#30363d" stroke-width="1"/>';
        });
        var spokes = '';
        var labels = '';
        axes.forEach(function (axis, index) {
            var outer = point(index, 1);
            spokes += '<line x1="' + cx + '" y1="' + cy + '" x2="' + outer[0].toFixed(1) +
                '" y2="' + outer[1].toFixed(1) + '" stroke="#30363d" stroke-width="1"/>';
            var labelPoint = point(index, 1.22);
            var anchor = Math.abs(labelPoint[0] - cx) < 8 ? 'middle'
                : (labelPoint[0] > cx ? 'start' : 'end');
            var value = axis.value === null || axis.value === undefined
                ? '—' : Math.round(axis.value * 100) + '%';
            labels += '<text x="' + labelPoint[0].toFixed(1) + '" y="' + labelPoint[1].toFixed(1) +
                '" text-anchor="' + anchor + '" fill="#c9d1d9" font-size="10">' +
                escapeHtml(axis.label) + '</text>' +
                '<text x="' + labelPoint[0].toFixed(1) + '" y="' + (labelPoint[1] + 12).toFixed(1) +
                '" text-anchor="' + anchor + '" fill="#8b949e" font-size="9">' + value + '</text>';
        });
        return '<svg viewBox="0 0 ' + width + ' ' + height + '" width="' + width +
            '" height="' + height + '" role="img" aria-label="Power profile radar">' +
            rings + spokes +
            polygon(function (axis) { return axis.value; }, '#58a6ff') +
            labels + '</svg>';
    }

    function renderPowerPanel() {
        if (!$('#power-intent')) return;
        var doctorLink = $('#power-doctor-link');
        if (doctorLink) {
            doctorLink.href = '/deck-review' + (deck.name ? '?deck=' + encodeURIComponent(deck.name) : '');
        }
        renderPowerIntent(false);
        updatePowerIntentStatus();
        var radar = $('#power-radar');
        var axesEl = $('#power-axes');
        var caveats = $('#power-caveats');
        var profile = deckPowerProfile;
        if (!profile) {
            if (radar) radar.innerHTML = '';
            if (axesEl) axesEl.innerHTML = '';
            if (caveats) caveats.innerHTML = '';
            return;
        }
        if (radar) radar.innerHTML = powerRadarSvg(profile.axes || []);
        var simEl = $('#power-sim');
        if (simEl) {
            var sim = profile.sim;
            var savedGoldfish = deck.goldfish;
            if (!sim) {
                if (savedGoldfish && savedGoldfish.result) {
                    simEl.innerHTML = goldfishIsFresh()
                        ? 'Saved goldfish loaded; refreshing the profile…'
                        : 'Saved goldfish is stale after deck or plan-card edits. Run again to replace it.';
                } else {
                    simEl.innerHTML = 'Goldfish not run. Run it to measure commander castability and color screw.';
                }
            } else {
                var bits = [];
                if (sim.commanderMedianTurn !== null && sim.commanderMedianTurn !== undefined) {
                    bits.push('commander castable ~T' + sim.commanderMedianTurn);
                }
                if (sim.commanderCastableBy4 !== null && sim.commanderCastableBy4 !== undefined) {
                    bits.push(Math.round(sim.commanderCastableBy4 * 100) + '% by T4');
                }
                if (sim.commanderColorScrewRate !== null && sim.commanderColorScrewRate !== undefined) {
                    bits.push('color-blocked ' + Math.round(sim.commanderColorScrewRate * 100) + '%');
                }
                if (sim.planMedianTurn !== null && sim.planMedianTurn !== undefined) {
                    bits.push('plan online ~T' + sim.planMedianTurn);
                }
                if (sim.keepRate !== null && sim.keepRate !== undefined) {
                    bits.push('keep ' + Math.round(sim.keepRate * 100) + '%');
                }
                if (savedGoldfish && savedGoldfish.updatedAt) {
                    bits.push('saved ' + handSimDateTime(savedGoldfish.updatedAt));
                }
                simEl.innerHTML = '<strong>Goldfish:</strong> ' + escapeHtml(bits.join(' · '));
            }
        }
        if (axesEl) {
            var html = '<table class="power-axes"><thead><tr><th>Axis</th><th>Score</th>' +
                '<th>Source</th></tr></thead><tbody>';
            (profile.axes || []).forEach(function (axis) {
                html += '<tr><td><div class="power-axis-label" title="' +
                    escapeAttr(axis.description || '') + '">' + escapeHtml(axis.label) +
                    '</div><div class="power-axis-note">' + escapeHtml(axis.note || axis.description || '') +
                    '</div></td><td>' + powerFormatValue(axis.value) + '</td><td>' +
                    powerSourceBadge(axis) + '</td></tr>';
            });
            html += '</tbody></table>';
            axesEl.innerHTML = html;
        }
        var commentaryEl = $('#power-commentary');
        if (commentaryEl) {
            var commentary = profile.commentary || [];
            if (!commentary.length) {
                commentaryEl.innerHTML = '';
            } else {
                commentaryEl.innerHTML = '<h3>Why these scores?</h3><ul>' +
                    commentary.map(function (item) {
                        return '<li><strong>' + escapeHtml(item.label) + ':</strong> ' +
                            escapeHtml(item.text) + '</li>';
                    }).join('') + '</ul>';
            }
        }
        if (caveats) {
            caveats.innerHTML = (profile.caveats || []).map(function (line) {
                return '<li>' + escapeHtml(line) + '</li>';
            }).join('');
        }
    }

    function setPowerStatus(message, kind) {
        var el = $('#power-status');
        if (!el) return;
        el.textContent = message || '';
        el.className = 'power-status' + (kind ? ' ' + kind : '');
    }

    function runPowerProfile() {
        if (powerRunInProgress) return;
        if (!deck.cards || !deck.cards.length) {
            setPowerStatus('Add cards before running the goldfish.', 'error');
            return;
        }
        powerRunInProgress = true;
        var runBtn = $('#power-run');
        if (runBtn) runBtn.disabled = true;
        setPowerStatus('Running goldfish…');
        var brief = readPowerIntent();
        var sim = null;
        try {
            sim = simulateTurns(deck, {
                simulations: 2000,
                turns: 8,
                minLands: 2,
                maxMulligans: 1,
                freeMulligan: true,
                drawFirstTurn: true,
                planCards: brief.plan_cards || [],
                commanderRole: brief.commander_role || ''
            });
        } catch (err) {
            sim = { error: 'Simulation failed.' };
        }
        if (!sim || sim.error) {
            powerRunFinished((sim && sim.error) || 'Simulation failed.', 'error');
            return;
        }
        var signature = powerSimSignature(deck, brief);
        deck.goldfish = { signature: signature, result: sim, updatedAt: '' };
        deckPowerSim = sim;
        setPowerStatus('Running analysis…');
        saveGoldfish(sim, signature);
        runDeckAnalysis(sim);
        setTimeout(function () {
            if (powerRunInProgress) {
                powerRunFinished('Analysis is taking too long; try again.', 'error');
            }
        }, 8000);
    }

    function saveGoldfish(sim, signature) {
        if (!deck.name) {
            setPowerStatus('Name the deck to save the goldfish.', 'error');
            return;
        }
        if (!deck._savedName) {
            // The deck file does not exist yet. Let the normal autosave create
            // it, then retry the goldfish write.
            saveCurrentDeck();
            setTimeout(function () {
                if (deck._savedName) saveGoldfish(sim, signature);
            }, 1300);
            return;
        }
        fetch('/api/deck/goldfish', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name: deck.name,
                goldfish: { signature: signature, result: sim }
            })
        })
        .then(function (r) {
            return r.json().then(function (data) {
                return { status: r.status, data: data };
            });
        })
        .then(function (res) {
            if (res.status === 404) {
                saveCurrentDeck();
                setTimeout(function () {
                    if (deck._savedName) saveGoldfish(sim, signature);
                }, 1300);
                return;
            }
            if (!res.data || !res.data.success) {
                setPowerStatus(
                    (res.data && res.data.error) || 'Could not save goldfish.',
                    'error'
                );
                return;
            }
            deck.goldfish = res.data.goldfish;
            renderPowerPanel();
        })
        .catch(function () {
            setPowerStatus('Could not save goldfish (network).', 'error');
        });
    }

    function powerRunFinished(message, kind) {
        powerRunInProgress = false;
        var runBtn = $('#power-run');
        if (runBtn) runBtn.disabled = false;
        if (message) setPowerStatus(message, kind);
    }

    function powerIntentChanged(e) {
        // The plan-card picker adds/removes its own entries and fires analysis
        // explicitly; typing in its search box must not rewrite the list.
        if (e && e.target && e.target.id === 'power-plan-cards') return;
        readPowerIntent();
        scheduleDeckAnalysis();
        schedulePowerBriefSave();
        updatePowerIntentStatus();
    }

    function powerBriefPayload() {
        return {
            name: deck.name,
            brief: ensureBrief(),
            baseBriefUpdatedAt: deck.reviewNotesUpdatedAt || ''
        };
    }

    function schedulePowerBriefSave() {
        if (powerBriefSaveTimer) clearTimeout(powerBriefSaveTimer);
        powerBriefSaveTimer = setTimeout(function () {
            powerBriefSaveTimer = null;
            savePowerBrief();
        }, 600);
    }

    function savePowerBrief() {
        if (!deck.name) {
            setPowerStatus('Name the deck to save intent.', 'error');
            return;
        }
        if (!deck._savedName) {
            // The deck file does not exist yet. Let the normal deck autosave
            // create it, then retry the brief write.
            saveCurrentDeck();
            setPowerStatus('Saving deck, then intent…');
            setTimeout(function () {
                if (deck._savedName) savePowerBrief();
            }, 1300);
            return;
        }
        if (powerBriefSaving) {
            powerBriefPending = true;
            return;
        }
        powerBriefSaving = true;
        fetch('/api/deck/brief', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(powerBriefPayload())
        })
        .then(function (r) {
            return r.json().then(function (data) {
                return { status: r.status, data: data };
            });
        })
        .then(function (res) {
            powerBriefSaving = false;
            if (res.status === 404) {
                saveCurrentDeck();
                setTimeout(function () {
                    if (deck._savedName) savePowerBrief();
                }, 1300);
                return;
            }
            if (res.status === 409) {
                setPowerStatus('Intent changed elsewhere. Reload the deck to merge.', 'error');
                return;
            }
            if (!res.data || !res.data.success) {
                setPowerStatus((res.data && res.data.error) || 'Could not save intent.', 'error');
                return;
            }
            deck.reviewNotesUpdatedAt = res.data.briefUpdatedAt || '';
            setPowerStatus('Intent saved.', 'ok');
            if (powerBriefPending) {
                powerBriefPending = false;
                savePowerBrief();
            }
        })
        .catch(function () {
            powerBriefSaving = false;
            setPowerStatus('Could not save intent (network).', 'error');
            if (powerBriefPending) {
                powerBriefPending = false;
                savePowerBrief();
            }
        });
    }

    function flushPowerBrief() {
        if (!deck.name || !deck._savedName) return;
        if (!powerBriefSaveTimer && !powerBriefPending && !powerBriefSaving) return;
        if (powerBriefSaveTimer) {
            clearTimeout(powerBriefSaveTimer);
            powerBriefSaveTimer = null;
        }
        try {
            navigator.sendBeacon(
                '/api/deck/brief',
                new Blob([JSON.stringify(powerBriefPayload())], { type: 'application/json' })
            );
        } catch (e) { /* ignore */ }
    }

    function initPowerPanel() {
        var intent = $('#power-intent');
        if (intent) {
            intent.addEventListener('input', powerIntentChanged);
            intent.addEventListener('change', powerIntentChanged);
        }
        var run = $('#power-run');
        if (run) run.addEventListener('click', runPowerProfile);
        window.addEventListener('beforeunload', flushPowerBrief);
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'hidden') flushPowerBrief();
        });
    }

    /* ── Pricing ── */
    var priceCache = {};      // { scryfallId: { usd: "0.50", ... } }
    var pricesLoaded = false;
    var globalPricingStore = 'usd';

    function getDeckPricingStore() {
        return deck.pricingStore || globalPricingStore || 'usd';
    }

    function getCardPrice(card) {
        if (!card || !card.scryfallId) return null;
        var prices = priceCache[card.scryfallId];
        if (!prices) return null;
        var store = getDeckPricingStore();
        var val = prices[store];
        if (val === null || val === undefined) return null;
        return parseFloat(val);
    }

    function formatPrice(price) {
        if (price === null || price === undefined) return '--';
        return '$' + price.toFixed(2);
    }

    function fetchPrices(onComplete) {
        // Collect unique scryfallIds
        var ids = [];
        function collect(card) {
            if (card && card.scryfallId && ids.indexOf(card.scryfallId) === -1) {
                ids.push(card.scryfallId);
            }
        }
        if (deck.commander) collect(deck.commander);
        deck.cards.forEach(collect);
        if (deck.sections) {
            Object.keys(deck.sections).forEach(function (k) {
                (deck.sections[k] || []).forEach(collect);
            });
        }

        if (ids.length === 0) {
            pricesLoaded = true;
            if (onComplete) onComplete();
            return;
        }

        _setRefreshBtnLoading(true);

        // The API caps a request at 200 IDs. Split larger decks/sections into
        // batches instead of letting a 400 silently leave every price empty.
        var BATCH_SIZE = 50;
        var chain = Promise.resolve();
        for (var start = 0; start < ids.length; start += BATCH_SIZE) {
            (function (batch) {
                chain = chain.then(function () {
                    return fetch('/api/pricing/fetch', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ scryfallIds: batch }),
                    })
                    .then(function (r) { return r.json(); })
                    .then(function (data) {
                        if (data.success && data.prices) {
                            Object.keys(data.prices).forEach(function (id) {
                                priceCache[id] = data.prices[id];
                            });
                        }
                    })
                    .catch(function () { /* try the remaining batches */ });
                });
            })(ids.slice(start, start + BATCH_SIZE));
        }

        chain.then(function () {
            pricesLoaded = true;
            _setRefreshBtnLoading(false);
            if (onComplete) onComplete();
        });
    }

    function _setRefreshBtnLoading(loading) {
        var btn = $('#deck-refresh-prices-btn');
        if (!btn) return;
        btn.disabled = loading;
        btn.textContent = loading ? 'Pricing…' : '💲 Refresh';
    }

    function computeDeckCost() {
        var total = 0;
        var hasAnyPrice = false;
        var hasMissingPrice = false;

        function sumCards(cards, sectionName) {
            if (!cards) return;
            cards.forEach(function (c) {
                var p = getCardPrice(c);
                if (p !== null) {
                    total += p * (c.quantity || 1);
                    hasAnyPrice = true;
                } else {
                    hasMissingPrice = true;
                }
            });
        }

        // Main deck — always check include via checkbox
        var pSections = deck.pricingSections || {};
        var includeMain = pSections['main'] !== false; // default true
        if (includeMain) {
            if (deck.commander) {
                var cp = getCardPrice(deck.commander);
                if (cp !== null) { total += cp; hasAnyPrice = true; }
                else { hasMissingPrice = true; }
            }
            sumCards(deck.cards, 'main');
        }

        // Custom sections
        if (deck.sections) {
            Object.keys(deck.sections).forEach(function (key) {
                var include = pSections[key] !== false; // default true
                if (include) {
                    sumCards(deck.sections[key] || [], key);
                }
            });
        }

        return {
            total: total,
            hasAnyPrice: hasAnyPrice,
            hasMissingPrice: hasMissingPrice,
            prefix: hasMissingPrice ? '≥ ' : '',
        };
    }

    function renderDeckCost() {
        var bar = $('#deck-cost-bar');
        var costEl = $('#deck-total-cost');
        if (!bar || !costEl) return;

        bar.style.display = ''; // always show the bar

        if (!pricesLoaded) {
            costEl.textContent = 'Pricing…';
            return;
        }

        var cost = computeDeckCost();
        if (cost.hasAnyPrice) {
            costEl.textContent = cost.prefix + formatPrice(cost.total);
        } else {
            costEl.textContent = '--';
        }
    }

    function initRefreshPricesButton() {
        var btn = $('#deck-refresh-prices-btn');
        if (!btn) return;
        btn.addEventListener('click', function () {
            // Clear cache to force re-fetch
            priceCache = {};
            pricesLoaded = false;
            fetchPrices(function () {
                renderAll();
                showToast('Prices refreshed.');
            });
        });
    }

    function initPricingStoreSelect() {
        var sel = $('#deck-pricing-store');
        if (!sel) return;
        // Set initial value from deck
        sel.value = deck.pricingStore || '';
        sel.addEventListener('change', function () {
            deck.pricingStore = this.value || null;
            saveCurrentDeck();
            renderAll();
            renderDeckCost();
        });
    }

    function initSectionIncludeCheckboxes() {
        var mainCb = $('#deck-include-main-cb');
        var mainLabel = $('#deck-include-main-label');
        if (mainCb && mainLabel) {
            var pSections = deck.pricingSections || {};
            mainCb.checked = pSections['main'] !== false;
            mainCb.addEventListener('change', function () {
                if (!deck.pricingSections) deck.pricingSections = {};
                deck.pricingSections['main'] = this.checked;
                saveCurrentDeck();
                renderDeckCost();
            });
        }
    }

    function updatePricingStoreSelect() {
        var sel = $('#deck-pricing-store');
        if (sel) {
            sel.value = deck.pricingStore || '';
        }
    }

    function updateSectionIncludeCheckboxes() {
        var mainCb = $('#deck-include-main-cb');
        var mainLabel = $('#deck-include-main-label');
        var pSections = deck.pricingSections || {};
        if (mainCb && mainLabel) {
            mainCb.checked = pSections['main'] !== false;
            mainLabel.style.display = pricesLoaded ? '' : 'none';
        }
    }

    /* ── Tag Legend / Filter Bar ─── */
    function renderTagFilterBar() {
        // One merged legend + filter row. Each chip shows the tag's color,
        // name and count, and toggles a filter. Preserve active filters across
        // rebuilds; renderAll calls this so counts stay fresh.
        var el = $('#tag-filter-bar');
        if (!el) return;

        var activeTags = {};
        el.querySelectorAll('.tag-filter-chip.active').forEach(function (chip) {
            activeTags[chip.dataset.tag] = true;
        });

        var tagCounts = {};
        deck.cards.forEach(function (card) {
            (card.tags || []).forEach(function (t) {
                tagCounts[t] = (tagCounts[t] || 0) + card.quantity;
            });
        });

        var entries = Object.keys(tagCounts);
        if (entries.length === 0) { el.innerHTML = ''; el.hidden = true; return; }
        el.hidden = false;
        entries.sort(function (a, b) { return tagCounts[b] - tagCounts[a]; });

        var html = '<span class="tag-filter-label">Tags</span>';
        entries.forEach(function (tagName) {
            var tag = findTagByName(tagName);
            var color = safeColor(tag ? tag.color : '#666');
            var active = activeTags[tagName] ? ' active' : '';
            html += '<button class="tag-filter-chip' + active + '" data-tag="' + escapeAttr(tagName) + '" ' +
                'style="--tag-color:' + color + '" title="Filter by ' + escapeAttr(tagName) + '">' +
                '<span class="tag-filter-dot"></span>' +
                '<span class="tag-filter-name">' + escapeHtml(tagName) + '</span>' +
                '<span class="tag-filter-count">' + tagCounts[tagName] + '</span>' +
            '</button>';
        });
        if (Object.keys(activeTags).length > 0) {
            html += '<button class="tag-filter-clear" title="Clear tag filters">Clear</button>';
        }
        el.innerHTML = html;

        el.querySelectorAll('.tag-filter-chip').forEach(function (chip) {
            chip.addEventListener('click', function () {
                this.classList.toggle('active');
                renderSections();
                renderTagFilterBar();
            });
        });

        var clearBtn = el.querySelector('.tag-filter-clear');
        if (clearBtn) {
            clearBtn.addEventListener('click', function () {
                el.querySelectorAll('.tag-filter-chip.active').forEach(function (chip) {
                    chip.classList.remove('active');
                });
                renderSections();
                renderTagFilterBar();
            });
        }
    }

    /* ── Rendering ─── */
    function renderAll() {
        renderCommander();
        renderTagFilterBar();
        renderSections();
        renderCustomSections();
        renderOutline();
        renderStats();
        renderDeckCharts();
        renderGuidelineProgress();
        renderDeckCost();
        updateDeckNameInput();
        updateReviewTab();
        updateHistoryLinks();
        updatePricingStoreSelect();
        updateSectionIncludeCheckboxes();
        updateOverflowSelect();
        makeDeckCardRowsDraggable();
        initSectionDropZones();
        scheduleDeckAnalysis();
        refreshHandSimDeckInputs();
        updateHandSimStale();
    }

    function analysisPayload() {
        return {
            name: deck.name,
            commander: deck.commander,
            cards: deck.cards,
            sections: deck.sections,
            guideline: deck.guideline,
            outline: deck.outline,
            // Deck Doctor-owned intent must reach the live audit, otherwise the
            // builder panel and /api/deck/compare use different Brief caps.
            deckBrief: deck.deckBrief,
            reviewNotes: deck.reviewNotes
        };
    }

    function scheduleDeckAnalysis() {
        if (analysisTimer) clearTimeout(analysisTimer);
        if (!deck.commander && (!deck.cards || deck.cards.length === 0)) {
            deckAnalysis = null;
            renderDeckAnalysis(null);
            return;
        }
        analysisTimer = setTimeout(runDeckAnalysis, 350);
    }

    function runDeckAnalysis(sim) {
        var effectiveSim = sim;
        if (!effectiveSim && goldfishIsFresh()) {
            effectiveSim = deck.goldfish.result;
        }
        var requestId = ++analysisRequestId;
        var payload = { deck: analysisPayload() };
        if (effectiveSim) payload.options = { sim: effectiveSim };
        fetch('/api/deck/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (requestId !== analysisRequestId) return;
            if (data.error || !data.audit) return;
            deckAnalysis = data.audit;
            deckPowerProfile = data.powerProfile || null;
            if (effectiveSim) deckPowerSim = effectiveSim;
            applyAnalysisRoles(data.audit);
            renderDeckAnalysis(data.audit);
            renderPowerPanel();
            renderGuidelineProgress();
            updateHandSimStale();
            if (sim) powerRunFinished('Profile refreshed with goldfish.', 'ok');
        })
        .catch(function () {
            /* analysis is advisory; keep the deck usable */
            if (sim) powerRunFinished('Analysis failed; the deck is unchanged.', 'error');
        });
    }

    function applyAnalysisRoles(audit) {
        var byUuid = {};
        var byName = {};
        (audit.cardRoles || []).forEach(function (info) {
            if (info.uuid) byUuid[info.uuid] = info;
            if (info.name) byName[String(info.name).toLowerCase()] = info;
        });
        function apply(card) {
            if (!card) return;
            var info = (card.uuid && byUuid[card.uuid]) ||
                byName[String(card.name || '').toLowerCase()];
            if (!info) return;
            card.roles = info.roles || [];
            card.rolePrimary = info.primary || 'Core';
            card.rolesVersion = audit.rolesVersion || 1;
        }
        apply(deck.commander);
        (deck.cards || []).forEach(apply);
        Object.keys(deck.sections || {}).forEach(function (name) {
            (deck.sections[name] || []).forEach(apply);
        });
    }

    function getCardRoles(card) {
        if (card && card.roles && card.roles.length) return card.roles;
        return [classifyCard(card)];
    }

    function getPrimaryCategory(card) {
        if (card && card.rolePrimary) return card.rolePrimary;
        var roles = getCardRoles(card);
        var map = {
            'Lands': 'Lands', 'Ramp': 'Ramp', 'Fast Mana': 'Ramp',
            'Card Draw': 'Draw', 'Card Selection': 'Draw',
            'Targeted Removal': 'Removal', 'Board Wipe': 'Removal',
            'Counterspell': 'Removal',
            // Legacy classifyCard() outputs (used when a deck has not been
            // enriched by /api/deck/analyze yet).
            'Draw': 'Draw', 'Removal': 'Removal', 'Core': 'Core'
        };
        for (var i = 0; i < roles.length; i++) {
            if (map[roles[i]]) return map[roles[i]];
        }
        return 'Core';
    }

    function renderDeckAnalysis(audit) {
        var panel = $('#deck-analysis');
        if (!panel) return;
        if (!audit) {
            panel.hidden = true;
            return;
        }
        panel.hidden = false;

        var health = audit.health || {};
        var healthEl = $('#deck-health-score');
        if (healthEl) healthEl.textContent = health.score == null ? '--' : health.score;

        var bracket = audit.bracket || {};
        var salt = bracket.salt || {};
        var badge = $('#deck-bracket-badge');
        if (badge) {
            var label = bracket.estimate == null ? 'Bracket unknown' : 'Est. bracket ' + bracket.estimate;
            if (bracket.name) label += ' — ' + bracket.name;
            if (bracket.confidence) label += ' · ' + bracket.confidence;
            if (salt.score != null) label += ' · Salt ' + salt.score;
            badge.textContent = label;
            badge.title = (bracket.signals || []).map(function (signal) {
                return signal.label + ': ' + signal.count;
            }).join('\n');
        }

        var rolesEl = $('#role-breakdown');
        if (rolesEl) {
            var gaps = audit.roleGaps || [];
            var html = '';
            gaps.forEach(function (gap) {
                var target = gap.target || 0;
                var actual = gap.actual || 0;
                var pct = target > 0 ? Math.min(100, Math.round(actual / target * 100)) : (actual ? 100 : 0);
                var cls = actual >= target ? 'surplus' : (actual >= target * 0.75 ? '' : 'under');
                html += '<div class="role-row" title="' + escapeAttr(gap.role + ': ' + actual + ' / ' + target) + '">' +
                    '<span class="role-row-label">' + escapeHtml(gap.role) + '</span>' +
                    '<div class="role-row-track"><div class="role-row-fill ' + cls + '" style="width:' + pct + '%"></div></div>' +
                    '<span class="role-row-count">' + actual + ' / ' + target + '</span>' +
                '</div>';
            });
            rolesEl.innerHTML = html;
        }

        var warnEl = $('#deck-analysis-warnings');
        if (warnEl) {
            var warnings = (audit.legality && audit.legality.errors || []).concat(audit.warnings || []);
            warnEl.innerHTML = warnings.slice(0, 4).map(function (warning) {
                return '<div>⚠ ' + escapeHtml(warning.message || String(warning)) + '</div>';
            }).join('');
        }
    }

    function renderCommander() {
        var slot = $('#commander-slot');
        if (!slot) return;
        if (deck.commander) {
            var c = deck.commander;
            var commanderCI = String(c.colorIdentity || '')
                .split(',')
                .map(function (ci) { return ci.trim().toUpperCase(); })
                .filter(function (ci) { return /^[WUBRG]$/.test(ci); })
                .map(function (ci) { return '<span class="ms ms-cost ms-' + ci.toLowerCase() + '"></span>'; })
                .join('');
            slot.innerHTML =
                '<div class="commander-slot-filled">' +
                    '<img src="' + escapeAttr(c.imageUrl || '') + '" alt="' + escapeAttr(c.name || '') + '" class="commander-card-img">' +
                    '<div class="commander-card-info">' +
                        '<div class="commander-card-name">' + escapeHtml(c.name || '') + gameChangerBadgeHtml(c) + '</div>' +
                        '<div class="commander-card-type">' + escapeHtml(c.type || '') + '</div>' +
                        '<div class="commander-card-ci">Color Identity: ' + commanderCI + '</div>' +
                    '</div>' +
                    '<button class="commander-clear-btn" title="Remove commander">✕</button>' +
                '</div>';
            slot.querySelector('.commander-clear-btn').addEventListener('click', function () {
                deck.removeCard(c.uuid);
                renderAll();
                saveCurrentDeck();
            });
        } else {
            slot.innerHTML =
                '<div class="commander-slot-empty">' +
                    '<span class="commander-slot-label">COMMANDER</span>' +
                    '<div class="commander-search-wrap">' +
                        '<input type="text" id="commander-search-input" class="commander-search-input" placeholder="Search legendary creature…" autocomplete="off">' +
                        '<ul id="commander-autocomplete-list" class="autocomplete-list" hidden></ul>' +
                    '</div>' +
                    '<span class="commander-slot-hint">Search for a legendary creature or drag one here</span>' +
                '</div>';
            initCommanderAutocomplete();
        }
    }

    function renderSections() {
        hideTagHoverPreview();
        var container = $('#deck-sections');
        var emptyState = $('#deck-empty-state');
        if (!container) return;

        var cardsToRender = deck.cards;

        if (deck.cards.length === 0) {
            container.innerHTML = '';
            if (emptyState) emptyState.style.display = '';
            return;
        }
        if (emptyState) emptyState.style.display = 'none';

        // Honor the active tag filter chips. Multiple selected tags use OR
        // (show cards carrying any selected tag).
        var activeTags = [];
        $$('#tag-filter-bar .tag-filter-chip.active').forEach(function (chip) {
            activeTags.push(chip.dataset.tag);
        });
        if (activeTags.length) {
            cardsToRender = cardsToRender.filter(function (card) {
                var tags = card.tags || [];
                return tags.some(function (tag) { return activeTags.indexOf(tag) !== -1; });
            });
        }

        // If all cards are filtered out, show a brief message
        if (cardsToRender.length === 0) {
            container.innerHTML = '<div class="deck-empty-filtered">No cards in deck match the active tags.</div>';
            return;
        }

        var html = '';

        if (currentGroupBy === 'tag') {
            // Group by tag
            var tagGroups = {};
            var untagged = [];
            cardsToRender.forEach(function (card) {
                var cardTags = card.tags || [];
                if (cardTags.length === 0) {
                    untagged.push(card);
                    return;
                }
                cardTags.forEach(function (tagName) {
                    if (!tagGroups[tagName]) tagGroups[tagName] = [];
                    if (tagGroups[tagName].indexOf(card) === -1) tagGroups[tagName].push(card);
                });
            });

            // Sort tag names by catalog order
            var tagOrder = tagCatalog.map(function (t) { return t.name; });
            var sortedTags = Object.keys(tagGroups).sort(function (a, b) {
                return tagOrder.indexOf(a) - tagOrder.indexOf(b);
            });
            if (untagged.length > 0) sortedTags.push('Untagged');

            sortedTags.forEach(function (tagName) {
                var cards = tagName === 'Untagged' ? untagged : tagGroups[tagName];
                sortCardsForDisplay(cards);
                var totalCount = cards.reduce(function (s, c) { return s + c.quantity; }, 0);
                var tag = findTagByName(tagName);
                var dot = tag ? '<span class="tag-section-dot" style="background:' + safeColor(tag.color) + '"></span>' : '';

                html += '<div class="deck-section" data-section="' + escapeAttr(tagName.toLowerCase()) + '">';
                html += '<div class="deck-section-header">' +
                    '<span class="deck-section-title">' + dot + escapeHtml(tagName) + '</span>' +
                    '<span class="deck-section-count">' + totalCount + '</span>' +
                    '<span class="deck-section-arrow">▼</span>' +
                '</div>';
                html += '<div class="deck-section-body">';
                cards.forEach(function (card) { html += renderCardRow(card); });
                html += '</div></div>';
            });
        } else {
            // Group by type (existing behavior)
            var groups = {};
            cardsToRender.forEach(function (card) {
                var sectionKey = getSectionKey(card);
                if (!groups[sectionKey]) groups[sectionKey] = [];
                groups[sectionKey].push(card);
            });

            var displayOrder = TYPE_ORDER.slice();
            displayOrder.push('Other');

            displayOrder.forEach(function (typeName) {
                var cards = groups[typeName];
                if (!cards || cards.length === 0) return;

                var bodyHtml;
                if (currentGroupBy === 'type-mv' || currentGroupBy === 'type-color') {
                    bodyHtml = renderTypeSubgroups(cards, currentGroupBy);
                } else {
                    sortCardsForDisplay(cards);
                    bodyHtml = cards.map(function (card) {
                        return renderCardRow(card);
                    }).join('');
                }

                var totalCount = cards.reduce(function (s, c) { return s + c.quantity; }, 0);
                html += '<div class="deck-section" data-section="' + escapeAttr(typeName.toLowerCase()) + '">';
                html += '<div class="deck-section-header">' +
                    '<span class="deck-section-title">' + escapeHtml(typeName) + '</span>' +
                    '<span class="deck-section-count">' + totalCount + '</span>' +
                    '<span class="deck-section-arrow">▼</span>' +
                '</div>';
                html += '<div class="deck-section-body">' + bodyHtml + '</div></div>';
            });
        }

        container.innerHTML = html;

        // Attach listeners
        attachCardRowListeners();
    }

    function attachCardRowListeners() {
        $$('#deck-sections .qty-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var uuid = this.dataset.uuid;
                var delta = parseInt(this.dataset.delta, 10);
                var card = deck.cards.find(function (c) { return c.uuid === uuid; });
                if (!card) return;
                var newQty = (parseInt(card.quantity, 10) || 1) + delta;
                if (deck.setQuantity(uuid, newQty)) {
                    closeTagPopover();
                    renderAll();
                    saveCurrentDeck();
                } else {
                    showToast('Commander decks allow one copy (basic lands excepted), and 100 cards total.');
                }
            });
        });

        $$('#deck-sections .card-remove-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var uuid = this.dataset.uuid;
                closeTagPopover();
                deck.removeCard(uuid);
                renderAll();
                saveCurrentDeck();
            });
        });

        $$('#deck-sections .card-tag-btn').forEach(function (btn) {
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                openTagPopover(this.dataset.uuid, e);
            });
        });
    }

    /* ── Custom Section Rendering ── */
    function renderCustomSections() {
        hideTagHoverPreview();
        var container = $('#custom-sections');
        if (!container) return;
        if (!deck.sections) deck.sections = Object.create(null);

        var sectionNames = Object.keys(deck.sections);
        if (sectionNames.length === 0) {
            container.innerHTML = '';
            return;
        }

        var html = '';
        sectionNames.forEach(function (sectionName) {
            var cards = (deck.sections[sectionName] || []).slice();
            sortCardsForDisplay(cards);
            var totalCount = cards.reduce(function (s, c) { return s + (c.quantity || 1); }, 0);

            html += '<div class="deck-section custom-deck-section" data-section-name="' + escapeAttr(sectionName) + '">';
            html += '<div class="deck-section-header custom-section-header">';
            html += '<span class="deck-section-title">' + escapeHtml(sectionName) + '</span>';
            html += '<span class="deck-section-count">' + totalCount + '</span>';
            // Include in cost checkbox
            var pSections = deck.pricingSections || {};
            var checked = pSections[sectionName] !== false ? ' checked' : '';
            html += '<label class="section-include-label" title="Include in deck cost"><input type="checkbox" class="section-include-cb" data-section="' + escapeAttr(sectionName) + '"' + checked + '> Cost</label>';
            html += '<button class="section-delete-btn" data-section="' + escapeAttr(sectionName) + '" title="Delete section">✕</button>';
            html += '<span class="deck-section-arrow">▼</span>';
            html += '</div>';

            html += '<div class="deck-section-body custom-section-body" data-section-name="' + escapeAttr(sectionName) + '">';
            if (cards.length === 0) {
                html += '<div class="section-empty-hint">Drop cards here to add to ' + escapeHtml(sectionName) + '</div>';
            } else {
                cards.forEach(function (card) {
                    html += renderSectionCardRow(card, sectionName);
                });
            }
            html += '</div></div>';
        });

        container.innerHTML = html;

        attachSectionCardRowListeners();
        attachSectionDeleteListeners();
        attachSectionIncludeListeners();
    }

    function renderSectionCardRow(card, sectionName) {
        // Like renderCardRow but with section-aware data attributes
        var isOffColor = isOffColorCard(card);
        var offColorClass = isOffColor ? ' card-off-color' : '';
        var markedClass = card.markedForRemoval ? ' marked-for-removal' : '';

        return '<div class="deck-card-row' + offColorClass + markedClass + '" data-uuid="' + escapeAttr(card.uuid) + '" data-set-code="' + escapeAttr(card.setCode) + '" data-number="' + escapeAttr(card.number) + '" data-image-url="' + escapeAttr(card.imageUrl || '') + '" data-section-name="' + escapeAttr(sectionName) + '">' +
            '<button class="qty-btn qty-plus" data-uuid="' + escapeAttr(card.uuid) + '" data-section="' + escapeAttr(sectionName) + '" data-delta="1" title="Increase quantity">+</button>' +
            '<button class="qty-btn qty-minus" data-uuid="' + escapeAttr(card.uuid) + '" data-section="' + escapeAttr(sectionName) + '" data-delta="-1" title="Decrease quantity">−</button>' +
            '<span class="card-quantity">' + card.quantity + '×</span>' +
            '<span class="card-note-indicator' + (card.note ? ' has-note' : '') + '" title="' + escapeAttr(card.note || 'No note') + '">📝</span>' +
            '<span class="card-name-text" title="' + escapeAttr(card.name) + '">' + escapeHtml(card.name) + '</span>' +
            gameChangerBadgeHtml(card) +
            '<span class="card-mana-cost">' + renderManaSymbols(card.manaCost || '') + '</span>' +
            '<span class="card-price">' + formatPrice(getCardPrice(card)) + '</span>' +
            renderCardTagSummary(card, sectionName) +
            '<button class="card-remove-btn" data-uuid="' + escapeAttr(card.uuid) + '" data-section="' + escapeAttr(sectionName) + '" title="Remove">✕</button>' +
        '</div>';
    }

    function attachSectionCardRowListeners() {
        $$('#custom-sections .qty-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var uuid = this.dataset.uuid;
                var sectionName = this.dataset.section;
                var delta = parseInt(this.dataset.delta, 10);
                var section = deck.sections[sectionName];
                if (!section) return;
                var card = section.find(function (c) { return c.uuid === uuid; });
                if (!card) return;
                var newQty = (parseInt(card.quantity, 10) || 1) + delta;
                if (deck.setSectionQuantity(sectionName, uuid, newQty)) {
                    closeTagPopover();
                    renderAll();
                    saveCurrentDeck();
                }
            });
        });

        $$('#custom-sections .card-remove-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var uuid = this.dataset.uuid;
                var sectionName = this.dataset.section;
                closeTagPopover();
                deck.removeFromSection(sectionName, uuid);
                renderAll();
                saveCurrentDeck();
            });
        });

        $$('#custom-sections .card-tag-btn').forEach(function (btn) {
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                var uuid = this.dataset.uuid;
                var sectionName = this.dataset.section;
                // Cards in sections share the same tag system — look them up by uuid across both
                var card = deck.cards.find(function (c) { return c.uuid === uuid; });
                if (!card && deck.sections[sectionName]) {
                    card = deck.sections[sectionName].find(function (c) { return c.uuid === uuid; });
                }
                if (card) {
                    // Temporarily expose so openTagPopover can find it
                    openTagPopoverForSection(uuid, sectionName, e);
                }
            });
        });
    }

    function attachSectionDeleteListeners() {
        $$('#custom-sections .section-delete-btn').forEach(function (btn) {
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                var sectionName = this.dataset.section;
                if (!confirm('Delete section "' + sectionName + '" and all its cards?')) return;
                deck.deleteSection(sectionName);
                renderAll();
                saveCurrentDeck();
                showToast('Section "' + sectionName + '" deleted.');
            });
        });
    }

    function attachSectionIncludeListeners() {
        $$('#custom-sections .section-include-cb').forEach(function (cb) {
            cb.addEventListener('click', function (e) {
                e.stopPropagation();
            });
            cb.addEventListener('change', function () {
                if (!deck.pricingSections) deck.pricingSections = {};
                deck.pricingSections[this.dataset.section] = this.checked;
                saveCurrentDeck();
                renderDeckCost();
            });
        });
    }

    function openTagPopoverForSection(uuid, sectionName, event) {
        var card = deck.sections[sectionName] ? deck.sections[sectionName].find(function (c) { return c.uuid === uuid; }) : null;
        if (!card) return;
        hideTagHoverPreview();
        closeTagPopover();

        activePopoverCard = uuid;

        var popover = document.createElement('div');
        popover.className = 'tag-popover';
        popover.id = 'tag-popover';

        var html = '<div class="tag-popover-header">' + escapeHtml(card.name) + '</div>';
        html += '<div class="tag-popover-list">';

        tagCatalog.forEach(function (tag) {
            var checked = (card.tags || []).indexOf(tag.name) !== -1 ? ' checked' : '';
            html += '<label class="tag-option">' +
                '<input type="checkbox" class="tag-cb" data-tag="' + escapeAttr(tag.name) + '"' + checked + '>' +
                '<span class="tag-option-dot" style="background:' + safeColor(tag.color) + '"></span>' +
                '<span class="tag-option-name">' + escapeHtml(tag.name) + '</span>' +
            '</label>';
        });

        html += '</div>';
        html += '<div class="tag-popover-add">' +
            '<input type="text" class="tag-popover-input" placeholder="New tag…" maxlength="24">' +
            '<button class="tag-popover-add-btn">+</button>' +
        '</div>';

        popover.innerHTML = html;
        document.body.appendChild(popover);

        var btn = event.target.closest('.card-tag-btn');
        if (btn) {
            var rect = btn.getBoundingClientRect();
            popover.style.position = 'fixed';
            popover.style.top = (rect.bottom + 4) + 'px';
            popover.style.left = Math.min(rect.left, window.innerWidth - 250) + 'px';
        }

        popover.querySelectorAll('.tag-cb').forEach(function (cb) {
            cb.addEventListener('change', function () {
                var tagName = this.dataset.tag;
                if (this.checked) {
                    if (card.tags.indexOf(tagName) === -1) card.tags.push(tagName);
                } else {
                    var idx = card.tags.indexOf(tagName);
                    if (idx !== -1) card.tags.splice(idx, 1);
                }
                renderTagFilterBar();
                renderSections();
                renderCustomSections();
                saveCurrentDeck();
            });
        });

        var addInput = popover.querySelector('.tag-popover-input');
        var addBtn = popover.querySelector('.tag-popover-add-btn');

        function submitNewTag() {
            var name = addInput.value.trim();
            if (!name) return;
            if (findTagByName(name)) {
                addInput.value = '';
                return;
            }
            addCustomTag(name);
            var idx = card.tags.indexOf(name);
            if (idx === -1) card.tags.push(name);
            openTagPopoverForSection(uuid, sectionName, event);
            renderTagFilterBar();
            renderSections();
            renderCustomSections();
            saveCurrentDeck();
        }

        addBtn.addEventListener('click', submitNewTag);
        addInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); submitNewTag(); }
        });

        setTimeout(function () {
            document.addEventListener('click', closeTagPopoverOnOutside);
        }, 0);
    }

    function renderCardTagSummary(card, sectionName) {
        /* One fixed-width tag slot per row. It never grows with the number of
           tags, keeps at least one tag name readable, and opens the tag editor
           on click. The hover/focus peek lists every tag with its color. */
        var tags = card.tags || [];
        var sectionAttr = sectionName
            ? ' data-section="' + escapeAttr(sectionName) + '"'
            : '';
        var names = tags.join(', ');
        var title = tags.length ? 'Edit tags' : 'Add tags';
        var ariaLabel = tags.length
            ? 'Tags: ' + names + ' — click to edit'
            : 'Add tags';

        var inner = '';
        var firstColor = '#666';
        if (tags.length === 0) {
            inner = '<span class="card-tag-summary-empty" aria-hidden="true">🏷</span>';
        } else {
            var firstTag = findTagByName(tags[0]);
            firstColor = safeColor(firstTag ? firstTag.color : '#666');
            inner = '<span class="card-tag-summary-main">' +
                '<span class="card-tag-summary-dot"></span>' +
                '<span class="card-tag-summary-label">' + escapeHtml(tags[0]) + '</span>' +
                (tags.length > 1
                    ? '<span class="card-tag-summary-more">+' + (tags.length - 1) + '</span>'
                    : '') +
            '</span>';

            var peek = tags.map(function (tagName) {
                var tag = findTagByName(tagName);
                var color = safeColor(tag ? tag.color : '#666');
                return '<span class="tag-peek-item">' +
                    '<span class="tag-peek-dot" style="background:' + color + '"></span>' +
                    '<span>' + escapeHtml(tagName) + '</span>' +
                '</span>';
            }).join('');
            inner += '<span class="card-tag-summary-peek">' + peek + '</span>';
        }

        return '<button class="card-tag-btn card-tag-summary' +
            (tags.length ? ' has-tags' : ' empty-tags') +
            '" data-uuid="' + escapeAttr(card.uuid) + '"' + sectionAttr +
            (tags.length ? ' style="--tag-color:' + firstColor + '"' : '') +
            ' title="' + escapeAttr(title) + '" aria-label="' + escapeAttr(ariaLabel) + '">' +
            inner +
        '</button>';
    }

    function isGameChangerCard(card) {
        if (!card) return false;
        var flag = card.isGameChanger;
        if (flag === true || flag === 1) return true;
        if (typeof flag === 'string') {
            flag = flag.trim().toLowerCase();
            if (flag === '1' || flag === 'true' || flag === 'yes') return true;
        }
        return Array.isArray(card.gameChangerCategories) &&
            card.gameChangerCategories.length > 0;
    }

    function gameChangerBadgeHtml(card) {
        if (!isGameChangerCard(card)) return '';
        var categories = [];
        if (Array.isArray(card.gameChangerCategories)) {
            categories = card.gameChangerCategories.filter(Boolean);
        } else if (card.gameChangerCategory) {
            categories = [card.gameChangerCategory];
        }
        var label = 'Game Changer';
        if (categories.length) label += ' · ' + categories.join(' · ');
        return '<span class="card-gamechanger-badge" title="' + escapeAttr(label) +
            '" aria-label="' + escapeAttr(label) + '">Game Changer</span>';
    }

    function renderCardRow(card) {
        var isOffColor = isOffColorCard(card);
        var offColorClass = isOffColor ? ' card-off-color' : '';
        var markedClass = card.markedForRemoval ? ' marked-for-removal' : '';

        return '<div class="deck-card-row' + offColorClass + markedClass + '" data-uuid="' + escapeAttr(card.uuid) + '" data-set-code="' + escapeAttr(card.setCode) + '" data-number="' + escapeAttr(card.number) + '" data-image-url="' + escapeAttr(card.imageUrl || '') + '">' +
            '<button class="qty-btn qty-plus" data-uuid="' + escapeAttr(card.uuid) + '" data-delta="1" title="Increase quantity">+</button>' +
            '<button class="qty-btn qty-minus" data-uuid="' + escapeAttr(card.uuid) + '" data-delta="-1" title="Decrease quantity">−</button>' +
            '<span class="card-quantity">' + card.quantity + '×</span>' +
            (shouldShowQuantityWarning(card) ? '<span class="qty-warn-icon" title="Exceeds singleton limit">⚠</span>' : '') +
            '<span class="card-note-indicator' + (card.note ? ' has-note' : '') + '" title="' + escapeAttr(card.note || 'No note') + '">📝</span>' +
            '<span class="card-name-text" title="' + escapeAttr(card.name) + '">' + escapeHtml(card.name) + '</span>' +
            gameChangerBadgeHtml(card) +
            '<span class="card-mana-cost">' + renderManaSymbols(card.manaCost || '') + '</span>' +
            '<span class="card-price">' + formatPrice(getCardPrice(card)) + '</span>' +
            renderCardTagSummary(card, '') +
            '<button class="card-remove-btn" data-uuid="' + escapeAttr(card.uuid) + '" title="Remove">✕</button>' +
        '</div>';
    }

    function getSectionKey(card) {
        var types = parseTypes(card.types);
        for (var i = 0; i < TYPE_ORDER.length; i++) {
            if (types.indexOf(TYPE_ORDER[i].toLowerCase()) !== -1) return TYPE_ORDER[i];
        }
        return 'Other';
    }

    var COLOR_GROUP_ORDER = ['White', 'Blue', 'Black', 'Red', 'Green', 'Multicolor', 'Colorless'];
    var COLOR_GROUP_NAMES = {
        W: 'White', U: 'Blue', B: 'Black', R: 'Red', G: 'Green'
    };

    function getManaValueGroup(card) {
        var mv = parseInt(card && card.manaValue, 10);
        if (isNaN(mv) || mv < 0) mv = 0;
        return mv >= 7 ? '7+' : String(mv);
    }

    function compareManaValueGroups(a, b) {
        if (a === '7+') return b === '7+' ? 0 : 1;
        if (b === '7+') return -1;
        return parseInt(a, 10) - parseInt(b, 10);
    }

    function getColorGroup(card) {
        // Prefer printed card colors; fall back to color identity so lands and
        // other colorless cards still land in a useful color group.
        var raw = card ? String(card.colors || '').trim() : '';
        if (!raw && card) raw = String(card.colorIdentity || '').trim();
        var letters = raw.toUpperCase().match(/[WUBRG]/g) || [];
        var unique = [];
        letters.forEach(function (letter) {
            if (unique.indexOf(letter) === -1) unique.push(letter);
        });
        if (unique.length === 0) return 'Colorless';
        if (unique.length > 1) return 'Multicolor';
        return COLOR_GROUP_NAMES[unique[0]] || 'Colorless';
    }

    function compareColorGroups(a, b) {
        var ia = COLOR_GROUP_ORDER.indexOf(a);
        var ib = COLOR_GROUP_ORDER.indexOf(b);
        if (ia === -1) ia = COLOR_GROUP_ORDER.length;
        if (ib === -1) ib = COLOR_GROUP_ORDER.length;
        if (ia !== ib) return ia - ib;
        return String(a).localeCompare(String(b));
    }

    function renderTypeSubgroups(cards, mode) {
        /* Render a type section's body as secondary groups: mana value or
           color. The chosen sort still applies inside each sub-group. */
        var groupFn = mode === 'type-mv' ? getManaValueGroup : getColorGroup;
        var groups = {};
        cards.forEach(function (card) {
            var key = groupFn(card);
            if (!groups[key]) groups[key] = [];
            groups[key].push(card);
        });

        var keys = Object.keys(groups).sort(
            mode === 'type-mv' ? compareManaValueGroups : compareColorGroups
        );
        var html = '';
        keys.forEach(function (key) {
            var groupCards = groups[key];
            sortCardsForDisplay(groupCards);
            var totalCount = groupCards.reduce(function (sum, c) {
                return sum + (c.quantity || 1);
            }, 0);
            var label = mode === 'type-mv' ? 'Mana Value ' + key : key;
            html += '<div class="deck-subsection-header">' +
                '<span>' + escapeHtml(label) + '</span>' +
                '<span class="deck-subsection-count">' + totalCount + '</span>' +
            '</div>';
            groupCards.forEach(function (card) {
                html += renderCardRow(card);
            });
        });
        return html;
    }

    function sortCardsForDisplay(cards) {
        switch (currentSort) {
            case 'mv':
                cards.sort(function (a, b) {
                    var mvA = a.manaValue || 99, mvB = b.manaValue || 99;
                    if (mvA !== mvB) return mvA - mvB;
                    return a.name.localeCompare(b.name);
                });
                break;
            default: // 'name'
                cards.sort(function (a, b) {
                    return a.name.localeCompare(b.name);
                });
                break;
        }
    }

    function shouldShowQuantityWarning(card) {
        // Show warning only when quantity > 1 (singleton format).
        if (card.quantity <= 1) return false;
        // Basic lands and explicit "any number" cards are exempt.
        return !isSingletonExempt(card);
    }

    function isOffColorCard(card) {
        if (!deck.commander) return false;
        var ci = deck.getCommanderCI();
        // A colorless commander has an empty CI; that is not the same as "no
        // commander". Any colored card is then off-color.
        if (!ci) return !!card.colorIdentity;
        if (!card.colorIdentity) return false;
        // colorIdentity is comma-separated like "G, R, U" — parse it properly
        var cmdCI = ci.split(',').map(function (c) { return c.trim(); }).filter(Boolean);
        var cardColors = card.colorIdentity.split(',').map(function (c) { return c.trim(); }).filter(Boolean);
        for (var i = 0; i < cardColors.length; i++) {
            if (cmdCI.indexOf(cardColors[i]) === -1) {
                return true;
            }
        }
        return false;
    }

    function renderStats() {
        var totalEl = $('#deck-total-count');
        var total = deck.getTotalCount();
        if (totalEl) totalEl.textContent = total;

        // Over-100 warning
        var warnEl = $('#deck-overcount-warn');
        if (warnEl) warnEl.hidden = total <= 100;

        // Commander label
        var cmdLabel = $('#deck-commander-label');
        if (cmdLabel) {
            cmdLabel.textContent = deck.commander ? 'Commander: ' + deck.commander.name : '';
        }

        renderManaCurve();
        renderColorBreakdown();
        renderCIStatus();
    }

    function renderManaCurve() {
        var container = $('#deck-mana-curve');
        if (!container) return;

        var buckets = {};
        for (var i = 0; i <= 10; i++) buckets[i] = 0;
        buckets['10+'] = 0;

        deck.cards.forEach(function (card) {
            var mv = card.manaValue;
            if (mv === undefined || mv === null) return;
            if (card.types && card.types.indexOf('Land') !== -1) return;
            if (mv >= 10) buckets['10+'] += card.quantity;
            else buckets[mv] += card.quantity;
        });

        // Commander doesn't count in mana curve (it's in command zone)

        var maxVal = 0;
        Object.keys(buckets).forEach(function (k) { if (buckets[k] > maxVal) maxVal = buckets[k]; });

        var barW = 14, barGap = 2, barH = 38;
        var totalW = Object.keys(buckets).length * (barW + barGap) + barGap;

        var svg = '<svg width="' + totalW + '" height="' + (barH + 14) + '" viewBox="0 0 ' + totalW + ' ' + (barH + 14) + '">';
        var labels = ['0','1','2','3','4','5','6','7','8','9','10+'];
        labels.forEach(function (label, i) {
            var val = buckets[i];
            var h = maxVal > 0 ? Math.round((val / maxVal) * barH) : 0;
            var x = i * (barW + barGap) + barGap;
            var y = barH - h;
            svg += '<rect x="' + x + '" y="' + y + '" width="' + barW + '" height="' + h + '" rx="2" fill="var(--accent)" opacity="' + (h > 0 ? '0.8' : '0.2') + '"></rect>';
            svg += '<text x="' + (x + barW / 2) + '" y="' + (barH + 11) + '" text-anchor="middle" fill="var(--text-dim)" font-size="8">' + label + '</text>';
            if (val > 0) {
                svg += '<text x="' + (x + barW / 2) + '" y="' + (y - 2) + '" text-anchor="middle" fill="var(--text)" font-size="7">' + val + '</text>';
            }
        });
        svg += '</svg>';

        container.innerHTML = svg;
    }

    function renderColorBreakdown() {
        var container = $('#deck-color-breakdown');
        if (!container) return;

        var colorCounts = { W: 0, U: 0, B: 0, R: 0, G: 0 };
        var colorNames = { W: 'White', U: 'Blue', B: 'Black', R: 'Red', G: 'Green' };
        var colorHex = { W: '#f9faf4', U: '#0e68ab', B: '#b38e5d', R: '#d3202a', G: '#00733e' };
        var total = 0;

        deck.cards.forEach(function (card) {
            // colors is comma-separated like "U, R, G"
            (card.colors || '').split(',').forEach(function (c) {
                c = c.trim();
                if (colorCounts.hasOwnProperty(c)) {
                    colorCounts[c] += card.quantity;
                    total += card.quantity;
                }
            });
        });

        if (total === 0) {
            container.innerHTML = '';
            return;
        }

        var html = '<span style="font-size:0.75rem;color:var(--text-dim)">Colors: </span>';
        CARD_COLORS.split('').forEach(function (c) {
            if (colorCounts[c] > 0) {
                var pct = Math.round(colorCounts[c] / total * 100);
                html += '<span class="color-bar-label" style="color:' + colorHex[c] + '">' +
                    '<span class="ms ms-cost ms-' + c.toLowerCase() + '"></span> ' + colorCounts[c] +
                '</span> ';
            }
        });

        container.innerHTML = html;
    }

    function renderCIStatus() {
        var container = $('#deck-ci-status');
        if (!container) return;

        if (!deck.commander) {
            container.innerHTML = '<span style="color:var(--text-dim);font-size:0.75rem;">Set a commander to check color identity</span>';
            return;
        }
        var offColorCards = deck.cards.filter(isOffColorCard);
        if (offColorCards.length > 0) {
            var names = offColorCards.map(function (c) { return escapeHtml(c.name || ''); }).join(', ');
            container.innerHTML = '<span style="color:#f85149;font-size:0.75rem;">⚠ Off-color: ' + names + '</span>';
        } else {
            container.innerHTML = '<span style="color:#3fb950;font-size:0.75rem;">✓ All cards within color identity</span>';
        }
    }

    /* ─── Guideline Progress Bars ─── */
    var cachedGuidelineTemplates = [];
    var categorizedCards = {}; // { Lands: [card, ...], Ramp: [...], ... }

    function loadGuidelineList() {
        fetch('/api/template/list?type=guideline')
            .then(function(r) { return r.json(); })
            .then(function(templates) {
                cachedGuidelineTemplates = templates || [];
                // If no guidelines exist yet, auto-create the default one
                if (cachedGuidelineTemplates.length === 0) {
                    var defaultCategories = { Lands: 38, Ramp: 10, Draw: 10, Removal: 12, Core: 30 };
                    return fetch('/api/template/save', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ type: 'guideline', name: 'Default Guideline', categories: defaultCategories }),
                    }).then(function(r) { return r.json(); }).then(function() {
                        cachedGuidelineTemplates = [{ type: 'guideline', name: 'Default Guideline', categories: defaultCategories }];
                        populateGuidelineSelects();
                        renderGuidelineProgress();
                    });
                }
                populateGuidelineSelects();
                // Deck may have loaded before guidelines did; re-render
                // progress bars now that the template data is available.
                renderGuidelineProgress();
            })
            .catch(function() { /* offline */ });
    }

    function populateGuidelineSelects() {
        var html = '<option value="">None</option>';
        cachedGuidelineTemplates.forEach(function(t) {
            html += '<option value="' + escapeAttr(t.name) + '">' + escapeHtml(t.name) + '</option>';
        });
        var headerSelect = $('#deck-guideline-select');
        var tplSelect = $('#deck-template-guideline-select');
        if (headerSelect) {
            headerSelect.innerHTML = html;
            if (deck.guideline) headerSelect.value = deck.guideline;
        }
        if (tplSelect) {
            tplSelect.innerHTML = html;
            if (deck.guideline) tplSelect.value = deck.guideline;
        }
    }

    function renderGuidelineProgress() {
        var panel = $('#guideline-panel');
        var barsEl = $('#guideline-bars');
        var nameEl = $('#guideline-name');
        if (!panel || !barsEl) return;

        if (!deck.guideline) {
            panel.hidden = true;
            categorizedCards = {};
            return;
        }

        // Find the guideline template in cache
        var guideline = null;
        for (var i = 0; i < cachedGuidelineTemplates.length; i++) {
            if (cachedGuidelineTemplates[i].name === deck.guideline) {
                guideline = cachedGuidelineTemplates[i];
                break;
            }
        }
        if (!guideline || !guideline.categories) {
            panel.hidden = true;
            categorizedCards = {};
            return;
        }

        panel.hidden = false;
        if (nameEl) nameEl.textContent = guideline.name;

        var targets = guideline.categories;
        var counts = { Lands: 0, Ramp: 0, Draw: 0, Removal: 0, Core: 0 };
        categorizedCards = { Lands: [], Ramp: [], Draw: [], Removal: [], Core: [] };

        // Classify all cards in the main deck (not sections, not commander)
        deck.cards.forEach(function(card) {
            var cat = getPrimaryCategory(card);
            if (counts.hasOwnProperty(cat)) {
                counts[cat] += card.quantity || 1;
            }
            if (categorizedCards[cat]) {
                categorizedCards[cat].push(card);
            }
        });

        var order = ['Lands', 'Ramp', 'Draw', 'Removal', 'Core'];
        var html = '';
        order.forEach(function(cat) {
            var actual = counts[cat] || 0;
            var target = targets[cat] || 0;
            var pct = target > 0 ? Math.min(100, Math.round((actual / target) * 100)) : (actual > 0 ? 100 : 0);
            var cls = actual >= target ? 'at' : (actual >= target * 0.75 ? 'over' : 'under');
            html += '<div class="guideline-bar-row guideline-bar-clickable" data-cat="' + escapeAttr(cat) + '" title="Click to view ' + escapeAttr(cat) + ' cards">' +
                '<span class="guideline-bar-label">' + escapeHtml(cat) + '</span>' +
                '<div class="guideline-bar-track">' +
                    '<div class="guideline-bar-fill ' + cls + '" style="width:' + pct + '%"></div>' +
                '</div>' +
                '<span class="guideline-bar-count">' + actual + ' / ' + target + '</span>' +
            '</div>';
        });
        barsEl.innerHTML = html;

        // Attach click handlers to open category breakdown modal
        barsEl.querySelectorAll('.guideline-bar-row').forEach(function(row) {
            row.addEventListener('click', function() {
                openCategoryModal(this.dataset.cat);
            });
        });
    }

    /* ─── Category Breakdown Modal ─── */
    function openCategoryModal(cat) {
        var overlay = $('#category-modal-overlay');
        var title = $('#category-modal-title');
        var body = $('#category-modal-body');
        if (!overlay || !body) return;

        if (title) title.textContent = cat + ' Cards';
        overlay.hidden = false;
        overlay.classList.add('open');

        var cards = categorizedCards[cat] || [];
        if (cards.length === 0) {
            body.innerHTML = '<p style="color:var(--text-dim);text-align:center;padding:1rem;">No cards in this category.</p>';
            return;
        }

        // Sort by name
        cards.sort(function(a, b) { return a.name.localeCompare(b.name); });

        var html = '';
        cards.forEach(function(card) {
            var qty = card.quantity || 1;
            var manaStr = card.manaCost ? '<span class="card-mana-cost" style="font-size:0.8rem;">' + renderManaSymbols(card.manaCost) + '</span>' : '';
            html += '<div class="category-card-row">' +
                '<span class="category-card-qty">' + qty + '×</span>' +
                '<span class="category-card-name">' + escapeHtml(card.name) + '</span>' +
                manaStr +
            '</div>';
        });
        body.innerHTML = html;

        // Close handler
        var closeBtn = $('#category-modal-close');
        if (closeBtn) {
            closeBtn.onclick = function() {
                overlay.hidden = true;
                overlay.classList.remove('open');
            };
        }
        overlay.onclick = function(e) {
            if (e.target === overlay) {
                overlay.hidden = true;
                overlay.classList.remove('open');
            }
        };
    }

    /* ─── Deck Panel Charts ─── */
    function renderDeckCharts() {
        var chartsEl = $('#deck-charts');
        if (!chartsEl) return;

        var hasCards = deck.cards.length > 0;
        chartsEl.hidden = !hasCards;
        if (!hasCards) return;

        renderManaCurveChart();
        renderPipCounter();
    }

    /* Mana Curve — vertical bar chart in SVG */
    function renderManaCurveChart() {
        var container = $('#deck-chart-mana-body');
        if (!container) return;

        var buckets = {};
        for (var i = 0; i <= 9; i++) buckets[i] = 0;
        buckets['10+'] = 0;

        var total = 0;
        deck.cards.forEach(function (card) {
            var mv = card.manaValue;
            if (mv === undefined || mv === null) return;
            // Exclude lands — they have no mana cost
            if (card.types && card.types.indexOf('Land') !== -1) return;
            var qty = card.quantity || 1;
            if (mv >= 10) { buckets['10+'] += qty; }
            else { buckets[mv] += qty; }
            total += qty;
        });

        if (total === 0) { container.innerHTML = ''; return; }

        var labels = ['0','1','2','3','4','5','6','7','8','9','10+'];
        var maxVal = 0;
        labels.forEach(function (l) { if (buckets[l] > maxVal) maxVal = buckets[l]; });
        if (maxVal === 0) { container.innerHTML = ''; return; }

        var chartH = 98, padT = 14, padB = 18, padL = 24, padR = 6;
        var plotH = chartH - padT - padB;
        var barCount = labels.length;
        var barGap = 2;
        var barW = 11;
        var plotW = barCount * (barW + barGap) + barGap;
        var totalW = plotW + padL + padR;

        var svg = '<svg viewBox="0 0 ' + totalW + ' ' + chartH + '" width="' + totalW + '" height="' + chartH + '">';
        svg += '<defs><linearGradient id="mana-bar-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#58a6ff"/><stop offset="100%" stop-color="#58a6ff" stop-opacity="0.5"/></linearGradient></defs>';

        // Grid lines
        var gridLines = 4;
        for (var gl = 0; gl <= gridLines; gl++) {
            var gy = padT + Math.round(plotH * (1 - gl / gridLines));
            svg += '<line x1="' + padL + '" y1="' + gy + '" x2="' + (totalW - padR) + '" y2="' + gy + '" stroke="var(--border)" stroke-width="0.5" stroke-dasharray="2,2"/>';
        }

        // Bars
        labels.forEach(function (label, i) {
            var val = buckets[label];
            var h = Math.round((val / maxVal) * plotH);
            var x = padL + i * (barW + barGap) + barGap;
            var y = padT + plotH - h;
            svg += '<rect x="' + x + '" y="' + y + '" width="' + barW + '" height="' + h + '" rx="2" fill="url(#mana-bar-grad)" data-count="' + val + '" data-mv="' + label + '" opacity="0.85"/>';
            // X-axis label
            svg += '<text x="' + (x + barW / 2) + '" y="' + (chartH - 4) + '" text-anchor="middle" fill="var(--text-dim)" font-size="7" font-family="inherit">' + label + '</text>';
            // Value label on top
            if (val > 0) {
                svg += '<text x="' + (x + barW / 2) + '" y="' + (y - 3) + '" text-anchor="middle" fill="var(--text)" font-size="7" font-family="inherit" font-weight="600">' + val + '</text>';
            }
        });

        svg += '</svg>';
        container.innerHTML = svg;
    }

    /* Pip Counter — counts mana symbols in mana costs */
    function renderPipCounter() {
        var container = $('#deck-chart-pips-body');
        if (!container) return;

        var colorHex = { W: '#f9faf4', U: '#0e68ab', B: '#b38e5d', R: '#d3202a', G: '#00733e', C: '#a0a0a0' };
        var colorNames = { W: 'White', U: 'Blue', B: 'Black', R: 'Red', G: 'Green', C: 'Colorless' };
        var order = ['W','U','B','R','G','C'];

        // Count colored and colorless mana pips from manaCost strings, weighted by quantity
        var pipCounts = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
        var totalPips = 0;

        deck.cards.forEach(function (card) {
            var qty = card.quantity || 1;
            var cost = card.manaCost || '';
            var matches = cost.match(/\{([^}]+)\}/g);
            if (!matches) return;
            matches.forEach(function (sym) {
                var inner = sym.replace(/[{}]/g, '');

                // Direct color/colorless match: {W}, {U}, {B}, {R}, {G}, {C}
                if (pipCounts.hasOwnProperty(inner)) {
                    pipCounts[inner] += qty;
                    totalPips += qty;
                    return;
                }

                // Hybrid like {W/U}, {2/W} — count each colored half
                // Phyrexian like {W/P}, {B/P} — count the color half
                // Skip generic halves ({2}, {X}, numeric) — only count colored/colorless pips
                if (inner.indexOf('/') !== -1) {
                    inner.split('/').forEach(function (p) {
                        if (pipCounts.hasOwnProperty(p)) {
                            pipCounts[p] += qty;
                            totalPips += qty;
                        }
                    });
                }
            });
        });

        if (totalPips === 0) { container.innerHTML = ''; return; }

        var chartH = 128, padT = 3, padB = 3, padL = 56, padR = 30;
        var plotW = 140;
        var totalW = padL + plotW + padR;
        var rowH = Math.floor((chartH - padT - padB) / order.length);
        var barH = rowH - 3;

        var maxPips = 0;
        order.forEach(function (c) { if (pipCounts[c] > maxPips) maxPips = pipCounts[c]; });

        var svg = '<svg viewBox="0 0 ' + totalW + ' ' + chartH + '" width="' + totalW + '" height="' + chartH + '">';

        order.forEach(function (c, i) {
            var val = pipCounts[c];
            var rowY = padT + i * rowH;
            var barW = maxPips > 0 ? Math.max(val > 0 ? 3 : 0, Math.round((val / maxPips) * plotW)) : 0;

            svg += '<text x="' + (padL - 5) + '" y="' + (rowY + rowH / 2 + 4) + '" text-anchor="end" fill="var(--text-dim)" font-size="9" font-family="inherit">' + colorNames[c] + '</text>';

            if (barW > 0) {
                svg += '<rect x="' + padL + '" y="' + (rowY + 1) + '" width="' + barW + '" height="' + barH + '" rx="2" fill="' + colorHex[c] + '" opacity="0.85"/>';
                svg += '<text x="' + (padL + barW + 4) + '" y="' + (rowY + rowH / 2 + 4) + '" fill="var(--text)" font-size="9" font-family="inherit" font-weight="600">' + val + '</text>';
            }
        });

        svg += '</svg>';
        container.innerHTML = svg;
    }

    /* ─── Mana Symbol Rendering ─── */
    function renderManaSymbols(manaCost) {
        if (!manaCost) return '';
        return String(manaCost).replace(/\{([^}]+)\}/g, function (match, symbol) {
            var raw = String(symbol).trim();
            var lower = raw.toLowerCase();
            var cls = null;

            // mana-font uses compact class names: {W/U} -> ms-wu,
            // {2/W} -> ms-2w, {W/P} -> ms-wp. Do not leave slashes in the
            // class or emit the old ms-w-u/ms-w-p names (no glyphs exist).
            if (lower.indexOf('/') !== -1) {
                var parts = lower.split('/');
                if (parts.length === 2) {
                    var a = parts[0], b = parts[1];
                    if (/^[wubrgc]$/.test(a) && /^[wubrgc]$/.test(b)) {
                        cls = a + b;                 // hybrid
                    } else if (/^\d+$/.test(a) && /^[wubrgc]$/.test(b)) {
                        cls = a + b;                 // generic/color hybrid
                    } else if (/^[wubrgc]$/.test(a) && b === 'p') {
                        cls = a + 'p';               // phyrexian
                    }
                }
            } else {
                var special = {
                    't': 'tap', 'q': 'untap', 's': 's', 'e': 'e',
                    'pw': 'pw', 'x': 'x', 'y': 'y', 'z': 'z',
                    'p': 'p', 'infinity': 'infinity', '∞': 'infinity'
                };
                if (special.hasOwnProperty(lower)) {
                    cls = special[lower];
                } else if (/^[wubrgc]$/.test(lower) || /^\d+$/.test(lower)) {
                    cls = lower;
                }
            }

            if (!cls || !/^[a-z0-9]+$/.test(cls)) {
                // Unknown symbol: render it as text instead of injecting it
                // into an HTML class/attribute.
                return escapeHtml(match);
            }
            // `ms-cost` gives a mana symbol its colored pip background and is
            // also what makes mana-font combine a hybrid's two half-glyphs
            // into one symbol (without it {W/B} looks like {W}{B}).
            var isMana = !NON_MANA_SYMBOL_CLASSES.hasOwnProperty(cls);
            return '<span class="ms ' + (isMana ? 'ms-cost ' : '') +
                'ms-' + cls + '"></span>';
        });
    }

    function renderManaChips(manaCost) {
        /* Self-contained colored mana chips (no mana-font dependency) for the
           presentation export. {2}{W}{U} -> colored "2","W","U" badges. */
        if (!manaCost) return '';
        return manaCost.replace(/\{([^}]+)\}/g, function (match, symbol) {
            var cls = symbol.toLowerCase();
            // Hybrid {W/U} and phyrexian {W/P} collapse to a neutral chip
            // colored by their first color symbol.
            if (symbol.indexOf('/') !== -1) {
                cls = symbol.charAt(0).toLowerCase();
            }
            if (!/^[a-z0-9]+$/.test(cls)) cls = 'c';
            return '<span class="mc mc-' + cls + '">' + escapeHtml(symbol) + '</span>';
        });
    }

    /* ─── Utilities ─── */
    function copyTextToClipboard(text, onDone) {
        // ponytail: prefer the async Clipboard API, fall back to a hidden
        // textarea + execCommand for non-HTTPS self-hosted installs.
        function done() { if (onDone) onDone(); }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, function () { legacyCopy(); });
            return;
        }
        legacyCopy();

        function legacyCopy() {
            var ta = document.createElement('textarea');
            ta.value = text;
            ta.setAttribute('readonly', '');
            ta.style.position = 'fixed';
            ta.style.left = '-9999px';
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand('copy'); } catch (e) { /* ignore */ }
            document.body.removeChild(ta);
            done();
        }
    }

    function _fetchAsDataURI(url) {
        return fetch(url).then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.blob();
        }).then(function (blob) {
            return new Promise(function (resolve, reject) {
                var reader = new FileReader();
                reader.onload = function () { resolve(reader.result); };
                reader.onerror = function () { reject(new Error('read failed')); };
                reader.readAsDataURL(blob);
            });
        });
    }

    function escapeHtml(str) {
        // Pure string escape — equivalent to textContent → innerHTML for text
        // content (escapes & < >; quotes are left alone, escapeAttr handles
        // attribute contexts). Pure so it works in the QuickJS test harness.
        return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function escapeAttr(str) {
        return String(str).replace(/"/g, '&quot;').replace(/'/g, '&#39;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function safeColor(value) {
        // Tag colors come from user-editable JSON; only allow CSS hex colors.
        var color = String(value || '');
        return /^#[0-9a-fA-F]{3,8}$/.test(color) ? color : '#666';
    }

    function saveCurrentDeck() {
        if (!deck.name) {
            updateSaveStatus('unsaved', 'Name your deck to save');
            return;
        }
        needsSave = true;
        // Flush history events immediately (fire-and-forget)
        flushHistory();
        // Debounce saves — 600ms cooldown between writes
        if (saveTimer) clearTimeout(saveTimer);
        updateSaveStatus('saving', 'Saving…');
        saveTimer = setTimeout(function () {
            saveDeckToServer(deck);
        }, 600);
    }

    function updateHistoryBtnVisibility() {
        var btn = $('#deck-history-delete-btn');
        if (btn) btn.style.display = deck.name ? '' : 'none';
    }

    function updateHistoryLinks() {
        var link = $('#history-compare-link');
        if (!link) return;
        if (deck.name) {
            link.href = '/compare-decks?a=' + encodeURIComponent(deck.name);
        } else {
            link.href = '/compare-decks';
        }
    }

    function updateReviewTab() {
        var link = $('#deck-review-link');
        var deepLink = $('#deck-deep-dive-link');
        var deepHint = $('#deck-deep-dive-hint');
        var hint = $('#deck-review-hint');
        if (!link) return;
        if (deck.name) {
            link.href = '/deck-review?deck=' + encodeURIComponent(deck.name);
            if (deepLink) deepLink.href = '/deck-deep-dive?deck=' + encodeURIComponent(deck.name);
            if (deepHint) deepHint.textContent = 'Generate a deep dive report for "' + deck.name + '".';
            if (hint) hint.textContent = 'Review "' + deck.name + '" with the deterministic audit, candidate cards, and optional LLM report.';
        } else {
            link.href = '/deck-review';
            if (deepLink) deepLink.href = '/deck-deep-dive';
            if (deepHint) deepHint.textContent = 'Name and save the deck to generate a deep dive report.';
            if (hint) hint.textContent = 'Name and save the deck to open a review tied to its saved list.';
        }
    }

    function updateDeckNameInput() {
        var input = $('#deck-name');
        if (input && input !== document.activeElement) {
            input.value = deck.name;
            input.classList.toggle('unnamed', !deck.name);
        }
        updateHistoryBtnVisibility();
        if (deck.name) {
            updateSaveStatus('saved', 'Saved');
        } else {
            updateSaveStatus('unsaved', 'Name your deck to save');
        }
    }

    function toggleSection(header) {
        var body = header.nextElementSibling;
        var arrow = header.querySelector('.deck-section-arrow');
        if (body) {
            var hidden = body.style.display === 'none';
            body.style.display = hidden ? '' : 'none';
            if (arrow) arrow.textContent = hidden ? '▼' : '▶';
        }
    }

    /* ─── Card Lookup (server API) ─── */
    function lookupCardBySetNumber(setCode, number, callback) {
        fetch('/api/deck/card-lookup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ setCode: setCode, number: number }),
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (data.error) { callback(null, data.error); return; }
            callback(data, null);
        })
        .catch(function (err) { callback(null, err.message); });
    }

    function lookupCardByScryfallId(scryfallId, callback, cardName) {
        // The local database keeps only the latest printing of each card, so a
        // Scryfall image UUID often isn't an exact match. Sending the name from
        // the dropped image lets the server resolve the card by name without
        // needing a Scryfall API round-trip.
        var body = { scryfallId: scryfallId };
        if (cardName) body.name = cardName;
        fetch('/api/deck/lookup-by-uuid', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (data.error) { callback(null, data.error); return; }
            // Now look up full card data
            lookupCardBySetNumber(data.setCode, data.number, callback);
        })
        .catch(function (err) { callback(null, err.message); });
    }

    function lookupCardByName(name, callback) {
        fetch('/api/deck/lookup-by-name', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: name }),
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (data.error) { callback(null, data.error); return; }
            callback(data, null);
        })
        .catch(function (err) { callback(null, err.message); });
    }

    /* ─── Add Card to Deck (from any source) ─── */
    function addCardToDeck(cardData, to99) {
        var result = to99 ? deck.addCardTo99(cardData) : deck.addCard(cardData);
        if (result.error) {
            showToast(result.error);
            return;
        }
        renderAll();
        saveCurrentDeck();
        // Fetch prices so new card shows price immediately
        fetchPrices(function () {
            renderAll();
        });
        if (result.overflow) {
            showToast('Main deck full — added ' + cardData.name + ' to ' + result.section + '.', 3000);
        } else if (result.isCommander) {
            showToast('Commander set: ' + cardData.name);
        } else {
            showToast('Added: ' + cardData.name);
        }
    }

    /* ── Toast Notifications ─── */
    function showToast(message, duration) {
        var existing = document.querySelector('.deck-toast');
        if (existing) existing.remove();

        var toast = document.createElement('div');
        toast.className = 'deck-toast';
        toast.textContent = message;
        document.body.appendChild(toast);

        var dur = duration || 2000;
        setTimeout(function () {
            toast.style.opacity = '0';
            toast.style.transform = 'translateY(10px)';
            setTimeout(function () { toast.remove(); }, 300);
        }, dur);
    }

    /* ─── Search Panel ─── */
    function initSearch() {
        var form = $('#deck-search-form');
        if (!form) return;

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            searchParams = null;  // force fresh param build
            runDeckSearch();
        });

        // Sync color chips (Card Colors)
        $$('.deck-color-cb').forEach(function (cb) {
            cb.addEventListener('change', function () { syncDeckChips('deck-color-cb', 'deck-color'); });
        });

        // Sync CI chips
        $$('.deck-ci-cb').forEach(function (cb) {
            cb.addEventListener('change', function () { syncDeckChips('deck-ci-cb', 'deck-ci'); });
        });

        // Name autocomplete
        initDeckNameAutocomplete();

        // Reset button
        var resetBtn = $('#deck-search-reset');
        if (resetBtn) {
            resetBtn.addEventListener('click', function () {
                form.reset();
                // Also clear hidden inputs that form.reset() skips
                $('#deck-color').value = '';
                $('#deck-ci').value = '';
                // Clear active chip styling
                $$('.deck-color-cb, .deck-ci-cb').forEach(function (cb) {
                    var chip = cb.closest('.chip');
                    if (chip) chip.classList.remove('active');
                });
            });
        }

        // Chip click — toggle "active" class for visual feedback
        document.querySelectorAll('.color-chips.multi .chip').forEach(function (chip) {
            chip.addEventListener('click', function (e) {
                // Don't interfere with the checkbox's own click
                var cb = chip.querySelector('input[type=checkbox]');
                if (cb && e.target !== cb) {
                    // After the checkbox state changes, update active class
                    setTimeout(function () {
                        chip.classList.toggle('active', cb.checked);
                    }, 0);
                }
            });
        });

        // Per-page dropdown — re-fetch when changed
        var searchPerPage = $('#deck-search-per-page');
        if (searchPerPage) {
            searchPerPage.addEventListener('change', function () {
                if (searchParams) {
                    searchParams.set('per_page', searchPerPage.value);
                    runDeckSearch(1);
                }
            });
        }
    }

    function syncDeckChips(className, targetId) {
        var vals = [];
        $$('.' + className + ':checked').forEach(function (cb) { vals.push(cb.value); });
        var el = document.getElementById(targetId);
        if (el) el.value = vals.join('');
    }

    function initCommanderAutocomplete() {
        initToolAutocomplete('commander-search-input', 'commander-autocomplete-list', {
            onSelect: function (card) {
                lookupCardBySetNumber(card.setCode, card.number, function (fullCard, err) {
                    if (err) { showToast(err); return; }
                    if (!fullCard.isLegendary || !fullCard.isCreature) {
                        showToast('Commander must be a legendary creature.');
                        return;
                    }
                    if (!replaceCommander(fullCard)) return;
                    renderAll();
                    saveCurrentDeck();
                    showToast('Commander set: ' + fullCard.name);
                });
                document.getElementById('commander-search-input').value = '';
            }
        });
    }

    function initDeckNameAutocomplete() {
        initToolAutocomplete('deck-search-name', 'deck-name-autocomplete', {
            keepValue: true
        });
    }

    function buildDeckSearchParams(page) {
        // Pure-ish form serializer; exposed to the QuickJS harness.
        var params = new URLSearchParams();

        var q = $('#deck-search-q').value.trim();
        if (q) params.set('q', q);

        var name = $('#deck-search-name').value.trim();
        if (name) params.set('name', name);

        var oracle = $('#deck-search-oracle').value.trim();
        if (oracle) params.set('oracle', oracle);

        var typeLine = $('#deck-search-type').value.trim();
        if (typeLine) params.set('type_line', typeLine);

        var manaCost = $('#deck-search-mana_cost').value.trim();
        if (manaCost) params.set('mana_cost', manaCost);

        var keywords = $('#deck-search-keywords').value.trim();
        if (keywords) params.set('keywords', keywords);

        var color = $('#deck-color').value;
        if (color) {
            params.set('color', color);
            params.set('color_rule', $('#deck-color-rule').value);
        }

        var ci = $('#deck-ci').value;
        if (ci) {
            params.set('ci', ci);
            params.set('ci_rule', $('#deck-ci-rule').value);
        }

        var mv = $('#deck-mv').value.trim();
        if (mv) {
            params.set('mv', mv);
            params.set('mv_op', $('#deck-mv-op').value);
        }

        var powVal = $('#deck-pow').value.trim();
        if (powVal) {
            params.set('pow', powVal);
            params.set('pow_op', $('#deck-pow-op').value);
        }

        var touVal = $('#deck-tou').value.trim();
        if (touVal) {
            params.set('tou', touVal);
            params.set('tou_op', $('#deck-tou-op').value);
        }

        var loyVal = $('#deck-loy').value.trim();
        if (loyVal) {
            params.set('loy', loyVal);
            params.set('loy_op', $('#deck-loy-op').value);
        }

        $$('#deck-rarity-chips input:checked').forEach(function (cb) {
            params.append('rarity', cb.value);
        });

        var setCode = $('#deck-set').value.trim();
        if (setCode) params.set('set', setCode);

        var format = $('#deck-format').value;
        if (format) params.set('format', format);
        var legality = $('#deck-legality').value;
        if (legality) params.set('legality', legality);

        var perPageEl = $('#deck-search-per-page');
        if (perPageEl) params.set('per_page', perPageEl.value);
        if (page) params.set('page', page);
        return params;
    }

    function searchResultCardHtml(card) {
        var img = card.imageUrl
            ? '<img src="' + escapeAttr(card.imageUrl) + '" alt="' + escapeAttr(card.name) +
              '" loading="lazy" width="244" height="340">'
            : '<div class="card-placeholder">' + escapeHtml(card.name) + '</div>';
        var mana = card.manaCost
            ? '<div class="cell-mana">' + renderManaSymbols(card.manaCost) + '</div>'
            : '';
        return '<div class="card-cell" data-set-code="' + escapeAttr(card.setCode || '') +
            '" data-number="' + escapeAttr(card.number || '') + '">' +
            img +
            '<div class="cell-body">' +
                '<div class="cell-name">' + escapeHtml(card.name || '') + '</div>' +
                mana +
                '<div class="cell-type">' + escapeHtml(card.type || '') + '</div>' +
            '</div>' +
        '</div>';
    }

    function renderDeckSearchResults(data) {
        var grid = $('#deck-search-results');
        var count = $('#deck-search-count');
        if (grid) {
            if (data.cards && data.cards.length) {
                grid.innerHTML = data.cards.map(searchResultCardHtml).join('');
                makeCardsDraggable(grid);
            } else {
                grid.innerHTML = '<div>No cards found.</div>';
            }
        }
        if (count) {
            count.textContent = data.total + ' card' + (data.total === 1 ? '' : 's') + ' found';
        }
        searchTotalPages = data.total_pages || 0;
        searchPage = data.page || 1;
        renderSearchPagination();
    }

    function runDeckSearch(page) {
        page = page || 1;
        var params = searchParams
            ? new URLSearchParams(searchParams.toString())
            : buildDeckSearchParams(page);
        params.set('page', page);
        searchParams = new URLSearchParams(params.toString());

        var grid = $('#deck-search-results');
        var pagination = $('#deck-search-pagination');
        if (grid) grid.innerHTML = '<div class="panel-loading">Searching…</div>';
        if (pagination) pagination.innerHTML = '';

        fetch('/api/search?' + params.toString())
            .then(function (r) {
                if (!r.ok) throw new Error('Search failed');
                return r.json();
            })
            .then(renderDeckSearchResults)
            .catch(function () {
                if (grid) grid.innerHTML = '<div>Search failed. Try again.</div>';
            });
    }

    function renderSearchPagination() {
        var container = $('#deck-search-pagination');
        if (!container) return;
        if (searchTotalPages <= 1) { container.innerHTML = ''; return; }

        var html = '';
        if (searchPage > 1) {
            html += '<button class="page prev" onclick="window._goSearchPage(' + (searchPage - 1) + ')">← Previous</button>';
        } else {
            html += '<span class="page prev disabled">← Previous</span>';
        }
        html += '<span class="page-indicator">Page ' + searchPage + ' of ' + searchTotalPages + '</span>';
        if (searchPage < searchTotalPages) {
            html += '<button class="page next" onclick="window._goSearchPage(' + (searchPage + 1) + ')">Next →</button>';
        } else {
            html += '<span class="page next disabled">Next →</span>';
        }
        container.innerHTML = html;
    }

    // Expose page navigation for inline onclick
    window._goSearchPage = function (page) {
        runDeckSearch(page);
        var grid = $('#deck-search-results');
        if (grid) grid.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    };

    /* ─── Similarity Inline ─── */
    function fetchSimilarResults(page) {
        page = page || 1;
        if (!similarCardUrl) return;

        var grid = $('#deck-similar-results');
        var count = $('#deck-similar-count');
        var pagination = $('#deck-similar-pagination');
        if (grid) grid.innerHTML = '<div class="panel-loading">Loading…</div>';
        if (pagination) pagination.innerHTML = '';

        var perPageEl = $('#deck-similar-per-page');
        var perPage = perPageEl ? perPageEl.value : '30';
        fetch(similarCardUrl + '?page=' + page + '&per_page=' + perPage)
            .then(function (r) { return r.text(); })
            .then(function (html) {
                var parser = new DOMParser();
                var doc = parser.parseFromString(html, 'text/html');

                // Extract card grid (the second one, which is "All Results")
                var grids = doc.querySelectorAll('.card-grid');
                var resultGrid = grids.length > 1 ? grids[1] : grids[0];

                var resultCount = doc.querySelector('.result-count');
                var pageIndicator = doc.querySelector('.pagination .page-indicator');

                if (grid) {
                    if (resultGrid) {
                        grid.innerHTML = resultGrid.innerHTML;
                        makeCardsDraggable(grid);
                    } else {
                        grid.innerHTML = '<div>No similar cards found.</div>';
                    }
                }
                if (count) {
                    count.textContent = resultCount ? resultCount.textContent : '';
                }

                if (pageIndicator) {
                    var m = pageIndicator.textContent.match(/of\s+(\d+)/);
                    similarTotalPages = m ? parseInt(m[1], 10) : 0;
                } else {
                    similarTotalPages = 0;
                }
                similarPage = page;
                renderSimilarPagination();
            })
            .catch(function () {
                if (grid) grid.innerHTML = '<div>Similarity search failed. Try again.</div>';
            });
    }

    function renderSimilarPagination() {
        var container = $('#deck-similar-pagination');
        if (!container) return;
        if (similarTotalPages <= 1) { container.innerHTML = ''; return; }

        var html = '';
        if (similarPage > 1) {
            html += '<button class="page prev" onclick="window._goSimilarPage(' + (similarPage - 1) + ')">← Previous</button>';
        } else {
            html += '<span class="page prev disabled">← Previous</span>';
        }
        html += '<span class="page-indicator">Page ' + similarPage + ' of ' + similarTotalPages + '</span>';
        if (similarPage < similarTotalPages) {
            html += '<button class="page next" onclick="window._goSimilarPage(' + (similarPage + 1) + ')">Next →</button>';
        } else {
            html += '<span class="page next disabled">Next →</span>';
        }
        container.innerHTML = html;
    }

    window._goSimilarPage = function (page) {
        fetchSimilarResults(page);
        var grid = $('#deck-similar-results');
        if (grid) grid.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    };

    /* ─── Commander Eval Inline ─── */
    function loadEvalInline(url) {
        var container = $('#deck-eval-container');
        var iframe = $('#deck-eval-iframe');
        if (!container || !iframe) return;

        iframe.src = url + '?embed=1';
        container.hidden = false;
    }

    /* ─── Make Cards Draggable ─── */
    function makeCardsDraggable(container) {
        if (!container) return;
        container.querySelectorAll('.card-cell').forEach(function (cell) {
            cell.setAttribute('draggable', 'true');

            // Prevent child images from starting their own native drag
            cell.querySelectorAll('img').forEach(function (img) {
                img.setAttribute('draggable', 'false');
            });

            cell.addEventListener('dragstart', function (e) {
                var setCode = cell.dataset.setCode;
                var number = cell.dataset.number;

                // Set drag data
                e.dataTransfer.setData('text/plain', '');
                e.dataTransfer.setData('application/mtg-card', JSON.stringify({
                    setCode: setCode,
                    number: number,
                }));

                e.dataTransfer.effectAllowed = 'copy';

                // Also set URL for Scryfall-like drops
                e.dataTransfer.setData('text/uri-list', window.location.origin + '/card/' + setCode + '/' + number);
            });
        });
    }

    /* ── Deck Card Row Drag (move between sections) ── */
    function makeDeckCardRowsDraggable() {
        // Make deck card rows (main + sections) draggable for inter-section moves
        $$('.deck-card-row').forEach(function (row) {
            row.setAttribute('draggable', 'true');

            row.addEventListener('dragstart', function (e) {
                var setCode = row.dataset.setCode;
                var number = row.dataset.number;
                var uuid = row.dataset.uuid;
                var sectionName = row.dataset.sectionName || '';
                var cardText = row.querySelector('.card-name-text');
                var cardName = cardText ? cardText.textContent : '';

                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('application/mtg-card-move', JSON.stringify({
                    setCode: setCode,
                    number: number,
                    uuid: uuid,
                    sourceSection: sectionName,
                    cardName: cardName,
                }));

                // Also set the general mtg-card for fallback resolution
                e.dataTransfer.setData('application/mtg-card', JSON.stringify({
                    setCode: setCode,
                    number: number,
                }));

                // Set text for external compat
                e.dataTransfer.setData('text/plain', cardName);

                // Visual feedback
                row.classList.add('dragging');
            });

            row.addEventListener('dragend', function () {
                row.classList.remove('dragging');
                // Remove drop-active from all zones
                $$('.drop-active').forEach(function (el) { el.classList.remove('drop-active'); });
            });
        });
    }

    /* ── Card Move Resolver ── */
    function handleCardDrop(dataTransfer, targetSection, onComplete) {
        // targetSection: '' = main deck, string = section name, 'commander' = commander slot
        var isCommander = targetSection === 'commander';

        // First check if this is a move (from one deck zone to another)
        var moveData = dataTransfer.getData('application/mtg-card-move');
        if (moveData) {
            try {
                var parsed = JSON.parse(moveData);
                var fromSection = parsed.sourceSection;  // '' = main deck

                // Same source and target — no-op
                if (fromSection === targetSection) {
                    onComplete({ skipped: true });
                    return;
                }

                // Find the card object in the source
                var card = null;
                if (fromSection) {
                    var section = deck.sections[fromSection];
                    if (section) card = section.find(function (c) { return c.uuid === parsed.uuid; });
                } else {
                    card = deck.cards.find(function (c) { return c.uuid === parsed.uuid; });
                }

                if (!card) {
                    // Card not found in source — fall back to lookup
                    lookupCardBySetNumber(parsed.setCode, parsed.number, function (resolved, err) {
                        if (err) { onComplete({ error: err }); return; }
                        if (isCommander) {
                            finishCommanderMove(resolved, fromSection, onComplete);
                        } else {
                            finishMove(resolved, fromSection, targetSection, onComplete);
                        }
                    });
                    return;
                }

                if (isCommander) {
                    finishCommanderMove(card, fromSection, onComplete);
                } else {
                    finishMove(card, fromSection, targetSection, onComplete);
                }
                return;
            } catch (e) { /* fall through to copy mode */ }
        }

        // Copy mode — resolve card from search results (no sourceSection)
        var mtgData = dataTransfer.getData('application/mtg-card');
        if (mtgData) {
            try {
                var p = JSON.parse(mtgData);
                lookupCardBySetNumber(p.setCode, p.number, function (card, err) {
                    if (err) { onComplete({ error: err }); return; }
                    finishCopy(card, targetSection, onComplete);
                });
                return;
            } catch (e) { /* fall through */ }
        }

        // Scryfall UUID fallback (external image / file drops)
        var scryfallId = _extractScryfallIdFromTransfer(dataTransfer);
        if (scryfallId) {
            var droppedName = _extractCardNameFromTransfer(dataTransfer);
            lookupCardByScryfallId(scryfallId, function (card, err) {
                if (err) { onComplete({ error: err }); return; }
                finishCopy(card, targetSection, onComplete);
            }, droppedName);
            return;
        }

        onComplete({ error: 'Could not identify a card from that drop.' });
    }

    function finishMove(card, fromSection, toSection, onComplete) {
        var result = deck.moveCardBetweenSections(card, fromSection, toSection);
        if (result.error) {
            onComplete({ error: result.error });
            return;
        }
        renderAll();
        saveCurrentDeck();
        onComplete({ ok: true, cardName: card.name, moved: true, from: fromSection, to: toSection });
    }

    function finishCommanderMove(card, fromSection, onComplete) {
        // Validate legendary creature
        if (!card.isLegendary || !card.isCreature) {
            onComplete({ error: 'Commander must be a legendary creature.' });
            return;
        }
        // Remove from source
        if (fromSection) {
            deck.removeFromSection(fromSection, card.uuid);
        } else {
            deck.removeCard(card.uuid);
        }
        // The same card could also have a main-deck copy (e.g. promoted from
        // the 99 via the commander picker). Drop it so it is only counted once.
        deck._removeMainCard(card.uuid);
        // If there's an existing commander, move it to main/where this card came from
        if (deck.commander) {
            var oldCommander = Object.assign({}, deck.commander, { quantity: 1, tags: [] });
            recordHistoryEvent('remove', deck.commander, 'commander');
            if (fromSection) {
                var source = deck.sections[fromSection] || [];
                if (!source.find(function (c) { return c.uuid === oldCommander.uuid; })) {
                    source.push(oldCommander);
                }
                recordHistoryEvent('add', oldCommander, fromSection);
            } else {
                // The old commander may already have a copy in the 99.
                if (!deck.cards.find(function (c) { return c.uuid === oldCommander.uuid; })) {
                    deck.cards.push(oldCommander);
                }
                recordHistoryEvent('add', oldCommander, 'main');
            }
        }
        deck.commander = Object.assign({}, card, { quantity: 1 });
        recordHistoryEvent('add', card, 'commander');
        renderAll();
        saveCurrentDeck();
        onComplete({ ok: true, cardName: card.name, moved: true, from: fromSection, to: 'commander' });
    }

    function replaceCommander(card) {
        /* Explicitly confirm replacing an existing commander. The previous
           code assigned deck.commander directly in two paths, silently
           dropping the old commander from the deck. */
        if (!card) return false;
        if (deck.commander && deck.commander.uuid !== card.uuid) {
            if (!window.confirm(
                'Replace commander "' + deck.commander.name + '" with "' +
                card.name + '"? The old commander will be removed.'
            )) {
                return false;
            }
            recordHistoryEvent('remove', deck.commander, 'commander');
        }
        // Promoting a card that is already in the 99 must remove that copy,
        // otherwise it appears in the creature list and counts twice.
        deck._removeMainCard(card.uuid);
        deck.commander = Object.assign({}, card, { quantity: 1 });
        recordHistoryEvent('add', card, 'commander');
        return true;
    }

    function finishCopy(card, targetSection, onComplete) {
        if (targetSection === 'commander') {
            if (!card.isLegendary || !card.isCreature) {
                onComplete({ error: 'Commander must be a legendary creature.' });
                return;
            }
            if (!replaceCommander(card)) {
                onComplete({ skipped: true });
                return;
            }
            renderAll();
            saveCurrentDeck();
            onComplete({ ok: true, cardName: card.name, isCommander: true });
            return;
        }

        if (targetSection) {
            var result = deck.addToSection(targetSection, card);
            if (result.error) {
                onComplete({ error: result.error });
                return;
            }
            renderAll();
            saveCurrentDeck();
            onComplete({ ok: true, cardName: card.name });
            return;
        }

        // Copy to main deck (overflows to the configured section when full)
        var mainResult = deck.addCardTo99(card);
        if (mainResult.error) {
            onComplete({ error: mainResult.error });
            return;
        }
        renderAll();
        saveCurrentDeck();
        onComplete({
            ok: true,
            cardName: card.name,
            overflow: !!mainResult.overflow,
            section: mainResult.section
        });
    }

    /* ── Drop Zone ── */
    function initDropZones() {
        // Deck panel drop zone (main deck)
        var deckPanel = $('.deck-builder-panel .panel-body');
        var commanderSlot = $('#commander-slot');

        if (deckPanel) {
            setupDropZone(deckPanel, function (onComplete) {
                return function (dataTransfer) {
                    handleCardDrop(dataTransfer, '', onComplete);
                };
            });
        }

        if (commanderSlot) {
            setupDropZone(commanderSlot, function (onComplete) {
                return function (dataTransfer) {
                    handleCardDrop(dataTransfer, 'commander', onComplete);
                };
            });
        }

        initSectionDropZones();
    }

    function initSectionDropZones() {
        // Custom section bodies are drop zones — re-initialized after each render
        $$('#custom-sections .custom-section-body').forEach(function (body) {
            var sectionName = body.dataset.sectionName;
            if (!sectionName) return;

            setupDropZone(body, function (onComplete) {
                return function (dataTransfer) {
                    handleCardDrop(dataTransfer, sectionName, onComplete);
                };
            });
        });
    }

    function registerDropZone(element, reset) {
        element.setAttribute('data-drop-zone', '');
        element.__resetDropZone = reset;
    }

    function resetAllDropZones() {
        // Nested drop zones stop propagation on drop, so the outer deck panel
        // can otherwise keep its .drop-active class (and drag counter) forever.
        $$('[data-drop-zone]').forEach(function (element) {
            if (typeof element.__resetDropZone === 'function') {
                element.__resetDropZone();
            } else {
                element.classList.remove('drop-active');
            }
        });
    }

    function initDropZoneCleanup() {
        document.addEventListener('drop', resetAllDropZones, true);
        document.addEventListener('dragend', resetAllDropZones, true);
        window.addEventListener('dragleave', function (e) {
            if (!e.relatedTarget) resetAllDropZones();
        });
        window.addEventListener('blur', resetAllDropZones);
    }

    function setupDropZone(element, makeHandler) {
        var dragCounter = 0;
        registerDropZone(element, function () {
            dragCounter = 0;
            element.classList.remove('drop-active');
        });

        element.addEventListener('dragenter', function (e) {
            e.preventDefault();
            dragCounter++;
            element.classList.add('drop-active');
        });

        element.addEventListener('dragover', function (e) {
            e.preventDefault();
        });

        element.addEventListener('dragleave', function () {
            dragCounter--;
            if (dragCounter === 0) {
                element.classList.remove('drop-active');
            }
        });

        element.addEventListener('drop', function (e) {
            e.preventDefault();
            e.stopPropagation();  // prevent commander drop from firing deck panel handler
            dragCounter = 0;
            element.classList.remove('drop-active');

            var handler = makeHandler(function onComplete(result) {
                if (!result) return;
                if (result.skipped) return;
                if (result.error) {
                    showToast(result.error);
                    return;
                }
                if (result.overflow) {
                    showToast(
                        'Main deck full — added ' + result.cardName + ' to ' +
                        (result.section || DEFAULT_OVERFLOW_SECTION) + '.',
                        3000
                    );
                } else if (result.moved) {
                    var fromLabel = result.from ? '"' + result.from + '"' : 'main deck';
                    var toLabel = result.to ? '"' + result.to + '"' : 'main deck';
                    showToast('Moved ' + result.cardName + ' from ' + fromLabel + ' to ' + toLabel);
                } else if (result.cardName) {
                    if (result.isCommander) {
                        showToast('Commander set: ' + result.cardName);
                    } else {
                        showToast('Added: ' + result.cardName);
                    }
                }
            });

            handler(e.dataTransfer);
        });
    }

    /* ─── Shared Scryfall ID helpers ─── */
    function _extractScryfallId(str) {
        var m = str.match(/([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})/i);
        return m ? m[1] : null;
    }

    function _extractScryfallIdFromTransfer(dataTransfer) {
        // Scryfall image URLs carry the printing UUID in the path. Prefer an ID
        // found in an image URL so an unrelated UUID elsewhere in the drag
        // payload can't win the plain-regex match.
        var sources = [
            dataTransfer.getData('text/uri-list'),
            dataTransfer.getData('text/html'),
            dataTransfer.getData('text/plain')
        ];
        for (var i = 0; i < sources.length; i++) {
            if (!sources[i]) continue;
            var imgMatch = sources[i].match(
                /cards\.scryfall\.io\/[^"'\s]*?\/([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})/i
            );
            if (imgMatch) return imgMatch[1];
        }
        for (var j = 0; j < sources.length; j++) {
            if (!sources[j]) continue;
            var id = _extractScryfallId(sources[j]);
            if (id) return id;
        }
        // Try file names
        if (dataTransfer.files && dataTransfer.files.length > 0) {
            var id3 = _extractScryfallId(dataTransfer.files[0].name);
            if (id3) return id3;
        }
        return null;
    }

    function _cleanDroppedCardName(value) {
        if (!value) return '';
        return String(value)
            .replace(/<[^>]*>/g, ' ')
            .replace(/&amp;/g, '&')
            .replace(/&quot;/g, '"')
            .replace(/&#39;/g, "'")
            .replace(/&lt;/g, '<')
            .replace(/&gt;/g, '>')
            .replace(/\s+/g, ' ')
            .trim()
            // Scryfall image titles look like "Lightning Bolt (The Zeta Set #184)".
            .replace(/\s+\([^()]*(?:#\d+)[^()]*\)\s*$/, '')
            .trim();
    }

    function _extractCardNameFromTransfer(dataTransfer) {
        // Browser drags from Scryfall include the image's alt/title text, which
        // is the card name plus a "(Set #number)" suffix. This is only a hint
        // for the UUID fallback; failure is harmless.
        var html = dataTransfer.getData('text/html');
        if (html) {
            var imgTag = html.match(/<img\b[^>]*>/i);
            var tag = imgTag ? imgTag[0] : html;
            var attr = tag.match(/(?:alt|title)\s*=\s*["']([^"']*)["']/i);
            if (attr) {
                var name = _cleanDroppedCardName(attr[1]);
                if (name) return name;
            }
        }
        var plain = dataTransfer.getData('text/plain');
        if (plain && plain.indexOf('://') === -1 && plain.indexOf('<') === -1) {
            return _cleanDroppedCardName(plain);
        }
        return '';
    }

    /* ─── Global: make .card-cell draggable everywhere ─── */
    function enableGlobalDrag() {
        // This runs on the deck builder page and makes card-cell elements
        // inside the search results panel draggable.
        var observer = new MutationObserver(function () {
            makeCardsDraggable($('#deck-search-results'));
        });
        var grid = $('#deck-search-results');
        if (grid) {
            observer.observe(grid, { childList: true, subtree: true });
        }
    }

    /* ─── Button Handlers ─── */
    function initButtons() {

        // Export (dropdown: text list, JSON backup, presentation HTML)
        var exportBtn = $('#deck-export-btn');
        if (exportBtn) {
            exportBtn.addEventListener('click', function (e) {
                e.stopPropagation();  // keep the click from reaching ContextMenu's document-close handler

                function exportJson() {
                    var data = deck.toExport();
                    var json = JSON.stringify(data, null, 2);
                    var blob = new Blob([json], { type: 'application/json' });
                    var url = URL.createObjectURL(blob);
                    var a = document.createElement('a');
                    a.href = url;
                    var fileName = (deck.name || 'deck').replace(/[^a-zA-Z0-9]/g, '-').toLowerCase();
                    a.download = fileName + '.json';
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    URL.revokeObjectURL(url);
                    showToast('Deck exported as ' + a.download);
                }

                function exportText() {
                    var hasSections = deck.sections && Object.keys(deck.sections).some(function (k) {
                        return (deck.sections[k] || []).length > 0;
                    });
                    if (deck.getTotalCount() === 0 && !hasSections) {
                        showToast('Deck is empty.');
                        return;
                    }
                    copyTextToClipboard(deck.toTextExport(), function () {
                        showToast('Deck list copied to clipboard.');
                    });
                }

                function exportPresentation() {
                    if (!deck.commander) {
                        showToast('Add a commander first.');
                        return;
                    }

                    exportBtn.disabled = true;
                    showToast('Generating presentation…');

                    // Collect unique image URLs to inline (commander normal +
                    // outline example cards small).
                    var jobs = [];  // [{ key: 'size:id', url }]
                    var seen = {};

                    function addJob(size, card) {
                        if (!card || !card.scryfallId) return;
                        var key = size + ':' + card.scryfallId;
                        if (seen[key]) return;
                        seen[key] = true;
                        var url = size === 'small' && card.imageUrl
                            ? card.imageUrl.replace('/normal/', '/small/')
                            : (card.imageUrl || '/img/' + size + '/front/' + card.scryfallId[0] + '/' + card.scryfallId[1] + '/' + card.scryfallId + '.jpg');
                        jobs.push({ key: key, url: url });
                    }

                    addJob('normal', deck.commander);
                    deck.ensureOutline().forEach(function (sec) {
                        (sec.cards || []).forEach(function (c) {
                            addJob('small', c);
                            addJob('normal', c);  // enlarged image for the click-to-view modal
                        });
                    });

                    Promise.all(jobs.map(function (job) {
                        return _fetchAsDataURI(job.url).then(function (dataURI) {
                            return { key: job.key, dataURI: dataURI };
                        }).catch(function () {
                            return { key: job.key, dataURI: '' };
                        });
                    })).then(function (results) {
                        var map = {};
                        results.forEach(function (r) { if (r && r.dataURI) map[r.key] = r.dataURI; });

                        var html = deck.toPresentationHTML(function (size, scryfallId) {
                            return map[size + ':' + scryfallId] || '';
                        });

                        var blob = new Blob([html], { type: 'text/html' });
                        var url = URL.createObjectURL(blob);
                        var a = document.createElement('a');
                        a.href = url;
                        var fileName = (deck.name || 'deck').replace(/[^a-zA-Z0-9]/g, '-').toLowerCase();
                        a.download = fileName + '-presentation.html';
                        document.body.appendChild(a);
                        a.click();
                        document.body.removeChild(a);
                        URL.revokeObjectURL(url);
                        showToast('Presentation exported as ' + a.download);
                    }).catch(function () {
                        showToast('Presentation export failed.');
                    }).then(function () {
                        exportBtn.disabled = false;
                    });
                }

                function exportRemovalReport() {
                    var report = deck.removalReportData();
                    if (report.cutCount === 0) {
                        showToast('Mark at least one card for removal first.');
                        return;
                    }

                    exportBtn.disabled = true;
                    showToast('Generating removal report…');

                    var jobs = [];
                    var seen = {};
                    function addJob(card) {
                        if (!card || !card.scryfallId) return;
                        var key = 'normal:' + card.scryfallId;
                        if (seen[key]) return;
                        seen[key] = true;
                        var url = card.imageUrl ||
                            '/img/normal/front/' + card.scryfallId[0] + '/' +
                            card.scryfallId[1] + '/' + card.scryfallId + '.jpg';
                        jobs.push({ key: key, url: url });
                    }
                    report.groups.forEach(function (group) {
                        group.cuts.forEach(function (entry) { addJob(entry.card); });
                        group.replacements.forEach(function (entry) { addJob(entry.card); });
                    });

                    Promise.all(jobs.map(function (job) {
                        return _fetchAsDataURI(job.url).then(function (dataURI) {
                            return { key: job.key, dataURI: dataURI };
                        }).catch(function () {
                            return { key: job.key, dataURI: '' };
                        });
                    })).then(function (results) {
                        var map = {};
                        results.forEach(function (r) { if (r && r.dataURI) map[r.key] = r.dataURI; });

                        var html = deck.toRemovalReportHTML(function (size, scryfallId) {
                            return map[size + ':' + scryfallId] || '';
                        });
                        var blob = new Blob([html], { type: 'text/html' });
                        var url = URL.createObjectURL(blob);
                        var a = document.createElement('a');
                        a.href = url;
                        var fileName = (deck.name || 'deck').replace(/[^a-zA-Z0-9]/g, '-').toLowerCase();
                        a.download = fileName + '-removal-report.html';
                        document.body.appendChild(a);
                        a.click();
                        document.body.removeChild(a);
                        URL.revokeObjectURL(url);
                        showToast('Removal report exported as ' + a.download);
                    }).catch(function () {
                        showToast('Removal report export failed.');
                    }).then(function () {
                        exportBtn.disabled = false;
                    });
                }

                var rect = exportBtn.getBoundingClientRect();
                ContextMenu.show(rect.left, rect.bottom + 4, [
                    { label: 'Presentation HTML', action: exportPresentation },
                    { label: 'Removal / Replacement HTML', action: exportRemovalReport },
                    { label: 'Text (Moxfield / Archidekt)', action: exportText },
                    { label: 'JSON (backup)', action: exportJson }
                ]);
            });
        }

        // Text Import
        initTextImport();

        // Clear
        var clearBtn = $('#deck-clear-btn');
        if (clearBtn) {
            clearBtn.addEventListener('click', function () {
                var hasSections = deck.sections && Object.keys(deck.sections).some(function (k) {
                    return (deck.sections[k] || []).length > 0;
                });
                if (deck.getTotalCount() === 0 && !deck.commander && !hasSections) {
                    showToast('Deck is already empty.');
                    return;
                }
                if (!confirm('Clear the entire deck? This cannot be undone.')) return;
                deck.clear();
                handSimAddedCards = [];
                handSimRemovedCards = [];
                handSimTagSelection = {};
                resetHandSimResults();
                $('#deck-name').value = '';
                renderAll();
                saveCurrentDeck();
                showToast('Deck cleared.');
            });
        }

        // Deck name input — auto-save on input and update status
        var nameInput = $('#deck-name');
        if (nameInput) {
            nameInput.addEventListener('input', function () {
                var trimmed = nameInput.value.trim();
                deck.name = trimmed;
                nameInput.classList.toggle('unnamed', !trimmed);
                if (!trimmed) {
                    updateSaveStatus('unsaved', 'Name your deck to save');
                } else {
                    updateSaveStatus('saving', 'Saving…');
                }
            });
            nameInput.addEventListener('blur', function () {
                if (deck.name) saveCurrentDeck();
            });
        }
    }

    /* ─── Load Saved Deck (from server by name) ─── */
    function loadSavedDeckByName(name) {
        if (!name) return;
        var data = loadDeckFromServer(name);
        if (!data) return;
        deck.fromImport(data);
        deck.name = data.name || name;
        deck._savedName = deck.name;
        updateHistoryBtnVisibility();
        handSimAddedCards = [];
        handSimRemovedCards = [];
        handSimTagSelection = {};
        resetHandSimResults();
        deckPowerProfile = null;
        deckPowerSim = null;
        renderPowerIntent(true);

        // Render deck UI immediately — don't wait for network calls
        $('#deck-name').value = deck.name;
        renderAll();
        restoreEvalData();
        checkHistoryReminder();
        if (cachedGuidelineTemplates.length > 0) {
            populateGuidelineSelects();
        }

        // Then recover scryfallIds in the background; re-render when prices arrive
        recoverMissingScryfallIds(function () {
            if (deck.name) {
                fetchPrices(function () {
                    renderAll();
                });
            }
        });
    }

    /* ─── ScryfallId Recovery ─── */
    function recoverMissingScryfallIds(onComplete) {
        // Collect all cards with missing/empty scryfallId
        var toRecover = [];  // [{ setCode, number, cardRef }]

        function collect(card, cardRef) {
            if (card && card.setCode && card.number && !card.scryfallId) {
                toRecover.push({ setCode: card.setCode, number: card.number, cardRef: cardRef });
            }
        }

        if (deck.commander) {
            collect(deck.commander, deck.commander);
        }

        deck.cards.forEach(function (c) { collect(c, c); });

        if (deck.sections) {
            Object.keys(deck.sections).forEach(function (key) {
                (deck.sections[key] || []).forEach(function (c) { collect(c, c); });
            });
        }

        if (toRecover.length === 0) {
            onComplete();
            return;
        }

        fetch('/api/deck/cards/enrich', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ cards: toRecover }),
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (data.enriched && data.enriched.length > 0) {
                // Build lookup: setCode|number -> scryfallId
                var lookup = {};
                data.enriched.forEach(function (e) {
                    lookup[e.setCode + '|' + e.number] = e.scryfallId;
                });
                // Patch scryfallIds back into cards
                toRecover.forEach(function (item) {
                    var key = item.setCode + '|' + item.number;
                    if (lookup[key]) {
                        item.cardRef.scryfallId = lookup[key];
                    }
                });
                // Persist the repaired deck
                saveDeckToServer(deck);
            }
        })
        .catch(function () { /* recovery failed — prices won't work, but deck still loads */ })
        .finally(function () {
            onComplete();
        });
    }

    /* Push stored evalData to server cache so the iframe can re-render it */
    function restoreEvalData() {
        if (!deck.evalData || !deck.commander) return;
        var payload = JSON.stringify({
            evalData: deck.evalData
        });
        // Restore into the eval cache so the iframe has data when opened
        fetch('/card/' + deck.commander.setCode + '/' + deck.commander.number + '/eval/restore', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: payload,
        })
        .then(function (r) { return r.json(); })
        .then(function () {
            // Pre-load the eval iframe so it's ready when the user opens the tab
            loadEvalInline('/card/' + deck.commander.setCode + '/' + deck.commander.number + '/eval');
        })
        .catch(function () { /* no-op if eval is unavailable */ });
    }

    /* ─── Add-to-Deck buttons on card panel ─── */
    function enableCardPanelAddToDeck() {
        // Inject an "Add to Deck" button into the card detail side panel
        // when it's opened. We hook into the openPanel callback via MutationObserver.
        var panel = $('#card-panel-sheet');
        if (!panel) return;

        var observer = new MutationObserver(function () {
            var addBtn = panel.querySelector('.btn-add-to-deck');
            if (addBtn) return; // already added

            // Find the card header area
            var header = panel.querySelector('.card-header');
            if (!header) return;

            var setCode = header.dataset.setCode || panel.dataset.setCode;
            var number = header.dataset.number || panel.dataset.number;

            // Extract from the card-panel-body if present
            var body = panel.querySelector('.card-panel-body');
            if (!body) return;

            // The card data is in the template — we need setCode and number from the URL or data attrs
            var currentUrl = window.location.pathname;
            var match = currentUrl.match(/\/card\/([^\/]+)\/([^\/]+)/);
            if (!match) return;
            var sc = match[1];
            var num = match[2];

            var btn = document.createElement('button');
            btn.className = 'btn-add-to-deck';
            btn.textContent = '+ Add to Deck';
            btn.title = 'Add this card to your deck';
            btn.addEventListener('click', function () {
                lookupCardBySetNumber(sc, num, function (card, err) {
                    if (err) { showToast(err); return; }
                    // This button never represents the commander slot; force
                    // the 99 so a legendary creature does not hit the
                    // "commander already filled" error.
                    addCardToDeck(card, true);
                });
            });

            // Insert after the card header
            var meta = body.querySelector('.card-meta-info');
            if (meta) {
                meta.parentNode.insertBefore(btn, meta);
            } else {
                body.appendChild(btn);
            }
        });

        observer.observe(panel, { childList: true, subtree: true });
    }

    /* ─── Card Context Menu (move between sections) ─── */
    function initCardContextMenus() {
        // Right-click a deck card row → "Move to ▸ <section|Main Deck>".
        // Main rows and section rows both carry data-uuid; section rows also
        // carry data-section-name (main rows omit it → '' = main deck).
        document.addEventListener('contextmenu', function (e) {
            var row = e.target.closest('.deck-card-row');
            if (!row) return;

            var uuid = row.dataset.uuid;
            if (!uuid) return;

            var sourceSection = row.dataset.sectionName || '';
            var card = null;
            if (sourceSection) {
                var section = deck.sections[sourceSection];
                if (section) card = section.find(function (c) { return c.uuid === uuid; });
            } else {
                card = deck.cards.find(function (c) { return c.uuid === uuid; });
            }
            if (!card) return;

            e.preventDefault();

            // Hide any hover preview so it doesn't linger behind the menu, and
            // cancel its pending 250ms show-timer (a right-click can beat the
            // timer, re-showing the preview after the menu opens).
            if (hoverTimeout) { clearTimeout(hoverTimeout); hoverTimeout = null; }
            hoverActiveRow = null;
            if (hoverPreviewEl) hoverPreviewEl.style.display = 'none';

            var targets = [{ label: 'Main Deck', action: function () {
                if (sourceSection === '') return;
                finishMove(card, sourceSection, '', function (result) { onMoveResult(result); });
            } }];

            Object.keys(deck.sections || {}).forEach(function (name) {
                if (name === sourceSection) return; // same-section move is a no-op
                targets.push({ label: name, action: function () {
                    finishMove(card, sourceSection, name, function (result) { onMoveResult(result); });
                } });
            });

            if (targets.length === 1) {
                // No other destinations — still show a disabled hint.
                targets = [{ label: 'No other sections', disabled: true }];
            }

            ContextMenu.show(e.clientX, e.clientY, [
                {
                    label: card.markedForRemoval ? 'Clear removal mark' : 'Mark for removal',
                    action: function () { toggleRemovalMark(uuid, sourceSection, card); }
                },
                { type: 'sep' },
                { label: 'Note', action: function () { openNoteEditor(uuid, sourceSection); } },
                { label: 'Move to', children: targets }
            ]);
        });

        function toggleRemovalMark(uuid, sectionName, card) {
            var marked = !card.markedForRemoval;
            var result = deck.setRemovalMark(uuid, sectionName, marked);
            if (result.error) { showToast(result.error); return; }
            renderAll();
            saveCurrentDeck();
            showToast(marked
                ? 'Marked for removal: ' + card.name
                : 'Cleared removal mark: ' + card.name);
        }

        function onMoveResult(result) {
            if (!result) return;
            if (result.error) { showToast(result.error); return; }
            var toLabel = result.to ? '"' + result.to + '"' : 'main deck';
            showToast('Moved ' + result.cardName + ' to ' + toLabel);
        }
    }

    /* ─── Card Note Editor ─── */
    function openNoteEditor(uuid, sectionName) {
        // Open a modal textarea to edit a single card's note ('' = main deck).
        // The note is stored on the card object and persisted with the deck.
        var overlay = $('#card-note-overlay');
        var textarea = $('#card-note-textarea');
        var titleEl = $('#card-note-title');
        if (!overlay || !textarea) return;

        // Resolve the card (main deck vs. named section) to seed the editor.
        var card = null;
        if (sectionName) {
            var section = deck.sections[sectionName];
            if (section) card = section.find(function (c) { return c.uuid === uuid; });
        } else {
            card = deck.cards.find(function (c) { return c.uuid === uuid; });
        }
        if (!card) { showToast('Card not found.'); return; }

        if (titleEl) titleEl.textContent = 'Note — ' + card.name;
        textarea.value = card.note || '';

        overlay.hidden = false;
        overlay.classList.add('open');
        textarea.focus();

        function save() {
            var result = deck.setCardNote(uuid, sectionName, textarea.value);
            if (result.error) { showToast(result.error); return; }
            overlay.classList.remove('open');
            overlay.hidden = true;
            renderAll();
            saveCurrentDeck();
            showToast(card.name + ' note saved.');
        }

        function cancel() {
            overlay.classList.remove('open');
            overlay.hidden = true;
        }

        var saveBtn = $('#card-note-save');
        var cancelBtn = $('#card-note-cancel');
        // Rebind on each open so a stale handler can't reference a previous card.
        if (saveBtn) saveBtn.onclick = save;
        if (cancelBtn) cancelBtn.onclick = cancel;

        overlay.onclick = function (e) {
            if (e.target === overlay) cancel();
        };

        textarea.onkeydown = function (e) {
            if (e.key === 'Escape') { e.preventDefault(); cancel(); }
        };
    }

    /* ─── Sort Select ─── */
    function initSortSelect() {
        var sel = $('#deck-sort-select');
        if (!sel) return;
        sel.addEventListener('change', function () {
            currentSort = sel.value;
            renderSections();
            renderCustomSections();
        });
    }

    function initGroupSelect() {
        var sel = $('#deck-group-select');
        if (!sel) return;
        sel.addEventListener('change', function () {
            currentGroupBy = sel.value;
            renderSections();
        });
    }

    /* ─── Overflow Section Select ─── */
    function updateOverflowSelect() {
        var sel = $('#deck-overflow-select');
        if (!sel) return;

        var names = [DEFAULT_OVERFLOW_SECTION];
        Object.keys(deck.sections || {}).forEach(function (name) {
            if (names.indexOf(name) === -1) names.push(name);
        });
        names.sort(function (a, b) {
            if (a === DEFAULT_OVERFLOW_SECTION) return -1;
            if (b === DEFAULT_OVERFLOW_SECTION) return 1;
            return a.localeCompare(b);
        });

        var selected = deck.overflowSection || DEFAULT_OVERFLOW_SECTION;
        if (names.indexOf(selected) === -1) {
            // The selected section was deleted; fall back to the default.
            selected = DEFAULT_OVERFLOW_SECTION;
            deck.overflowSection = selected;
        }

        var html = names.map(function (name) {
            return '<option value="' + escapeAttr(name) + '">' + escapeHtml(name) + '</option>';
        }).join('');
        if (sel.innerHTML !== html) sel.innerHTML = html;
        sel.value = selected;
    }

    function initOverflowSelect() {
        var sel = $('#deck-overflow-select');
        if (!sel) return;
        sel.addEventListener('change', function () {
            deck.overflowSection = sel.value || DEFAULT_OVERFLOW_SECTION;
            saveCurrentDeck();
        });
    }

    /* ─── Quick Add ─── */
    var _quickAddSelected = null; // { setCode, number, name }

    function initQuickAdd() {
        var addBtn = $('#deck-quick-add-btn');
        if (!addBtn) return;

        function addSelected() {
            if (!_quickAddSelected) return;
            lookupCardBySetNumber(_quickAddSelected.setCode, _quickAddSelected.number, function (card, err) {
                if (err) { showToast(err); return; }
                addCardToDeck(card, true); // always to 99
            });
            document.getElementById('deck-quick-add-input').value = '';
            _quickAddSelected = null;
        }

        addBtn.addEventListener('click', addSelected);

        // Editing the text invalidates a previous autocomplete selection, so
        // Add cannot silently submit the old card.
        var quickInput = document.getElementById('deck-quick-add-input');
        if (quickInput) {
            quickInput.addEventListener('input', function () { _quickAddSelected = null; });
        }

        initToolAutocomplete('deck-quick-add-input', 'deck-quick-add-autocomplete', {
            keepValue: true,
            onSelect: function (card) {
                _quickAddSelected = card;
            },
            onEnterEmpty: addSelected
        });
    }

    /* ─── Panel Collapse ─── */
    var panelCollapsed = false;
    var PANEL_COLLAPSE_KEY = 'mtg-search-tools-collapsed';

    function initPanelCollapse() {
        var btn = $('#deck-tools-collapse-btn');
        var page = document.querySelector('.deck-builder-page');
        if (!btn || !page) return;

        // Restore state from localStorage
        try {
            panelCollapsed = localStorage.getItem(PANEL_COLLAPSE_KEY) === 'true';
        } catch (e) { /* ignore */ }
        if (panelCollapsed) {
            updateCollapseState();
        }

        function toggle() {
            panelCollapsed = !panelCollapsed;
            try { localStorage.setItem(PANEL_COLLAPSE_KEY, String(panelCollapsed)); } catch (e) { /* ignore */ }
            updateCollapseState();
        }

        btn.addEventListener('click', toggle);

        // Click on the collapsed strip expands
        var searchPanel = page.querySelector('.search-panel');
        if (searchPanel) {
            searchPanel.addEventListener('click', function (e) {
                if (panelCollapsed && e.target === searchPanel) {
                    toggle();
                }
            });
        }
    }

    function updateCollapseState() {
        var page = document.querySelector('.deck-builder-page');
        var btn = $('#deck-tools-collapse-btn');
        if (!page) return;
        page.classList.toggle('collapsed-tools', panelCollapsed);
        if (btn) {
            btn.textContent = panelCollapsed ? '▶' : '◀';
            btn.title = panelCollapsed ? 'Expand tools panel' : 'Collapse tools panel';
        }
    }

    /* ─── Tool Tabs ─── */
    function initToolTabs() {
        var tabs = $$('.tool-tab-btn');
        var contents = $$('.tool-content');

        tabs.forEach(function (btn) {
            btn.addEventListener('click', function () {
                var tool = btn.dataset.tool;
                // Update active button
                tabs.forEach(function (b) { b.classList.remove('active'); });
                btn.classList.add('active');
                // Show matching content, hide others
                contents.forEach(function (c) {
                    c.hidden = c.dataset.tool !== tool;
                });
                if (tool === 'power') {
                    renderPowerIntent(true);
                    renderPowerPanel();
                }
            });
        });

        // --- Similarity autocomplete ---
        initToolAutocomplete('deck-similar-input', 'deck-similar-autocomplete', {
            onSelect: function (card) {
                similarCardUrl = '/card/' + card.setCode + '/' + card.number + '/similar';
                fetchSimilarResults(1);
            }
        });

        // --- Eval autocomplete ---
        initToolAutocomplete('deck-eval-input', 'deck-eval-autocomplete', {
            onSelect: function (card) {
                loadEvalInline('/card/' + card.setCode + '/' + card.number + '/eval');
            }
        });

        // --- Drag-and-drop for similarity ---
        initToolDropZone('deck-similar-drop', 'deck-similar-loading', 'deck-similar-error', function (card) {
            similarCardUrl = '/card/' + card.setCode + '/' + card.number + '/similar';
            fetchSimilarResults(1);
        });

        // Per-page dropdown for similarity — re-fetch when changed
        var similarPerPage = $('#deck-similar-per-page');
        if (similarPerPage) {
            similarPerPage.addEventListener('change', function () {
                if (similarCardUrl) fetchSimilarResults(1);
            });
        }

        // --- Drag-and-drop for eval ---
        initToolDropZone('deck-eval-drop', 'deck-eval-loading', 'deck-eval-error', function (card) {
            loadEvalInline('/card/' + card.setCode + '/' + card.number + '/eval');
        });

        // --- Templates tab ---
        initTemplatesTab();

        // --- Deck Outline tab ---
        initOutlineTab();
    }

    /* ─── Hand Simulator UI ─── */
    var handSimResult = null;
    var handSimResultSignature = '';
    var handSimResultOptionSignature = '';
    var handSimResultTimestamp = '';
    var handSimHistory = [];
    var handSimHistoryKey = null;
    var handSimKeepLimit = HAND_SIM_DEFAULT_KEEP;
    var handSimSelectedRunId = null;
    var handSimTagSelection = {};
    var handSimAddedCards = [];
    var handSimRemovedCards = [];
    var handSimRunning = false;

    function handSimDateTime(value) {
        var date = new Date(value);
        if (isNaN(date.getTime())) return String(value || '');
        function pad(n) { return n < 10 ? '0' + n : String(n); }
        return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()) +
            ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes()) + ':' + pad(date.getSeconds());
    }

    function handSimClampInt(value, fallback, low, high) {
        var number = parseInt(value, 10);
        if (isNaN(number)) number = fallback;
        return Math.max(low, Math.min(high, number));
    }

    function handSimFormatInt(value) {
        return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function handSimPct(rate) {
        var pct = (rate || 0) * 100;
        if (pct > 0 && pct < 0.1) return '&lt;0.1%';
        return pct.toFixed(1) + '%';
    }

    function handSimNum(value) {
        return (Number(value) || 0).toFixed(2);
    }

    function handSimAtLeast(dist, n) {
        var total = 0;
        for (var i = 0; i < dist.length; i++) {
            if (dist[i].value >= n) total += dist[i].rate;
        }
        return total;
    }

    function handSimCsvCell(value) {
        var text = String(value == null ? '' : value);
        if (/[",\n\r]/.test(text)) return '"' + text.replace(/"/g, '""') + '"';
        return text;
    }

    function handSimDownload(filename, content, mime) {
        var blob = new Blob([content], { type: mime || 'text/plain' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    function handSimStorageKey() {
        var name = String(deck.name || '').trim();
        return HAND_SIM_STORAGE_PREFIX + (name || '(unsaved)');
    }

    function handSimReadStore(key) {
        try {
            var raw = localStorage.getItem(key);
            if (!raw) return { keep: HAND_SIM_DEFAULT_KEEP, runs: [] };
            var data = JSON.parse(raw);
            if (!data || !Array.isArray(data.runs)) {
                return { keep: HAND_SIM_DEFAULT_KEEP, runs: [] };
            }
            return {
                keep: handSimClampInt(data.keep, HAND_SIM_DEFAULT_KEEP, 1, 50),
                runs: data.runs.filter(function (run) {
                    return run && run.result && run.result.cards;
                })
            };
        } catch (e) {
            return { keep: HAND_SIM_DEFAULT_KEEP, runs: [] };
        }
    }

    function handSimPersist() {
        try {
            localStorage.setItem(handSimStorageKey(), JSON.stringify({
                version: 1,
                keep: handSimKeepLimit,
                runs: handSimHistory
            }));
        } catch (e) { /* storage may be unavailable or full */ }
    }

    function handSimTrimHistory() {
        if (handSimHistory.length > handSimKeepLimit) {
            handSimHistory.length = handSimKeepLimit;
        }
    }

    function handSimSyncHistoryForDeck() {
        var key = handSimStorageKey();
        if (key === handSimHistoryKey) return false;
        handSimHistoryKey = key;
        var stored = handSimReadStore(key);
        handSimKeepLimit = stored.keep;
        handSimHistory = stored.runs;
        handSimTrimHistory();
        handSimSelectedRunId = null;
        var keepInput = $('#hand-sim-keep');
        if (keepInput) keepInput.value = String(handSimKeepLimit);
        return true;
    }

    function handSimDeckTags() {
        var tags = {};
        (deck.cards || []).forEach(function (card) {
            var list = card && Array.isArray(card.tags) ? card.tags : [];
            list.forEach(function (tag) {
                var name = String(tag || '').trim();
                if (!name) return;
                var key = handSimRoleKey(name);
                if (!tags[key]) tags[key] = { key: key, name: name, count: 0 };
                tags[key].count += parseInt(card.quantity, 10) || 1;
            });
        });
        return Object.keys(tags).map(function (key) { return tags[key]; })
            .sort(function (a, b) { return a.name.localeCompare(b.name); });
    }

    function handSimSelectedTagRoles() {
        var selected = [];
        handSimDeckTags().forEach(function (tag) {
            if (handSimTagSelection[tag.key] !== false) selected.push(tag.name);
        });
        return selected;
    }

    function handSimColorMinimumsFromControls() {
        var mins = {};
        HAND_SIM_COLORS.forEach(function (color) {
            var input = $('#hand-sim-min-' + color.key.toLowerCase());
            mins[color.key] = input ? handSimClampInt(input.value, 0, 0, 7) : 0;
        });
        return mins;
    }

    function handSimAdjustmentState() {
        return {
            added: handSimAddedCards.map(function (adj) {
                return { name: adj.name, quantity: adj.quantity, card: adj.card };
            }),
            removed: handSimRemovedCards.map(function (adj) {
                return { name: adj.name, quantity: adj.quantity, card: adj.card };
            })
        };
    }

    function handSimAdjustmentCopy() {
        return handSimAdjustmentState();
    }

    function handSimAdjustmentText(adjustments) {
        if (!adjustments) return '';
        if (Array.isArray(adjustments)) {
            // Legacy run shape from the first sandbox iteration.
            if (!adjustments.length) return '';
            return adjustments.map(function (adj) {
                return (adj.delta > 0 ? '+' : '') + adj.delta + ' ' + adj.name;
            }).join(', ');
        }
        var parts = [];
        if (adjustments.added && adjustments.added.length) {
            parts.push('Added ' + adjustments.added.map(function (adj) {
                return adj.quantity + ' ' + adj.name;
            }).join(', '));
        }
        if (adjustments.removed && adjustments.removed.length) {
            parts.push('Removed ' + adjustments.removed.map(function (adj) {
                return adj.quantity + ' ' + adj.name;
            }).join(', '));
        }
        return parts.join(' · ');
    }

    function handSimAdjustmentCount(adjustments) {
        if (!adjustments) return 0;
        if (Array.isArray(adjustments)) return adjustments.length;
        return (adjustments.added || []).length + (adjustments.removed || []).length;
    }

    function handSimBaseQuantity(name) {
        var key = String(name || '').toLowerCase();
        var total = 0;
        (deck.cards || []).forEach(function (card) {
            if (String(card.name || '').toLowerCase() === key) {
                total += parseInt(card.quantity, 10) || 1;
            }
        });
        return total;
    }

    function handSimRemovedQuantity(name) {
        var key = String(name || '').toLowerCase();
        var total = 0;
        handSimRemovedCards.forEach(function (adj) {
            if (String(adj.name || '').toLowerCase() === key) total += adj.quantity;
        });
        return total;
    }

    function handSimFindAdjustment(list, name) {
        var key = String(name || '').toLowerCase();
        for (var i = 0; i < list.length; i++) {
            if (String(list[i].name || '').toLowerCase() === key) return list[i];
        }
        return null;
    }

    function handSimAddedMax(card) {
        return isSingletonExempt(card) ? 99 : 1;
    }

    function handSimAddAddedCard(card, quantity) {
        if (!card || !card.name) return;
        var qty = Math.max(1, parseInt(quantity, 10) || 1);
        var maxQty = handSimAddedMax(card);
        var remaining = handSimBaseQuantity(card.name) - handSimRemovedQuantity(card.name);
        if (maxQty === 1 && remaining > 0) {
            showToast(card.name + ' is already in the deck. Remove it first to simulate a replacement.');
            return;
        }
        if (maxQty === 1 && qty > 1) {
            showToast('Only one copy of ' + card.name + ' is allowed in Commander.');
            qty = 1;
        }
        var existing = handSimFindAdjustment(handSimAddedCards, card.name);
        if (existing) {
            existing.quantity = Math.min(maxQty, existing.quantity + qty);
            existing.card = card;
        } else {
            handSimAddedCards.push({ name: card.name, quantity: qty, card: card });
        }
        renderHandSimAdjustments();
        updateHandSimStale();
    }

    function handSimAddRemovedCard(card, quantity) {
        if (!card || !card.name) return;
        var base = handSimBaseQuantity(card.name);
        if (!base) {
            showToast(card.name + ' is not in the deck.');
            return;
        }
        var qty = Math.max(1, parseInt(quantity, 10) || 1);
        var existing = handSimFindAdjustment(handSimRemovedCards, card.name);
        var current = existing ? existing.quantity : 0;
        var next = Math.min(base, current + qty);
        if (existing) existing.quantity = next;
        else handSimRemovedCards.push({ name: card.name, quantity: next, card: card });
        renderHandSimAdjustments();
        updateHandSimStale();
    }

    function handSimValidateAdjustments() {
        var effective = applyHandSimAdjustments(deck, handSimAdjustmentState());
        var mainCount = effective.cards.reduce(function (sum, card) {
            return sum + (parseInt(card.quantity, 10) || 1);
        }, 0);
        var total = mainCount + (deck.commander ? 1 : 0);
        var errors = [];
        if (total > 100) {
            errors.push('Effective deck has ' + total + ' cards; the limit is 100.');
        }
        effective.cards.forEach(function (card) {
            var qty = parseInt(card.quantity, 10) || 1;
            if (!isSingletonExempt(card) && qty > 1) {
                errors.push('Only one copy of ' + card.name + ' is allowed.');
            }
        });
        return { effective: effective, mainCount: mainCount, total: total, errors: errors };
    }

    function handSimAdjustmentRowsHtml(kind, items) {
        if (!items.length) {
            return '<p class="hand-sim-adjust-empty">No cards ' +
                (kind === 'added' ? 'added' : 'removed') + '.</p>';
        }
        var html = '';
        items.forEach(function (adj) {
            var base = handSimBaseQuantity(adj.name);
            var max = kind === 'added' ? handSimAddedMax(adj.card) : Math.max(1, base);
            var resultQty = kind === 'added'
                ? base + adj.quantity
                : Math.max(0, base - adj.quantity);
            html += '<div class="hand-sim-adjust-row" data-list="' + kind + '" data-key="' +
                    escapeAttr(String(adj.name).toLowerCase()) + '">' +
                '<span class="hand-sim-adjust-name" title="' + escapeAttr(adj.name) + '">' +
                    escapeHtml(adj.name) + '</span>' +
                '<input type="number" class="hand-sim-adjust-qty-input" min="1" max="' + max +
                    '" value="' + adj.quantity + '" title="Copies">' +
                '<span class="hand-sim-adjust-qty">' + base + ' → ' + resultQty + '</span>' +
                '<button type="button" class="hand-sim-adjust-remove" data-action="remove" title="Remove row">✕</button>' +
            '</div>';
        });
        return html;
    }

    function renderHandSimAdjustments() {
        var addedList = $('#hand-sim-added-list');
        var removedList = $('#hand-sim-removed-list');
        var summary = $('#hand-sim-adjust-summary');
        if (addedList) {
            addedList.innerHTML = handSimAdjustmentRowsHtml('added', handSimAddedCards);
        }
        if (removedList) {
            removedList.innerHTML = handSimAdjustmentRowsHtml('removed', handSimRemovedCards);
        }
        if (!summary) return;
        var check = handSimValidateAdjustments();
        var summaryText = '<strong>Effective deck:</strong> ' + check.mainCount + ' main' +
            (deck.commander ? ' + 1 commander' : '') + ' = ' + check.total + ' / 100';
        if (check.errors.length) {
            summary.className = 'hand-sim-adjust-summary error';
            summaryText += '<div class="hand-sim-adjust-error">' +
                escapeHtml(check.errors.join(' ')) + '</div>';
        } else {
            summary.className = 'hand-sim-adjust-summary ok';
            summaryText += '<div class="hand-sim-adjust-ok">Valid for simulation</div>';
        }
        summary.innerHTML = summaryText;
    }

    function handSimResetAdjustments() {
        handSimAddedCards = [];
        handSimRemovedCards = [];
        renderHandSimAdjustments();
        updateHandSimStale();
    }

    function renderHandSimTagRoles() {
        var wrap = $('#hand-sim-tag-roles');
        var list = $('#hand-sim-tag-role-list');
        if (!wrap || !list) return;
        var tags = handSimDeckTags();
        var present = {};
        tags.forEach(function (tag) { present[tag.key] = true; });
        Object.keys(handSimTagSelection).forEach(function (key) {
            if (!present[key]) delete handSimTagSelection[key];
        });
        if (!tags.length) {
            wrap.hidden = true;
            list.innerHTML = '';
            return;
        }
        wrap.hidden = false;
        var html = '';
        tags.forEach(function (tag) {
            if (!(tag.key in handSimTagSelection)) handSimTagSelection[tag.key] = true;
            var checked = handSimTagSelection[tag.key] !== false ? ' checked' : '';
            html += '<label class="hand-sim-tag-chip">' +
                '<input type="checkbox" class="hand-sim-tag-cb" data-tag="' + escapeAttr(tag.name) + '"' + checked + '>' +
                '<span>' + escapeHtml(tag.name) + '</span>' +
                '<span class="hand-sim-tag-count">' + tag.count + '</span>' +
            '</label>';
        });
        list.innerHTML = html;
    }

    function handSimCurrentOptions() {
        var count = $('#hand-sim-count');
        if (!count) return null;
        var seedInput = $('#hand-sim-seed');
        var keepInput = $('#hand-sim-keep');
        return {
            simulations: parseInt(count.value, 10) || 10000,
            minLands: parseInt($('#hand-sim-min-lands').value, 10) || 0,
            maxMulligans: parseInt($('#hand-sim-max-mull').value, 10) || 0,
            freeMulligan: !!($('#hand-sim-free') && $('#hand-sim-free').checked),
            drawFirstTurn: !!($('#hand-sim-draw-first') && $('#hand-sim-draw-first').checked),
            seed: seedInput && seedInput.value.trim() ? seedInput.value.trim() : undefined,
            keep: keepInput ? handSimClampInt(keepInput.value, HAND_SIM_DEFAULT_KEEP, 1, 50) : handSimKeepLimit,
            tagRoles: handSimSelectedTagRoles(),
            colorMinimums: handSimColorMinimumsFromControls(),
            adjustments: handSimAdjustmentCopy()
        };
    }

    function handSimOptionsSignature(options) {
        if (!options) return '';
        var adjustments = options.adjustments || {};
        var adjustmentKey;
        if (Array.isArray(adjustments)) {
            adjustmentKey = {
                legacy: adjustments.map(function (adj) {
                    return [String(adj.name || '').toLowerCase(), parseInt(adj.delta, 10) || 0];
                }).sort()
            };
        } else {
            adjustmentKey = {
                added: (adjustments.added || []).map(function (adj) {
                    return [String(adj.name || '').toLowerCase(), parseInt(adj.quantity, 10) || 0];
                }).sort(),
                removed: (adjustments.removed || []).map(function (adj) {
                    return [String(adj.name || '').toLowerCase(), parseInt(adj.quantity, 10) || 0];
                }).sort()
            };
        }
        return JSON.stringify({
            simulations: options.simulations,
            minLands: options.minLands,
            maxMulligans: options.maxMulligans,
            freeMulligan: !!options.freeMulligan,
            drawFirstTurn: !!options.drawFirstTurn,
            seed: options.seed == null ? '' : String(options.seed),
            tagRoles: (options.tagRoles || []).slice().sort(),
            colorMinimums: options.colorMinimums || {},
            adjustments: adjustmentKey
        });
    }

    function handSimRolesMissing() {
        var cards = (deck && deck.cards) || [];
        for (var i = 0; i < cards.length; i++) {
            var card = cards[i];
            if (card && !card.rolesVersion &&
                    !(Array.isArray(card.roles) && card.roles.length)) {
                return true;
            }
        }
        return false;
    }

    function handSimEnsureRoles(callback) {
        if (!handSimRolesMissing()) {
            callback();
            return;
        }
        var signature = handSimSignature(deck);
        fetch('/api/deck/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ deck: analysisPayload() })
        })
        .then(function (r) { return r.json(); })
        .then(function (data) {
            if (handSimSignature(deck) !== signature) {
                callback();
                return;
            }
            if (data && data.audit) {
                deckAnalysis = data.audit;
                applyAnalysisRoles(data.audit);
                renderDeckAnalysis(data.audit);
                renderGuidelineProgress();
            }
            callback();
        })
        .catch(function () { callback(); });
    }

    function handSimFindRun(id) {
        for (var i = 0; i < handSimHistory.length; i++) {
            if (handSimHistory[i].id === id) return handSimHistory[i];
        }
        return null;
    }

    function handSimRunSummary(run) {
        var result = run.result || {};
        var mulligan = result.mulligan || {};
        var opening = result.opening || {};
        var bits = [
            handSimFormatInt(result.simulations || 0) + ' games',
            'seed ' + (result.seed == null ? '?' : result.seed)
        ];
        if (mulligan.minLands > 0) bits.push('mulligan ' + handSimPct(mulligan.rate));
        bits.push('open ' + handSimNum(opening.averageLands) + ' lands');
        var adjustmentCount = handSimAdjustmentCount(result.adjustments);
        if (adjustmentCount) {
            bits.push(handSimFormatInt(adjustmentCount) + ' adjustment' +
                (adjustmentCount === 1 ? '' : 's'));
        }
        return bits.join(' · ');
    }

    function renderHandSimHistory() {
        handSimSyncHistoryForDeck();
        var list = $('#hand-sim-history-list');
        var count = $('#hand-sim-history-count');
        var clearBtn = $('#hand-sim-history-clear');
        if (!list) return;
        if (count) count.textContent = '(' + handSimHistory.length + '/' + handSimKeepLimit + ')';
        if (clearBtn) clearBtn.disabled = !handSimHistory.length;
        if (!handSimHistory.length) {
            list.innerHTML = '<p class="hand-sim-history-empty">No saved runs for this deck yet. ' +
                'Runs are kept per deck in this browser.</p>';
            return;
        }
        var html = '';
        handSimHistory.forEach(function (run) {
            var selected = run.id === handSimSelectedRunId ? ' hand-sim-history-row-selected' : '';
            html += '<div class="hand-sim-history-row' + selected + '" data-run-id="' + escapeAttr(run.id) + '">' +
                '<div class="hand-sim-history-main">' +
                    '<div class="hand-sim-history-time">' + escapeHtml(handSimDateTime(run.timestamp)) + '</div>' +
                    '<div class="hand-sim-history-meta">' + handSimRunSummary(run) + '</div>' +
                '</div>' +
                '<div class="hand-sim-history-actions">' +
                    '<button type="button" data-action="view" class="btn-deck-action btn-secondary">View</button>' +
                    '<button type="button" data-action="html" class="btn-deck-action btn-secondary">HTML</button>' +
                    '<button type="button" data-action="delete" class="btn-deck-action btn-danger" title="Delete run">✕</button>' +
                '</div>' +
            '</div>';
        });
        list.innerHTML = html;
    }

    function handSimAddRun(result, options) {
        handSimSyncHistoryForDeck();
        var timestamp = new Date().toISOString();
        result.timestamp = timestamp;
        var run = {
            id: String(Date.now()) + '-' + String(result.seed),
            timestamp: timestamp,
            deckName: deck.name || '',
            commanderName: deck.commander && deck.commander.name ? deck.commander.name : '',
            deckSignature: handSimSignature(deck),
            options: options,
            result: result
        };
        handSimHistory.unshift(run);
        handSimTrimHistory();
        handSimPersist();
        handSimSelectedRunId = run.id;
        renderHandSimHistory();
        return run;
    }

    function handSimViewRun(id) {
        handSimSyncHistoryForDeck();
        var run = handSimFindRun(id);
        if (!run) return;
        handSimResult = run.result;
        handSimResultSignature = run.deckSignature || '';
        handSimResultOptionSignature = handSimOptionsSignature(run.options || {});
        handSimResultTimestamp = run.timestamp || '';
        handSimSelectedRunId = run.id;
        renderHandSimResults(handSimResult);
        renderHandSimHistory();
        var status = $('#hand-sim-status');
        if (status) {
            status.textContent = 'Viewing run from ' + handSimDateTime(run.timestamp) + '.';
            status.className = 'hand-sim-status';
        }
        updateHandSimStale();
    }

    function handSimDeleteRun(id) {
        handSimSyncHistoryForDeck();
        var index = -1;
        for (var i = 0; i < handSimHistory.length; i++) {
            if (handSimHistory[i].id === id) { index = i; break; }
        }
        if (index === -1) return;
        var wasSelected = handSimSelectedRunId === id;
        handSimHistory.splice(index, 1);
        handSimPersist();
        if (wasSelected) {
            handSimSelectedRunId = null;
            resetHandSimResults();
        }
        renderHandSimHistory();
        showToast('Simulation run deleted.');
    }

    function handSimClearHistory() {
        handSimSyncHistoryForDeck();
        if (!handSimHistory.length) return;
        if (!window.confirm('Clear all saved simulation runs for this deck?')) return;
        handSimHistory = [];
        handSimSelectedRunId = null;
        handSimPersist();
        renderHandSimHistory();
        resetHandSimResults();
        showToast('Simulation history cleared.');
    }

    function handSimLandRows(result) {
        var html = '';
        var max = result.opening.lands.length - 1;
        for (var i = 0; i <= max; i++) {
            var opening = result.opening.lands[i];
            var turn = result.turn ? result.turn.lands[i] : null;
            var cls = opening.count ? '' : ' class="hand-sim-zero"';
            html += '<tr' + cls + '><td>' + i + '</td>' +
                '<td>' + handSimPct(opening.rate) + '</td>';
            if (turn) html += '<td>' + handSimPct(turn.rate) + '</td>';
            html += '</tr>';
        }
        return html;
    }

    function handSimCategoryRows(result) {
        var html = '';
        result.opening.categories.forEach(function (cat) {
            html += '<tr>' +
                '<td>' + escapeHtml(cat.name) + '</td>' +
                '<td>' + handSimFormatInt(cat.deckCount) + '</td>' +
                '<td>' + handSimNum(cat.opening.average) + '</td>' +
                '<td>' + handSimPct(cat.opening.atLeastOneRate) + '</td>';
            if (result.turn && cat.turn) {
                html += '<td>' + handSimNum(cat.turn.average) + '</td>' +
                    '<td>' + handSimPct(cat.turn.atLeastOneRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function handSimColorLabel(color) {
        return '<span class="hand-sim-color-dot hand-sim-color-' + color.key.toLowerCase() + '"></span>' +
            escapeHtml(color.name);
    }

    function handSimColorRows(result) {
        var html = '';
        var minimums = result.landColors && result.landColors.minimums ? result.landColors.minimums : {};
        (result.landColors ? result.landColors.colors : []).forEach(function (color) {
            var min = minimums[color.key] || 0;
            html += '<tr>' +
                '<td>' + handSimColorLabel(color) + '</td>' +
                '<td>' + (min > 0 ? min : '—') + '</td>' +
                '<td>' + handSimFormatInt(color.deckCount) + '</td>' +
                '<td>' + handSimNum(color.opening.average) + '</td>' +
                '<td>' + handSimPct(color.opening.atLeastOneRate) + '</td>';
            if (result.turn && color.turn) {
                html += '<td>' + handSimNum(color.turn.average) + '</td>' +
                    '<td>' + handSimPct(color.turn.atLeastOneRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function handSimCardRows(result) {
        var html = '';
        result.cards.forEach(function (card) {
            var roles = (card.roles && card.roles.length) ? card.roles.join(', ') : '—';
            var landColors = (card.landColors && card.landColors.length) ? card.landColors.join('') : '—';
            html += '<tr>' +
                '<td class="hand-sim-card-name" title="' + escapeAttr(card.name) + '">' +
                    escapeHtml(card.name) + '</td>' +
                '<td class="hand-sim-card-colors" title="' + escapeAttr(landColors) + '">' +
                    escapeHtml(landColors) + '</td>' +
                '<td class="hand-sim-card-roles" title="' + escapeAttr(roles) + '">' +
                    escapeHtml(roles) + '</td>' +
                '<td>' + handSimFormatInt(card.quantity) + '</td>' +
                '<td>' + handSimPct(card.opening.inclusionRate) + '</td>';
            if (result.turn && card.turn) {
                html += '<td>' + handSimPct(card.turn.inclusionRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function renderHandSimResults(result) {
        var box = $('#hand-sim-results');
        if (!box) return;
        if (!result || result.error) {
            box.hidden = true;
            return;
        }

        var timestamp = result.timestamp || handSimResultTimestamp || '';
        var turnHead = result.turn
            ? '<th>Turn 1 avg</th><th>Turn 1 &ge;1</th>'
            : '';
        var landTurnHead = result.turn ? '<th>After draw</th>' : '';

        var landChips = '<span>Opening avg <strong>' + handSimNum(result.opening.averageLands) + '</strong></span>';
        [1, 2, 3, 4].forEach(function (n) {
            landChips += '<span>&ge;' + n + ' <strong>' +
                handSimPct(handSimAtLeast(result.opening.lands, n)) + '</strong></span>';
        });
        if (result.turn) {
            landChips += '<span>After draw avg <strong>' +
                handSimNum(result.turn.averageLands) + '</strong></span>';
        }

        var mulliganChip = (result.mulligan.minLands > 0 || handSimHasColorMinimums(result.landColors ? result.landColors.minimums : {}))
            ? '<span>Mulligan rate <strong>' + handSimPct(result.mulligan.rate) + '</strong></span>' +
              '<span>Avg mulligans <strong>' +
                handSimNum(result.mulligan.average) + '</strong></span>'
            : '<span>Mulligans <strong>off</strong></span>';

        var adjustmentNote = '';
        if (handSimAdjustmentCount(result.adjustments)) {
            adjustmentNote = '<div class="hand-sim-adjust-summary"><strong>Sandbox adjustments:</strong> ' +
                escapeHtml(handSimAdjustmentText(result.adjustments)) + '</div>';
        }

        var tagRoles = '';
        if (result.opening.categories.length) {
            var tagNames = result.opening.categories.map(function (cat) { return cat.name; }).filter(function (name) {
                return handSimDefaultRoles().map(handSimRoleKey).indexOf(handSimRoleKey(name)) === -1;
            });
            if (tagNames.length) {
                tagRoles = '<p class="hand-sim-note">Tag roles included: ' +
                    escapeHtml(tagNames.join(', ')) + '.</p>';
            }
        }

        var html = '' +
            '<div class="hand-sim-summary">' +
                '<span><strong>' + handSimFormatInt(result.simulations) + '</strong> games</span>' +
                '<span><strong>' + handSimFormatInt(result.poolSize) + '</strong> cards</span>' +
                mulliganChip +
                '<span>Seed <strong>' + result.seed + '</strong></span>' +
                (timestamp ? '<span>Run <strong>' + escapeHtml(handSimDateTime(timestamp)) + '</strong></span>' : '') +
            '</div>' +
            '<div class="hand-sim-actions">' +
                '<button type="button" id="hand-sim-export-html" class="btn-deck-action">Export HTML</button>' +
                '<button type="button" id="hand-sim-export" class="btn-deck-action btn-secondary">Export land CSV</button>' +
                '<button type="button" id="hand-sim-copy" class="btn-deck-action btn-secondary">Copy JSON</button>' +
            '</div>' +
            adjustmentNote +

            '<div class="hand-sim-section">' +
                '<h3>Land count</h3>' +
                '<div class="hand-sim-kpis">' + landChips + '</div>' +
                '<table class="hand-sim-table">' +
                    '<thead><tr><th>Lands</th><th>Opening</th>' + landTurnHead + '</tr></thead>' +
                    '<tbody>' + handSimLandRows(result) + '</tbody>' +
                '</table>' +
            '</div>' +

            '<div class="hand-sim-section">' +
                '<h3>Land colors</h3>' +
                '<table class="hand-sim-table">' +
                    '<thead><tr><th>Color</th><th>Min</th><th>Deck</th><th>Open avg</th><th>Open &ge;1</th>' +
                        turnHead + '</tr></thead>' +
                    '<tbody>' + handSimColorRows(result) + '</tbody>' +
                '</table>' +
                '<p class="hand-sim-note">Each land counts for every color it can produce. Any-color lands use the commander\'s colors. Color minimums also trigger mulligans.</p>' +
            '</div>' +

            '<div class="hand-sim-section">' +
                '<h3>Roles</h3>' +
                '<table class="hand-sim-table">' +
                    '<thead><tr><th>Role</th><th>Deck</th><th>Open avg</th><th>Open &ge;1</th>' +
                        turnHead + '</tr></thead>' +
                    '<tbody>' + handSimCategoryRows(result) + '</tbody>' +
                '</table>' +
                '<p class="hand-sim-note">Uses the deck analysis role categories. A card can count in more than one role, so averages are not expected to sum to the hand size.</p>' +
                tagRoles +
            '</div>' +

            '<div class="hand-sim-section">' +
                '<h3>Land frequencies</h3>' +
                '<div class="hand-sim-card-wrap">' +
                    '<table class="hand-sim-table">' +
                        '<thead><tr><th>Land</th><th>Colors</th><th>Roles</th><th>Qty</th><th>Opening</th>' +
                            (result.turn ? '<th>After draw</th>' : '') + '</tr></thead>' +
                        '<tbody>' + handSimCardRows(result) + '</tbody>' +
                    '</table>' +
                '</div>' +
                '<p class="hand-sim-note">Only lands are shown — singleton non-land cards share essentially the same opening odds. Inclusion rate = share of games where at least one copy is in hand.</p>' +
            '</div>';

        box.innerHTML = html;
        box.hidden = false;
    }

    function handSimExportCsv() {
        if (!handSimResult) return;
        var header = ['land', 'land_colors', 'roles', 'quantity', 'opening_inclusion_rate', 'opening_avg_copies'];
        if (handSimResult.turn) {
            header.push('after_turn_draw_inclusion_rate', 'after_turn_draw_avg_copies');
        }
        var lines = [header.join(',')];
        handSimResult.cards.forEach(function (card) {
            var roles = (card.roles && card.roles.length) ? card.roles.join('; ') : 'Core';
            var landColors = (card.landColors && card.landColors.length) ? card.landColors.join('') : '';
            var row = [
                handSimCsvCell(card.name),
                handSimCsvCell(landColors),
                handSimCsvCell(roles),
                card.quantity,
                card.opening.inclusionRate.toFixed(6),
                card.opening.averageCopies.toFixed(6)
            ];
            if (handSimResult.turn) {
                row.push(card.turn.inclusionRate.toFixed(6), card.turn.averageCopies.toFixed(6));
            }
            lines.push(row.join(','));
        });
        var name = (deck.name || 'deck').replace(/[^a-zA-Z0-9]/g, '-').toLowerCase();
        handSimDownload(name + '-land-frequencies.csv', lines.join('\n'), 'text/csv');
        showToast('Land frequency dataset exported.');
    }

    function handSimCopyJson() {
        if (!handSimResult) return;
        copyTextToClipboard(JSON.stringify(handSimResult, null, 2), function () {
            showToast('Simulation JSON copied.');
        });
    }

    var HAND_SIM_REPORT_CSS = [
        ':root{--bg:#0a0f16;--panel:#111a24;--line:rgba(255,255,255,.1);--text:#e6edf3;--dim:#8b98a5;--accent:#58a6ff;--gold:#f0c674;--green:#3fb950;}',
        '*{box-sizing:border-box;}',
        'body{margin:0;background:radial-gradient(circle at 12% 0%,rgba(88,166,255,.14),transparent 34rem),radial-gradient(circle at 88% 8%,rgba(240,198,116,.10),transparent 30rem),var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;line-height:1.5;}',
        '.hs-page{max-width:1240px;margin:0 auto;padding:2rem 1.25rem 4rem;}',
        '.hs-hero{position:relative;overflow:hidden;border:1px solid var(--line);border-radius:22px;padding:2.25rem 2rem;background:linear-gradient(135deg,rgba(88,166,255,.18),rgba(240,198,116,.06) 55%,rgba(17,26,36,.7));box-shadow:0 20px 60px rgba(0,0,0,.35);}',
        '.hs-hero:after{content:"";position:absolute;right:-6rem;top:-9rem;width:26rem;height:26rem;border-radius:50%;background:radial-gradient(circle,rgba(88,166,255,.24),transparent 65%);pointer-events:none;}',
        '.hs-kicker{font-size:.72rem;letter-spacing:.16em;text-transform:uppercase;color:var(--accent);font-weight:700;}',
        '.hs-hero h1{margin:.35rem 0 .3rem;font-size:clamp(2rem,4vw,3.3rem);line-height:1.05;letter-spacing:-.03em;}',
        '.hs-deck{font-size:1.25rem;font-weight:600;color:var(--gold);}',
        '.hs-hero-meta{display:flex;flex-wrap:wrap;gap:.4rem 1.1rem;color:var(--dim);font-size:.85rem;margin-top:.85rem;}',
        '.hs-hero-meta strong{color:var(--text);}',
        '.hs-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:.8rem;margin:1.25rem 0 1.5rem;}',
        '.hs-kpi{border:1px solid var(--line);border-radius:14px;background:rgba(17,26,36,.84);padding:.9rem 1rem;}',
        '.hs-kpi .v{font-size:1.55rem;font-weight:700;letter-spacing:-.02em;}',
        '.hs-kpi .l{font-size:.68rem;text-transform:uppercase;letter-spacing:.1em;color:var(--dim);margin-top:.2rem;}',
        '.hs-panel{border:1px solid var(--line);border-radius:16px;background:rgba(17,26,36,.84);padding:1.15rem 1.25rem;margin-top:1rem;break-inside:avoid;}',
        '.hs-panel h2{margin:0 0 .75rem;font-size:.85rem;text-transform:uppercase;letter-spacing:.12em;color:var(--dim);}',
        '.hs-grid2{display:grid;grid-template-columns:1fr 1fr;gap:1.25rem;}',
        '.hs-subhead{font-size:.72rem;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);margin:0 0 .5rem;}',
        '.hs-bars{display:grid;gap:.32rem;}',
        '.hs-bar-row{display:grid;grid-template-columns:2.4rem 1fr 3.6rem;align-items:center;gap:.55rem;font-size:.78rem;}',
        '.hs-bar-label{color:var(--dim);}',
        '.hs-bar-track{height:.55rem;border-radius:999px;background:rgba(255,255,255,.07);overflow:hidden;}',
        '.hs-bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,var(--accent),#7bd7ff);}',
        '.hs-bar-fill.gold{background:linear-gradient(90deg,var(--gold),#ffe6a6);}',
        '.hs-bar-val{text-align:right;color:var(--text);font-variant-numeric:tabular-nums;}',
        '.hs-table{width:100%;border-collapse:collapse;font-size:.82rem;}',
        '.hs-table th{text-align:right;color:var(--dim);font-size:.64rem;text-transform:uppercase;letter-spacing:.08em;border-bottom:1px solid var(--line);padding:.45rem .4rem;font-weight:600;}',
        '.hs-table td{text-align:right;padding:.38rem .4rem;border-bottom:1px solid rgba(255,255,255,.055);font-variant-numeric:tabular-nums;}',
        '.hs-table th:first-child,.hs-table td:first-child{text-align:left;}',
        '.hs-table tr:nth-child(even) td{background:rgba(255,255,255,.018);}',
        '.hs-table .hs-name{font-weight:600;}',
        '.hs-table .hs-roles{color:var(--dim);font-size:.74rem;}',
        '.hs-pill{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:.1rem .4rem;color:var(--dim);font-size:.66rem;}',
        '.hs-setup{display:flex;flex-wrap:wrap;gap:.45rem;}',
        '.hs-setup span{border:1px solid var(--line);border-radius:999px;padding:.18rem .55rem;font-size:.74rem;color:var(--dim);}',
        '.hs-setup strong{color:var(--text);font-weight:600;}',
        '.hs-note{color:var(--dim);font-size:.75rem;margin:.55rem 0 0;}',
        '.hs-history-row{display:flex;justify-content:space-between;gap:1rem;border-bottom:1px solid rgba(255,255,255,.06);padding:.45rem 0;font-size:.8rem;}',
        '.hs-history-row:last-child{border-bottom:none;}',
        '.hs-history-current{color:var(--gold);font-weight:700;}',
        '.hs-footer{color:var(--dim);font-size:.72rem;text-align:center;margin-top:2rem;}',
        '@media(max-width:800px){.hs-grid2{grid-template-columns:1fr;}.hs-page{padding:1rem .75rem 2.5rem;}.hs-hero{padding:1.5rem 1.25rem;}}',
        '@media print{body{background:#fff;color:#111;}.hs-hero,.hs-panel,.hs-kpi{background:#fff;border-color:#ddd;box-shadow:none;}.hs-hero h1,.hs-deck{color:#111;}.hs-kicker{color:#0b5cad;}.hs-bar-track{background:#eee;}.hs-bar-fill{background:#0b5cad;}.hs-table th,.hs-table td{border-color:#ddd;}.hs-footer{color:#555;}}'
    ].join('\n');

    function handSimReportLandBars(dist) {
        var html = '<div class="hs-bars">';
        dist.forEach(function (row) {
            var width = (row.rate * 100).toFixed(1);
            var cls = row.value >= 2 && row.value <= 4 ? ' gold' : '';
            html += '<div class="hs-bar-row">' +
                '<span class="hs-bar-label">' + row.value + '</span>' +
                '<div class="hs-bar-track"><div class="hs-bar-fill' + cls + '" style="width:' + width + '%"></div></div>' +
                '<span class="hs-bar-val">' + handSimPct(row.rate) + '</span>' +
            '</div>';
        });
        return html + '</div>';
    }

    function handSimReportCategoryRows(result) {
        var html = '';
        result.opening.categories.forEach(function (cat) {
            html += '<tr>' +
                '<td class="hs-name">' + escapeHtml(cat.name) + '</td>' +
                '<td>' + handSimFormatInt(cat.deckCount) + '</td>' +
                '<td>' + handSimNum(cat.opening.average) + '</td>' +
                '<td>' + handSimPct(cat.opening.atLeastOneRate) + '</td>';
            if (result.turn && cat.turn) {
                html += '<td>' + handSimNum(cat.turn.average) + '</td>' +
                    '<td>' + handSimPct(cat.turn.atLeastOneRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function handSimReportColorRows(result) {
        var html = '';
        var minimums = result.landColors && result.landColors.minimums ? result.landColors.minimums : {};
        (result.landColors ? result.landColors.colors : []).forEach(function (color) {
            var min = minimums[color.key] || 0;
            html += '<tr>' +
                '<td class="hs-name">' + escapeHtml(color.name) + '</td>' +
                '<td>' + (min > 0 ? min : '—') + '</td>' +
                '<td>' + handSimFormatInt(color.deckCount) + '</td>' +
                '<td>' + handSimNum(color.opening.average) + '</td>' +
                '<td>' + handSimPct(color.opening.atLeastOneRate) + '</td>';
            if (result.turn && color.turn) {
                html += '<td>' + handSimNum(color.turn.average) + '</td>' +
                    '<td>' + handSimPct(color.turn.atLeastOneRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function handSimReportCardRows(result) {
        var html = '';
        result.cards.forEach(function (card) {
            var roles = (card.roles && card.roles.length) ? card.roles.join(', ') : 'Core';
            var landColors = (card.landColors && card.landColors.length) ? card.landColors.join('') : '—';
            html += '<tr>' +
                '<td class="hs-name">' + escapeHtml(card.name) + '</td>' +
                '<td class="hs-roles">' + escapeHtml(landColors) + '</td>' +
                '<td class="hs-roles">' + escapeHtml(roles) + '</td>' +
                '<td>' + handSimFormatInt(card.quantity) + '</td>' +
                '<td>' + handSimPct(card.opening.inclusionRate) + '</td>';
            if (result.turn && card.turn) {
                html += '<td>' + handSimPct(card.turn.inclusionRate) + '</td>';
            }
            html += '</tr>';
        });
        return html;
    }

    function handSimBuildHtml(result, meta) {
        meta = meta || {};
        var deckName = String(meta.deckName || (deck && deck.name) || 'Untitled deck');
        var commander = meta.commander || (deck && deck.commander) || null;
        var commanderName = commander && commander.name ? commander.name : 'No commander';
        var history = Array.isArray(meta.history) ? meta.history : (handSimHistory || []);
        var generatedAt = meta.generatedAt || new Date().toISOString();
        var runAt = result.timestamp || generatedAt;
        var turnHead = result.turn ? '<th>Turn 1 avg</th><th>Turn 1 &ge;1</th>' : '';
        var turnPanel = result.turn
            ? '<div><h3 class="hs-subhead">After turn 1 draw</h3>' +
                handSimReportLandBars(result.turn.lands) + '</div>'
            : '';
        var historyRows = '';
        history.forEach(function (run) {
            var isCurrent = run.timestamp === runAt;
            historyRows += '<div class="hs-history-row">' +
                '<span>' + escapeHtml(handSimDateTime(run.timestamp)) + '</span>' +
                '<span>' + handSimRunSummary(run) + '</span>' +
                '<span class="' + (isCurrent ? 'hs-history-current' : 'hs-pill') + '">' +
                    (isCurrent ? 'Current run' : 'Retained') + '</span>' +
            '</div>';
        });
        var historyPanel = historyRows
            ? '<section class="hs-panel"><h2>Retained runs</h2>' + historyRows + '</section>'
            : '';

        var defaultRoleKeys = handSimDefaultRoles().map(handSimRoleKey);
        var tagRoleNames = result.opening.categories
            .map(function (cat) { return cat.name; })
            .filter(function (name) { return defaultRoleKeys.indexOf(handSimRoleKey(name)) === -1; });
        var mulliganRule = result.mulligan.minLands > 0
            ? 'Below ' + result.mulligan.minLands + ' lands'
            : 'Off';
        var colorMinimums = result.landColors ? result.landColors.minimums : {};
        var colorMinParts = [];
        HAND_SIM_COLORS.forEach(function (color) {
            if (colorMinimums[color.key] > 0) {
                colorMinParts.push(color.key + colorMinimums[color.key]);
            }
        });
        var adjustmentText = handSimAdjustmentText(result.adjustments || []);
        var setupPanel = '<section class="hs-panel"><h2>Simulation setup</h2><div class="hs-setup">' +
            '<span>Games <strong>' + handSimFormatInt(result.simulations) + '</strong></span>' +
            '<span>Seed <strong>' + result.seed + '</strong></span>' +
            '<span>Mulligan <strong>' + mulliganRule + '</strong></span>' +
            '<span>Color minimums <strong>' + (colorMinParts.length ? escapeHtml(colorMinParts.join(' ')) : 'None') + '</strong></span>' +
            '<span>Max mulligans <strong>' + result.mulligan.maxMulligans + '</strong></span>' +
            '<span>Free first <strong>' + (result.mulligan.freeMulligan ? 'Yes' : 'No') + '</strong></span>' +
            '<span>Turn 1 draw <strong>' + (result.drawFirstTurn ? 'Yes' : 'No') + '</strong></span>' +
            '<span>Tag roles <strong>' + (tagRoleNames.length ? escapeHtml(tagRoleNames.join(', ')) : 'None') + '</strong></span>' +
            (adjustmentText ? '<span>Adjustments <strong>' + escapeHtml(adjustmentText) + '</strong></span>' : '') +
        '</div></section>';

        return '<!DOCTYPE html>\n<html lang="en">\n<head>\n' +
            '<meta charset="utf-8">\n' +
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n' +
            '<title>Hand Simulation — ' + escapeHtml(deckName) + '</title>\n' +
            '<style>' + HAND_SIM_REPORT_CSS + '</style>\n' +
            '</head>\n<body>\n<div class="hs-page">\n' +
            '<header class="hs-hero">\n' +
                '<div class="hs-kicker">MTG Search · Hand Simulator</div>\n' +
                '<h1>Opening Hand Simulation</h1>\n' +
                '<div class="hs-deck">' + escapeHtml(deckName) + '</div>\n' +
                '<div class="hs-hero-meta">' +
                    '<span>Commander <strong>' + escapeHtml(commanderName) + '</strong></span>' +
                    '<span>Run <strong>' + escapeHtml(handSimDateTime(runAt)) + '</strong></span>' +
                    '<span>Generated <strong>' + escapeHtml(handSimDateTime(generatedAt)) + '</strong></span>' +
                    '<span>Seed <strong>' + result.seed + '</strong></span>' +
                '</div>\n' +
            '</header>\n' +
            '<section class="hs-kpis">' +
                '<div class="hs-kpi"><div class="v">' + handSimFormatInt(result.simulations) + '</div><div class="l">Simulated games</div></div>' +
                '<div class="hs-kpi"><div class="v">' + handSimFormatInt(result.poolSize) + '</div><div class="l">Cards in library</div></div>' +
                '<div class="hs-kpi"><div class="v">' + handSimNum(result.opening.averageLands) + '</div><div class="l">Opening lands</div></div>' +
                '<div class="hs-kpi"><div class="v">' + (result.turn ? handSimNum(result.turn.averageLands) : '—') + '</div><div class="l">After turn 1 draw</div></div>' +
                '<div class="hs-kpi"><div class="v">' + ((result.mulligan.minLands > 0 || handSimHasColorMinimums(colorMinimums)) ? handSimPct(result.mulligan.rate) : 'Off') + '</div><div class="l">Mulligan rate</div></div>' +
                '<div class="hs-kpi"><div class="v">' + handSimNum(result.opening.averageHandSize) + '</div><div class="l">Opening hand size</div></div>' +
            '</section>\n' +
            setupPanel + '\n' +
            '<section class="hs-panel"><h2>Land distribution</h2><div class="hs-grid2">' +
                '<div><h3 class="hs-subhead">Opening hand</h3>' + handSimReportLandBars(result.opening.lands) + '</div>' +
                turnPanel +
            '</div></section>\n' +
            '<section class="hs-panel"><h2>Land colors</h2>' +
                '<table class="hs-table"><thead><tr><th>Color</th><th>Min</th><th>Deck</th><th>Open avg</th><th>Open &ge;1</th>' +
                turnHead + '</tr></thead><tbody>' + handSimReportColorRows(result) + '</tbody></table>' +
                '<p class="hs-note">Each land counts for every color it can produce. Any-color lands use the commander\'s colors; color minimums also trigger mulligans.</p>' +
            '</section>\n' +
            '<section class="hs-panel"><h2>Role categories</h2>' +
                '<table class="hs-table"><thead><tr><th>Role</th><th>Deck</th><th>Open avg</th><th>Open &ge;1</th>' +
                turnHead + '</tr></thead><tbody>' + handSimReportCategoryRows(result) + '</tbody></table>' +
                '<p class="hs-note">Roles use the deck analysis categories; cards may count in more than one role. Tag roles are included when selected.</p>' +
            '</section>\n' +
            '<section class="hs-panel"><h2>Land frequencies</h2>' +
                '<table class="hs-table"><thead><tr><th>Land</th><th>Colors</th><th>Roles</th><th>Qty</th><th>Opening</th>' +
                (result.turn ? '<th>After draw</th>' : '') + '</tr></thead><tbody>' +
                handSimReportCardRows(result) + '</tbody></table>' +
                '<p class="hs-note">Only lands are shown; singleton non-land cards share essentially the same opening odds.</p>' +
            '</section>\n' +
            historyPanel +
            '<footer class="hs-footer">Generated by MTG Search Hand Simulator · ' +
                escapeHtml(handSimDateTime(generatedAt)) + '</footer>\n' +
            '</div>\n</body>\n</html>';
    }

    function handSimExportHtml(runResult, run) {
        var result = runResult || handSimResult;
        if (!result) return;
        var generatedAt = new Date().toISOString();
        var html = handSimBuildHtml(result, {
            deckName: (run && run.deckName) || deck.name || 'Untitled deck',
            commander: run && run.commanderName ? { name: run.commanderName } : deck.commander,
            history: handSimHistory,
            generatedAt: generatedAt
        });
        var name = ((run && run.deckName) || deck.name || 'deck')
            .replace(/[^a-zA-Z0-9]/g, '-').toLowerCase();
        var stamp = handSimDateTime(result.timestamp || generatedAt)
            .replace(/[^0-9]/g, '');
        handSimDownload(name + '-hand-sim-' + stamp + '.html', html, 'text/html');
        showToast('Simulation report exported.');
    }

    function runHandSimulation() {
        if (handSimRunning) return;
        handSimSyncHistoryForDeck();
        renderHandSimTagRoles();
        var status = $('#hand-sim-status');
        var results = $('#hand-sim-results');
        var options = handSimCurrentOptions();
        if (!options) return;
        var deckKeyAtStart = handSimStorageKey();

        if (options.keep !== handSimKeepLimit) {
            handSimKeepLimit = options.keep;
            handSimTrimHistory();
            handSimPersist();
            renderHandSimHistory();
        }

        handSimRunning = true;
        if (results) results.hidden = true;
        if (status) {
            status.textContent = 'Preparing deck roles…';
            status.className = 'hand-sim-status';
        }

        handSimEnsureRoles(function () {
            if (handSimStorageKey() !== deckKeyAtStart) {
                handSimRunning = false;
                return;
            }
            if (status) {
                status.textContent = 'Simulating ' + handSimFormatInt(options.simulations) + ' games…';
                status.className = 'hand-sim-status';
            }

            // Let the browser paint the status before a large synchronous run.
            setTimeout(function () {
                var result;
                var validation = handSimValidateAdjustments();
                if (validation.errors.length) {
                    handSimRunning = false;
                    if (status) {
                        status.textContent = validation.errors.join(' ');
                        status.className = 'hand-sim-status error';
                    }
                    renderHandSimAdjustments();
                    return;
                }
                var adjustedDeck = validation.effective;
                if (!adjustedDeck.cards.length) {
                    handSimRunning = false;
                    if (status) {
                        status.textContent = 'No cards remain after applying the sandbox adjustments.';
                        status.className = 'hand-sim-status error';
                    }
                    return;
                }
                try {
                    result = simulateHands(adjustedDeck, options);
                } catch (err) {
                    handSimRunning = false;
                    if (status) {
                        status.textContent = 'Simulation failed: ' + (err && err.message ? err.message : 'unknown error');
                        status.className = 'hand-sim-status error';
                    }
                    return;
                }
                if (result && result.error) {
                    handSimRunning = false;
                    if (status) {
                        status.textContent = result.error;
                        status.className = 'hand-sim-status error';
                    }
                    return;
                }
                result.adjustments = options.adjustments;
                handSimResult = result;
                handSimResultSignature = handSimSignature(deck);
                handSimResultOptionSignature = handSimOptionsSignature(options);
                handSimAddRun(result, options);
                handSimResultTimestamp = result.timestamp;
                if (status) {
                    status.textContent = 'Simulated ' + handSimFormatInt(result.simulations) +
                        ' games. Saved to this deck\'s run history.';
                    status.className = 'hand-sim-status ok';
                }
                renderHandSimResults(result);
                handSimRunning = false;
            }, 20);
        });
    }

    function updateHandSimStale() {
        if (!handSimResult) return;
        var status = $('#hand-sim-status');
        if (!status) return;
        var deckChanged = handSimSignature(deck) !== handSimResultSignature;
        var optionsChanged = handSimOptionsSignature(handSimCurrentOptions()) !== handSimResultOptionSignature;
        if (deckChanged || optionsChanged) {
            status.textContent = (deckChanged ? 'Deck' : 'Simulation options') +
                ' changed since this run — run the simulation again to refresh.';
            status.className = 'hand-sim-status stale';
        }
    }

    function refreshHandSimDeckInputs() {
        var historyChanged = handSimSyncHistoryForDeck();
        renderHandSimTagRoles();
        renderHandSimAdjustments();
        if (historyChanged) renderHandSimHistory();
    }

    function resetHandSimResults() {
        handSimResult = null;
        handSimResultSignature = '';
        handSimResultOptionSignature = '';
        handSimResultTimestamp = '';
        handSimSelectedRunId = null;
        var box = $('#hand-sim-results');
        if (box) {
            box.hidden = true;
            box.innerHTML = '';
        }
        var status = $('#hand-sim-status');
        if (status) {
            status.textContent = '';
            status.className = 'hand-sim-status';
        }
    }

    function initHandSimDeckAutocomplete(inputId, listId, onSelect) {
        var input = $('#' + inputId);
        var list = $('#' + listId);
        if (!input || !list) return;

        function close() {
            list.hidden = true;
            list.innerHTML = '';
        }

        input.addEventListener('input', function () {
            var query = input.value.trim().toLowerCase();
            if (!query) { close(); return; }
            var matches = (deck.cards || []).filter(function (card) {
                return String(card.name || '').toLowerCase().indexOf(query) !== -1;
            }).slice(0, 20);
            if (!matches.length) { close(); return; }
            list.innerHTML = matches.map(function (card) {
                var qty = parseInt(card.quantity, 10) || 1;
                return '<li data-name="' + escapeAttr(card.name) + '">' +
                    escapeHtml(card.name) +
                    ' <span class="hand-sim-autocomplete-qty">x' + qty + '</span></li>';
            }).join('');
            list.hidden = false;
        });

        input.addEventListener('blur', function () {
            setTimeout(close, 150);
        });

        list.addEventListener('click', function (e) {
            var item = e.target && e.target.closest ? e.target.closest('li[data-name]') : null;
            if (!item) return;
            var name = item.getAttribute('data-name');
            var card = null;
            (deck.cards || []).forEach(function (c) {
                if (String(c.name || '').toLowerCase() === name.toLowerCase()) card = c;
            });
            if (!card) return;
            input.value = '';
            close();
            onSelect(card);
        });
    }

    function resolveHandSimDropCard(dataTransfer, callback) {
        function fromMove(payload) {
            var card = null;
            if (payload.uuid) {
                card = (deck.cards || []).find(function (c) { return c.uuid === payload.uuid; }) || null;
            }
            if (!card && payload.cardName) {
                card = (deck.cards || []).find(function (c) {
                    return String(c.name || '').toLowerCase() === String(payload.cardName).toLowerCase();
                }) || null;
            }
            if (card) { callback(card, null); return; }
            if (payload.setCode && payload.number) {
                lookupCardBySetNumber(payload.setCode, payload.number, callback);
                return;
            }
            callback(null, 'Could not identify a card from that drop.');
        }

        var moveData = dataTransfer.getData('application/mtg-card-move');
        if (moveData) {
            try {
                fromMove(JSON.parse(moveData));
                return;
            } catch (e) { /* fall through */ }
        }

        var mtgData = dataTransfer.getData('application/mtg-card');
        if (mtgData) {
            try {
                var parsed = JSON.parse(mtgData);
                if (parsed.setCode && parsed.number) {
                    lookupCardBySetNumber(parsed.setCode, parsed.number, callback);
                    return;
                }
                if (parsed.name) {
                    lookupCardByName(parsed.name, callback);
                    return;
                }
            } catch (e) { /* fall through */ }
        }

        var scryfallId = _extractScryfallIdFromTransfer(dataTransfer);
        if (scryfallId) {
            lookupCardByScryfallId(scryfallId, callback,
                _extractCardNameFromTransfer(dataTransfer));
            return;
        }

        var name = _extractCardNameFromTransfer(dataTransfer);
        if (name) {
            lookupCardByName(name, callback);
            return;
        }
        callback(null, 'Could not identify a card from that drop.');
    }

    function initHandSimDropZones() {
        function bind(zoneId, qtyId, addCard) {
            var zone = $('#' + zoneId);
            if (!zone) return;
            setupDropZone(zone, function (onComplete) {
                return function (dataTransfer) {
                    var qtyInput = $(qtyId);
                    var qty = qtyInput ? (parseInt(qtyInput.value, 10) || 1) : 1;
                    resolveHandSimDropCard(dataTransfer, function (card, err) {
                        if (err) {
                            showToast(err);
                            onComplete({ skipped: true });
                            return;
                        }
                        addCard(card, qty);
                        onComplete({ skipped: true });
                    });
                };
            });
        }
        bind('hand-sim-added-zone', '#hand-sim-add-qty', handSimAddAddedCard);
        bind('hand-sim-removed-zone', '#hand-sim-remove-qty', handSimAddRemovedCard);
    }

    function initHandSim() {
        var form = $('#hand-sim-form');
        if (!form) return;
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            runHandSimulation();
        });
        form.addEventListener('change', function (e) {
            if (e.target && e.target.id !== 'hand-sim-keep') updateHandSimStale();
        });

        var results = $('#hand-sim-results');
        if (results) {
            // Results HTML is replaced after each run, so delegate the clicks.
            results.addEventListener('click', function (e) {
                if (!e.target) return;
                if (e.target.id === 'hand-sim-export-html') handSimExportHtml(handSimResult);
                if (e.target.id === 'hand-sim-export') handSimExportCsv();
                if (e.target.id === 'hand-sim-copy') handSimCopyJson();
            });
        }

        var tagList = $('#hand-sim-tag-role-list');
        if (tagList) {
            tagList.addEventListener('change', function (e) {
                if (!e.target || !e.target.classList || !e.target.classList.contains('hand-sim-tag-cb')) return;
                var name = e.target.getAttribute('data-tag') || '';
                handSimTagSelection[handSimRoleKey(name)] = !!e.target.checked;
                updateHandSimStale();
            });
        }

        function bindAdjustmentList(listId) {
            var list = $('#' + listId);
            if (!list) return;
            list.addEventListener('click', function (e) {
                if (!e.target || e.target.getAttribute('data-action') !== 'remove') return;
                var row = e.target.closest ? e.target.closest('.hand-sim-adjust-row') : null;
                if (!row) return;
                var kind = row.getAttribute('data-list');
                var key = row.getAttribute('data-key');
                if (kind === 'added') {
                    handSimAddedCards = handSimAddedCards.filter(function (adj) {
                        return String(adj.name).toLowerCase() !== key;
                    });
                } else {
                    handSimRemovedCards = handSimRemovedCards.filter(function (adj) {
                        return String(adj.name).toLowerCase() !== key;
                    });
                }
                renderHandSimAdjustments();
                updateHandSimStale();
            });
            list.addEventListener('change', function (e) {
                if (!e.target || !e.target.classList ||
                        !e.target.classList.contains('hand-sim-adjust-qty-input')) return;
                var row = e.target.closest ? e.target.closest('.hand-sim-adjust-row') : null;
                if (!row) return;
                var kind = row.getAttribute('data-list');
                var key = row.getAttribute('data-key');
                var items = kind === 'added' ? handSimAddedCards : handSimRemovedCards;
                var adj = handSimFindAdjustment(items, key);
                if (!adj) return;
                var max = kind === 'added'
                    ? handSimAddedMax(adj.card)
                    : Math.max(1, handSimBaseQuantity(adj.name));
                var qty = handSimClampInt(e.target.value, 1, 1, max);
                adj.quantity = qty;
                e.target.value = String(qty);
                renderHandSimAdjustments();
                updateHandSimStale();
            });
        }
        bindAdjustmentList('hand-sim-added-list');
        bindAdjustmentList('hand-sim-removed-list');

        var adjustReset = $('#hand-sim-adjust-reset');
        if (adjustReset) adjustReset.addEventListener('click', handSimResetAdjustments);

        var addBtn = $('#hand-sim-add-btn');
        if (addBtn) {
            addBtn.addEventListener('click', function () {
                var input = $('#hand-sim-add-input');
                var name = input ? input.value.trim() : '';
                var qty = parseInt($('#hand-sim-add-qty').value, 10) || 1;
                if (!name) return;
                lookupCardByName(name, function (card, err) {
                    if (err) { showToast(err); return; }
                    if (input) input.value = '';
                    handSimAddAddedCard(card, qty);
                });
            });
        }
        initToolAutocomplete('hand-sim-add-input', 'hand-sim-add-autocomplete', {
            onSelect: function (card) {
                var qty = parseInt($('#hand-sim-add-qty').value, 10) || 1;
                var input = $('#hand-sim-add-input');
                lookupCardBySetNumber(card.setCode, card.number, function (full, err) {
                    if (err) { showToast(err); return; }
                    if (input) input.value = '';
                    handSimAddAddedCard(full, qty);
                });
            }
        });

        var removeBtn = $('#hand-sim-remove-btn');
        if (removeBtn) {
            removeBtn.addEventListener('click', function () {
                var input = $('#hand-sim-remove-input');
                var name = input ? input.value.trim() : '';
                var qty = parseInt($('#hand-sim-remove-qty').value, 10) || 1;
                if (!name) return;
                var card = null;
                (deck.cards || []).forEach(function (c) {
                    if (String(c.name || '').toLowerCase() === name.toLowerCase()) card = c;
                });
                if (!card) { showToast('Card is not in this deck.'); return; }
                if (input) input.value = '';
                handSimAddRemovedCard(card, qty);
            });
        }
        initHandSimDeckAutocomplete('hand-sim-remove-input', 'hand-sim-remove-autocomplete', function (card) {
            var qty = parseInt($('#hand-sim-remove-qty').value, 10) || 1;
            handSimAddRemovedCard(card, qty);
        });

        var addInput = $('#hand-sim-add-input');
        if (addInput) {
            addInput.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    if (addBtn) addBtn.click();
                }
            });
        }
        var removeInput = $('#hand-sim-remove-input');
        if (removeInput) {
            removeInput.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    if (removeBtn) removeBtn.click();
                }
            });
        }

        var keepInput = $('#hand-sim-keep');
        if (keepInput) {
            keepInput.addEventListener('change', function () {
                handSimSyncHistoryForDeck();
                handSimKeepLimit = handSimClampInt(keepInput.value, HAND_SIM_DEFAULT_KEEP, 1, 50);
                keepInput.value = String(handSimKeepLimit);
                handSimTrimHistory();
                handSimPersist();
                renderHandSimHistory();
            });
        }

        var historyList = $('#hand-sim-history-list');
        if (historyList) {
            historyList.addEventListener('click', function (e) {
                if (!e.target) return;
                var row = e.target.closest ? e.target.closest('.hand-sim-history-row') : null;
                if (!row) return;
                var id = row.getAttribute('data-run-id');
                var action = e.target.getAttribute('data-action');
                if (action === 'view') handSimViewRun(id);
                if (action === 'html') {
                    var run = handSimFindRun(id);
                    if (run) handSimExportHtml(run.result, run);
                }
                if (action === 'delete') handSimDeleteRun(id);
            });
        }

        var clearHistory = $('#hand-sim-history-clear');
        if (clearHistory) clearHistory.addEventListener('click', handSimClearHistory);

        var minLands = $('#hand-sim-min-lands');
        var maxMull = $('#hand-sim-max-mull');
        function updateMulliganControls() {
            if (!maxMull || !minLands) return;
            var landRule = parseInt(minLands.value, 10) > 0;
            var colorRule = handSimHasColorMinimums(handSimColorMinimumsFromControls());
            maxMull.disabled = !(landRule || colorRule);
        }
        if (minLands && maxMull) {
            minLands.addEventListener('change', updateMulliganControls);
            HAND_SIM_COLORS.forEach(function (color) {
                var input = $('#hand-sim-min-' + color.key.toLowerCase());
                if (input) input.addEventListener('change', updateMulliganControls);
            });
            updateMulliganControls();
        }

        handSimSyncHistoryForDeck();
        renderHandSimTagRoles();
        renderHandSimAdjustments();
        renderHandSimHistory();
        initHandSimDropZones();
    }

    /* ─── Generic Autocomplete (shared by all autocomplete inputs) ─── */
    function initToolAutocomplete(inputId, listId, options) {
        options = options || {};
        var onSelect = options.onSelect || function () {};
        var onEnterEmpty = options.onEnterEmpty || null;
        var keepValue = options.keepValue || false;

        var input = document.getElementById(inputId);
        var list = document.getElementById(listId);
        if (!input) return;

        // Create list element if it doesn't exist (e.g. deck name search)
        if (!list) {
            list = document.createElement('ul');
            list.id = listId;
            list.className = 'autocomplete-list';
            list.hidden = true;
            if (input.parentNode) input.parentNode.appendChild(list);
            else return;
        }

        var timer = null;
        var selectedIndex = -1;

        function clearList() {
            list.innerHTML = '';
            list.hidden = true;
            selectedIndex = -1;
        }

        function selectItem(item) {
            var data = {
                setCode: item.dataset.setCode,
                number: item.dataset.number,
                name: item.dataset.name,
            };
            if (keepValue) {
                input.value = data.name;
            }
            clearList();
            onSelect(data);
        }

        input.addEventListener('input', function () {
            clearTimeout(timer);
            var q = input.value.trim();
            if (q.length < 2) { clearList(); return; }
            timer = setTimeout(function () {
                fetch('/card-autocomplete?q=' + encodeURIComponent(q))
                    .then(function (r) { return r.json(); })
                    .then(function (results) {
                        list.innerHTML = '';
                        if (!results || results.length === 0) { list.hidden = true; return; }
                        results.forEach(function (card) {
                            var li = document.createElement('li');
                            li.textContent = card.name;
                            li.dataset.name = card.name;
                            li.dataset.setCode = card.setCode;
                            li.dataset.number = card.number;
                            li.addEventListener('mousedown', function (e) {
                                e.preventDefault();
                                selectItem(li);
                            });
                            list.appendChild(li);
                        });
                        list.hidden = false;
                        selectedIndex = -1;
                    });
            }, 150);
        });

        input.addEventListener('keydown', function (e) {
            var items = list.querySelectorAll('li');
            if (!items.length || list.hidden) {
                if (e.key === 'Enter' && onEnterEmpty) {
                    e.preventDefault();
                    onEnterEmpty();
                }
                return;
            }
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                selectedIndex = Math.min(selectedIndex + 1, items.length - 1);
                items.forEach(function (li, i) { li.classList.toggle('active', i === selectedIndex); });
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                selectedIndex = Math.max(selectedIndex - 1, 0);
                items.forEach(function (li, i) { li.classList.toggle('active', i === selectedIndex); });
            } else if (e.key === 'Enter' && selectedIndex >= 0) {
                e.preventDefault();
                selectItem(items[selectedIndex]);
            } else if (e.key === 'Escape') {
                clearList();
            }
        });

        input.addEventListener('blur', function () {
            setTimeout(clearList, 150);
        });
    }

    /* ─── Templates Tab ─── */
    function initTemplatesTab() {
        var select = $('#deck-template-select');
        var importBtn = $('#deck-template-import-btn');
        var preview = $('#deck-template-preview');
        if (!select) return;

        // Load templates into dropdown
        function loadTemplateList() {
            fetch('/api/template/list')
                .then(function(r) {
                    if (!r.ok) throw new Error('HTTP ' + r.status);
                    return r.json();
                })
                .then(function(templates) {
                    if (!Array.isArray(templates)) {
                        console.warn('Template list API returned non-array:', templates);
                        templates = [];
                    }
                    // Filter to card templates only (exclude guidelines)
                    var cardTmpls = templates.filter(function(t) { return t.type !== 'guideline'; });
                    var html = '<option value="">Select a template…</option>';
                    cardTmpls.forEach(function(t) {
                        var cardCount = (t.cards || []).reduce(function(s, c) { return s + (c.quantity || 1); }, 0);
                        html += '<option value="' + escapeAttr(t.name) + '">' + escapeHtml(t.name) + ' (' + cardCount + ' card' + (cardCount !== 1 ? 's' : '') + ')</option>';
                    });
                    select.innerHTML = html;
                    importBtn.disabled = true;
                    preview.textContent = cardTmpls.length === 0 ? 'No card templates yet. Create one on the Templates page.' : '';
                })
                .catch(function(err) {
                    console.error('Failed to load templates:', err);
                    select.innerHTML = '<option value="">(Failed to load templates — check console)</option>';
                });
        }

        loadTemplateList();

        // Reload template list each time the Templates tab is clicked
        var tplTab = document.querySelector('.tool-tab-btn[data-tool="templates"]');
        if (tplTab) {
            tplTab.addEventListener('click', function() {
                loadTemplateList();
            });
        }

        // Preview on selection
        select.addEventListener('change', function() {
            var name = select.value;
            if (!name) {
                importBtn.disabled = true;
                preview.textContent = '';
                return;
            }
            importBtn.disabled = false;

            fetch('/api/template/list')
                .then(function(r) { return r.json(); })
                .then(function(templates) {
                    var tmpl = (templates || []).find(function(t) { return t.name === name; });
                    if (tmpl) {
                        var total = (tmpl.cards || []).reduce(function(s, c) { return s + (c.quantity || 1); }, 0);
                        var cardCount = (tmpl.cards || []).length;
                        preview.textContent = total + ' total cards in ' + cardCount + ' unique card' + (cardCount !== 1 ? 's' : '') + '.';
                    }
                });
        });

        // Import
        importBtn.addEventListener('click', function() {
            var name = select.value;
            if (!name) return;

            importBtn.disabled = true;
            importBtn.textContent = 'Importing…';

            fetch('/api/template/list')
                .then(function(r) { return r.json(); })
                .then(function(templates) {
                    var tmpl = (templates || []).find(function(t) { return t.name === name; });
                    if (!tmpl || !tmpl.cards) {
                        showToast('Template not found or empty.');
                        return;
                    }

                    var imported = 0;
                    var skipped = 0;
                    tmpl.cards.forEach(function(card) {
                        var result = deck.addWithQuantity(card, card.quantity || 1);
                        if (result.ok) {
                            imported++;
                        } else {
                            skipped++;
                        }
                    });
                    renderAll();
                    saveCurrentDeck();
                    var msg = 'Imported ' + imported + ' card' + (imported !== 1 ? 's' : '') + ' from ' + tmpl.name + '.';
                    if (skipped > 0) msg += ' (' + skipped + ' skipped — deck full or limit reached)';
                    showToast(msg);
                })
                .catch(function() {
                    showToast('Failed to import template.');
                })
                .finally(function() {
                    importBtn.disabled = false;
                    importBtn.textContent = 'Import to Deck';
                });
        });

        // ── Guideline select within Templates tab ──
        var guidelineSelect = $('#deck-template-guideline-select');
        var guidelinePreview = $('#deck-template-guideline-preview');

        if (guidelineSelect) {
            loadGuidelineList();

            guidelineSelect.addEventListener('change', function() {
                deck.guideline = this.value || null;
                renderGuidelineProgress();
                saveCurrentDeck();
                // Sync header bar select
                var headerSelect = $('#deck-guideline-select');
                if (headerSelect) headerSelect.value = this.value;

                // Show preview of guideline targets
                if (!this.value || !guidelinePreview) {
                    if (guidelinePreview) guidelinePreview.textContent = '';
                    return;
                }
                var g = null;
                for (var i = 0; i < cachedGuidelineTemplates.length; i++) {
                    if (cachedGuidelineTemplates[i].name === this.value) {
                        g = cachedGuidelineTemplates[i];
                        break;
                    }
                }
                if (g && g.categories) {
                    var parts = ['Lands','Ramp','Draw','Removal','Core'].map(function(c) {
                        return c + ': ' + (g.categories[c] || 0);
                    });
                    guidelinePreview.textContent = parts.join(' · ');
                }
            });
        }
    }

    /* ─── Deck Outline Tab ─── */
    function renderOutline() {
        var container = $('#deck-outline');
        if (!container) return;

        var sections = deck.ensureOutline();
        var html = '';
        sections.forEach(function (sec, idx) {
            html += '<div class="deck-section outline-section" data-outline-index="' + idx + '">';
            html += '<div class="deck-section-header custom-section-header">';
            html += '<span class="deck-section-title">' + escapeHtml(sec.name || 'Untitled') + '</span>';
            html += '<button class="outline-rename-btn" data-outline-index="' + idx + '" title="Rename section">✎</button>';
            html += '<button class="outline-delete-btn" data-outline-index="' + idx + '" title="Delete section">✕</button>';
            html += '</div>';

            html += '<div class="outline-section-body" data-outline-index="' + idx + '">';
            html += '<textarea class="outline-text" data-outline-index="' + idx + '" placeholder="Write this section…" rows="3">' + escapeHtml(sec.text || '') + '</textarea>';

            var cards = sec.cards || [];
            if (cards.length === 0) {
                html += '<div class="section-empty-hint outline-drop-hint">Drop cards here to use as examples</div>';
            } else {
                html += '<div class="outline-cards">';
                cards.forEach(function (card, cIdx) {
                    html += '<div class="outline-card" data-outline-index="' + idx + '" data-card-index="' + cIdx + '">'
                        + '<img src="' + escapeAttr(card.imageUrl || '') + '" alt="' + escapeAttr(card.name || '') + '" loading="lazy">'
                        + '<span class="outline-card-name" title="' + escapeAttr(card.name || '') + '">' + escapeHtml(card.name || '') + '</span>'
                        + '<button class="outline-card-remove-btn" data-outline-index="' + idx + '" data-card-index="' + cIdx + '" title="Remove example">✕</button>'
                        + '</div>';
                });
                html += '</div>';
            }
            html += '</div></div>';
        });

        container.innerHTML = html;

        attachOutlineListeners();
        initOutlineDropZones();
    }

    function attachOutlineListeners() {
        // Textarea edits
        $$('#deck-outline .outline-text').forEach(function (ta) {
            ta.addEventListener('input', function () {
                var idx = parseInt(this.dataset.outlineIndex, 10);
                var sec = deck.outline[idx];
                if (!sec) return;
                sec.text = this.value;
                saveCurrentDeck();
            });
        });

        // Rename
        $$('#deck-outline .outline-rename-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var idx = parseInt(this.dataset.outlineIndex, 10);
                var sec = deck.outline[idx];
                if (!sec) return;
                var name = window.prompt('Rename section', sec.name || '');
                if (name === null) return;
                name = name.trim();
                if (!name) { showToast('Section name is required.'); return; }
                sec.name = name;
                renderOutline();
                saveCurrentDeck();
            });
        });

        // Delete
        $$('#deck-outline .outline-delete-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var idx = parseInt(this.dataset.outlineIndex, 10);
                deck.outline.splice(idx, 1);
                renderOutline();
                saveCurrentDeck();
            });
        });

        // Remove example card
        $$('#deck-outline .outline-card-remove-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var idx = parseInt(this.dataset.outlineIndex, 10);
                var cIdx = parseInt(this.dataset.cardIndex, 10);
                var sec = deck.outline[idx];
                if (!sec || !sec.cards) return;
                sec.cards.splice(cIdx, 1);
                renderOutline();
                saveCurrentDeck();
            });
        });
    }

    function initOutlineDropZones() {
        $$('#deck-outline .outline-section-body').forEach(function (body) {
            var idx = parseInt(body.dataset.outlineIndex, 10);
            setupDropZone(body, function (onComplete) {
                return function (dataTransfer) {
                    handleOutlineCardDrop(dataTransfer, idx, onComplete);
                };
            });
        });
    }

    function handleOutlineCardDrop(dataTransfer, outlineIndex, onComplete) {
        // Resolve a card from the drag and push an independent copy onto the
        // target outline section's example-card list. Does NOT move cards out of
        // deck.cards/deck.sections — outline examples are separate references.
        var sec = deck.outline[outlineIndex];
        if (!sec) { onComplete({ error: 'Outline section not found.' }); return; }

        function addCard(card) {
            if (!card || !card.uuid) { onComplete({ error: 'Could not identify a card from that drop.' }); return; }
            var copy = Object.assign({}, card, { quantity: 1, tags: [] });
            if (!sec.cards) sec.cards = [];
            sec.cards.push(copy);
            renderOutline();
            saveCurrentDeck();
            onComplete({ ok: true, cardName: card.name });
        }

        // Both copy ({setCode,number}) and move ({setCode,number,sourceSection,...})
        // payloads carry setCode+number, so resolve either via lookup.
        var payload = null;
        var mtgData = dataTransfer.getData('application/mtg-card');
        if (mtgData) {
            try { payload = JSON.parse(mtgData); } catch (e) { /* ignore */ }
        }
        if (!payload) {
            var moveData = dataTransfer.getData('application/mtg-card-move');
            if (moveData) {
                try { payload = JSON.parse(moveData); } catch (e) { /* ignore */ }
            }
        }

        if (payload && payload.setCode && payload.number) {
            lookupCardBySetNumber(payload.setCode, payload.number, function (card, err) {
                if (err) { onComplete({ error: err }); return; }
                addCard(card);
            });
            return;
        }

        var scryfallId = _extractScryfallIdFromTransfer(dataTransfer);
        if (scryfallId) {
            var droppedName = _extractCardNameFromTransfer(dataTransfer);
            lookupCardByScryfallId(scryfallId, function (card, err) {
                if (err) { onComplete({ error: err }); return; }
                addCard(card);
            }, droppedName);
            return;
        }

        onComplete({ error: 'Could not identify a card from that drop.' });
    }

    function initOutlineTab() {
        var addBtn = $('#outline-add-btn');
        if (!addBtn) return;

        addBtn.addEventListener('click', function () {
            if (!deck.outline) deck.outline = [];
            deck.outline.push({ name: 'New Section', text: '', cards: [] });
            renderOutline();
            saveCurrentDeck();
            showToast('Section added.');
        });

        var exportBtn = $('#outline-export-btn');
        if (exportBtn) {
            exportBtn.addEventListener('click', function () {
                var text = deck.toOutlineTextExport();
                if (!text.trim()) { showToast('Outline is empty.'); return; }
                copyTextToClipboard(text, function () {
                    showToast('Outline copied to clipboard.');
                });
            });
        }

        renderOutline();
    }

    function initToolDropZone(dropId, loadingId, errorId, onFound) {
        var zone = document.getElementById(dropId);
        var loading = document.getElementById(loadingId);
        var errorEl = document.getElementById(errorId);
        if (!zone) return;

        var dragCounter = 0;
        registerDropZone(zone, function () {
            dragCounter = 0;
            zone.classList.remove('drop-active');
        });

        function showError(msg) {
            if (!errorEl) return;
            errorEl.textContent = msg;
            errorEl.hidden = false;
            setTimeout(function () { errorEl.hidden = true; }, 5000);
        }

        function handleDrop(e) {
            e.preventDefault();
            dragCounter = 0;
            zone.classList.remove('drop-active');

            // 1. Internal drag from search results (direct setCode/number)
            var mtgData = e.dataTransfer.getData('application/mtg-card');
            if (mtgData) {
                try {
                    var parsed = JSON.parse(mtgData);
                    if (loading) loading.hidden = false;
                    lookupCardBySetNumber(parsed.setCode, parsed.number, function (card, err) {
                        if (loading) loading.hidden = true;
                        if (err) { showError(err); return; }
                        onFound(card);
                    });
                    return;
                } catch (err) { /* fall through */ }
            }

            // 2. External image / file / URL drop
            var scryfallId = _extractScryfallIdFromTransfer(e.dataTransfer);

            if (scryfallId) {
                if (loading) loading.hidden = false;
                var droppedName = _extractCardNameFromTransfer(e.dataTransfer);
                lookupCardByScryfallId(scryfallId, function (card, err) {
                    if (loading) loading.hidden = true;
                    if (err) { showError(err); return; }
                    onFound(card);
                }, droppedName);
            } else {
                showError('Could not identify a Magic card from that image. Try searching by name.');
            }
        }

        zone.addEventListener('dragenter', function (e) {
            e.preventDefault();
            dragCounter++;
            zone.classList.add('drop-active');
        });

        zone.addEventListener('dragover', function (e) {
            e.preventDefault();
        });

        zone.addEventListener('dragleave', function () {
            dragCounter--;
            if (dragCounter === 0) {
                zone.classList.remove('drop-active');
            }
        });

        zone.addEventListener('drop', handleDrop);
    }

    /* ── Text Import ─── */
    function initTextImport() {
        var openBtn = $('#deck-text-import-btn');
        var overlay = $('#text-import-overlay');
        var closeBtn = $('#text-import-close');
        var goBtn = $('#text-import-go-btn');
        var textarea = $('#text-import-textarea');
        var statusEl = $('#text-import-status');
        var replaceCb = $('#text-import-replace-cb');

        if (!openBtn || !overlay) return;

        function openModal() {
            overlay.hidden = false;
            overlay.classList.add('open');
            textarea.focus();
        }

        function closeModal() {
            overlay.classList.remove('open');
            overlay.hidden = true;
            textarea.value = '';
            replaceCb.checked = false;
            if (statusEl) {
                statusEl.textContent = '';
                statusEl.className = 'text-import-status';
            }
        }

        openBtn.addEventListener('click', openModal);

        closeBtn.addEventListener('click', closeModal);

        overlay.addEventListener('click', function (e) {
            if (e.target === overlay) closeModal();
        });

        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && overlay.classList.contains('open')) {
                closeModal();
            }
        });

        // Parse text and import cards
        goBtn.addEventListener('click', function () {
            var raw = textarea.value.trim();
            if (!raw) {
                showTextImportStatus('Paste a card list first.', 'error');
                return;
            }

            var lines = raw.split('\n').filter(function (l) { return l.trim(); });
            // Common one-line formats: "1 Sol Ring", "1x Sol Ring",
            // "1 Sol Ring (LTC) 123", plus comments/section headers.
            // Bare names default to quantity 1.
            var sectionHeaders = {
                'commander': true, 'deck': true, 'mainboard': true,
                'main deck': true, 'sideboard': true, 'maybeboard': true,
                'companion': true
            };
            var entries = [];
            for (var i = 0; i < lines.length; i++) {
                var line = lines[i].trim();
                if (!line || line.indexOf('//') === 0) continue;
                if (sectionHeaders[line.toLowerCase()]) continue;

                var m = line.match(/^(\d+)\s*[xX]?\s+(.+)/);
                var qty = 1;
                var cardName = line;
                if (m) {
                    qty = parseInt(m[1], 10);
                    cardName = m[2].trim();
                }
                // Strip a Moxfield/Archidekt suffix: "Name (SET) 123 [*F*]".
                cardName = cardName.replace(
                    /\s+\([A-Za-z0-9]{2,8}\)\s+[A-Za-z0-9★-]+\s*(?:\*[^*]*\*)?\s*$/,
                    ''
                ).trim();
                if (!cardName) continue;
                entries.push({ qty: qty, name: cardName });
            }

            if (entries.length === 0) {
                showTextImportStatus('No cards found in input.', 'error');
                return;
            }

            // Check deck capacity (only if not replacing)
            if (!replaceCb.checked) {
                var totalToAdd = entries.reduce(function (s, e) { return s + e.qty; }, 0);
                var currentTotal = deck.getTotalCount();
                if (currentTotal + totalToAdd > MAX_CARDS) {
                    showTextImportStatus(
                        'Adding ' + totalToAdd + ' cards would exceed the ' + MAX_CARDS + '-card limit. Deck currently has ' + currentTotal + ' cards.',
                        'error'
                    );
                    return;
                }
            }

            showTextImportStatus('Looking up ' + entries.length + ' cards…', '');
            goBtn.disabled = true;

            // Look up each card, then add all at once
            var pending = entries.length;
            var found = [];
            var notFound = [];

            entries.forEach(function (entry) {
                lookupCardByName(entry.name, function (card, err) {
                    pending--;
                    if (err) {
                        notFound.push(entry.name);
                    } else {
                        found.push({ card: card, qty: entry.qty });
                    }

                    if (pending <= 0) {
                        // All lookups done — add cards
                        goBtn.disabled = false;

                        // Replace mode: clear card contents but keep the deck
                        // name, outline, guideline, and pricing options so the
                        // import can still autosave and the deck keeps its
                        // identity. Do not clear when every lookup failed.
                        if (replaceCb.checked && found.length > 0) {
                            deck.clearContents();
                        }

                        var added = 0;

                        found.forEach(function (item) {
                            var result = deck.addWithQuantity(item.card, item.qty);
                            if (result.ok) {
                                added += item.qty;
                            }
                            if (result.error) {
                                // Show the error but continue importing other cards
                                notFound.push(item.card.name + ' (' + result.error + ')');
                            }
                        });

                        renderAll();
                        saveCurrentDeck();

                        var msg = 'Imported ' + added + ' cards.';
                        if (notFound.length > 0) {
                            msg += ' Not found: ' + notFound.join(', ');
                        }
                        showTextImportStatus(msg, notFound.length > 0 ? 'error' : 'success');

                        if (added > 0) {
                            showToast(msg);
                            if (notFound.length === 0) {
                                closeModal();
                            }
                        }
                    }
                });
            });
        });

        function showTextImportStatus(msg, cls) {
            if (!statusEl) return;
            statusEl.textContent = msg;
            statusEl.className = 'text-import-status' + (cls ? ' ' + cls : '');
        }
    }

    /* ── Section Management UI ── */
    function initSectionManagement() {
        var addBtn = $('#section-add-btn');
        var addForm = $('#section-add-form');
        var addInput = $('#section-add-input');
        var confirmBtn = $('#section-add-confirm');
        var cancelBtn = $('#section-add-cancel');

        if (!addBtn || !addForm) return;

        // Show the inline form
        addBtn.addEventListener('click', function () {
            addForm.hidden = false;
            addBtn.hidden = true;
            if (addInput) {
                addInput.value = '';
                addInput.focus();
            }
        });

        // Cancel
        if (cancelBtn) {
            cancelBtn.addEventListener('click', function () {
                addForm.hidden = true;
                addBtn.hidden = false;
            });
        }

        // Add input — submit on Enter
        if (addInput) {
            addInput.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    submitAddSection();
                }
                if (e.key === 'Escape') {
                    addForm.hidden = true;
                    addBtn.hidden = false;
                }
            });
        }

        if (confirmBtn) {
            confirmBtn.addEventListener('click', function () {
                submitAddSection();
            });
        }

        function submitAddSection() {
            var name = addInput ? addInput.value.trim() : '';
            var result = deck.createSection(name);
            if (result.error) {
                showToast(result.error);
                return;
            }
            addForm.hidden = true;
            addBtn.hidden = false;
            renderAll();
            saveCurrentDeck();
            showToast('Section "' + result.name + '" created.');
        }

        // Preset buttons (Sideboard, Maybeboard)
        $$('.section-preset-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var name = this.dataset.name;
                if (!deck.sections) deck.sections = Object.create(null);
                if (hasOwn(deck.sections, name)) {
                    showToast('Section "' + name + '" already exists.');
                    return;
                }
                var result = deck.createSection(name);
                if (result.error) {
                    showToast(result.error);
                    return;
                }
                renderAll();
                saveCurrentDeck();
                showToast('Section "' + result.name + '" created.');
            });
        });
    }
    function initGuideline() {
        loadGuidelineList();

        // Re-fresh guideline list when Templates tab is clicked (new guidelines may have been created)
        var tplTab = document.querySelector('.tool-tab-btn[data-tool="templates"]');
        if (tplTab) {
            tplTab.addEventListener('click', function() {
                loadGuidelineList();
            });
        }

        // Guideline select change
        var select = $('#deck-guideline-select');
        if (select) {
            select.addEventListener('change', function() {
                deck.guideline = this.value || null;
                renderGuidelineProgress();
                saveCurrentDeck();
            });
        }
    }

    /* ── Card Hover Preview ── */
    var hoverPreviewEl = null;
    var hoverTimeout = null;
    var hoverActiveRow = null;

    /* ── History Delete Button ── */
    function initHistoryDeleteButton() {
        var btn = $('#deck-history-delete-btn');
        if (!btn) return;
        btn.addEventListener('click', function () {
            if (!deck.name) { showToast('Save your deck first.'); return; }
            if (!confirm('Delete all change history for "' + deck.name + '"? This cannot be undone.')) return;
            fetch('/api/deck/history/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: deck.name }),
            })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data.success || data.error === 'History not found.') {
                    showToast('History deleted.');
                } else {
                    showToast(data.error || 'Failed to delete history.');
                }
            })
            .catch(function () { showToast('Network error.'); });
        });
    }

    function checkHistoryReminder() {
        if (!deck.name) return;
        fetch('/api/deck/history/check?threshold_days=' + historyWarningDays)
            .then(function (r) { return r.json(); })
            .then(function (data) {
                var match = (data.reminders || []).find(function (r) { return r.deck === deck.name; });
                if (match) {
                    showToast('No changes in ' + match.days + ' days. Consider clearing history to save space.', 10000);
                }
            })
            .catch(function () { /* ignore */ });
    }

    function initCardHoverPreview() {
        // Create the preview element once, reuse it
        hoverPreviewEl = document.createElement('img');
        hoverPreviewEl.className = 'card-hover-preview';
        hoverPreviewEl.style.display = 'none';
        document.body.appendChild(hoverPreviewEl);

        // Delegate mouseover on both main deck sections and custom sections
        function onMouseOver(e) {
            // Skip if still inside the same row (moving between row children)
            var newRow = e.target.closest('.deck-card-row');
            if (newRow === hoverActiveRow) return;

            var row = newRow;
            // Don't show preview over buttons — they have their own interactions
            if (e.target.closest('button')) return;

            if (!row) {
                clearTimeout(hoverTimeout);
                hoverActiveRow = null;
                hoverPreviewEl.style.display = 'none';
                return;
            }

            var imageUrl = row.dataset.imageUrl;
            if (!imageUrl) return;

            hoverActiveRow = row;
            clearTimeout(hoverTimeout);
            hoverTimeout = setTimeout(function () {
                hoverPreviewEl.src = imageUrl;
                hoverPreviewEl.style.display = '';
                positionPreview(e);
            }, 250);
        }

        function onMouseOut(e) {
            // Only hide if we left the row entirely
            var related = e.relatedTarget;
            var leavingRow = e.target.closest('.deck-card-row');
            var enteringRow = related ? related.closest('.deck-card-row') : null;
            if (leavingRow === enteringRow) return; // staying in same row

            clearTimeout(hoverTimeout);
            hoverActiveRow = null;
            hoverPreviewEl.style.display = 'none';
        }

        function onMouseMove(e) {
            if (hoverPreviewEl.style.display !== 'none') {
                positionPreview(e);
            }
        }

        function positionPreview(e) {
            var previewW = 400;
            var previewH = 560;
            var left = e.clientX + 16;
            var top = e.clientY - previewH / 2;

            // Keep within viewport
            if (left + previewW > window.innerWidth) left = e.clientX - previewW - 16;
            if (top < 8) top = 8;
            if (top + previewH > window.innerHeight - 8) top = window.innerHeight - previewH - 8;

            hoverPreviewEl.style.left = left + 'px';
            hoverPreviewEl.style.top = top + 'px';
        }

        var deckEl = document.querySelector('.deck-builder-panel .panel-body');
        if (deckEl) {
            deckEl.addEventListener('mouseover', onMouseOver);
            deckEl.addEventListener('mouseout', onMouseOut);
            deckEl.addEventListener('mousemove', onMouseMove);
        }
    }

    function historyDate(value) {
        if (!value) return '';
        var date = new Date(value);
        return isNaN(date.getTime()) ? String(value) : date.toLocaleString();
    }

    function initHistoryTab() {
        var tab = document.querySelector('.tool-tab-btn[data-tool="history"]');
        if (tab) tab.addEventListener('click', loadHistoryTab);
        var snapshotBtn = $('#history-snapshot-btn');
        if (snapshotBtn) snapshotBtn.addEventListener('click', snapshotDeckVersion);
        var refreshBtn = $('#history-refresh-btn');
        if (refreshBtn) refreshBtn.addEventListener('click', loadHistoryTab);
    }

    function historyStatus(text, kind) {
        var el = $('#history-status');
        if (!el) return;
        el.textContent = text || '';
        el.className = 'history-status ' + (kind || '');
    }

    function loadHistoryTab() {
        var versionsEl = $('#deck-versions-list');
        var historyEl = $('#deck-history-list');
        if (!deck.name) {
            if (versionsEl) versionsEl.innerHTML = '<p class="history-empty">Save the deck first.</p>';
            if (historyEl) historyEl.innerHTML = '<p class="history-empty">Save the deck first.</p>';
            return;
        }
        var name = encodeURIComponent(deck.name);
        Promise.all([
            fetch('/api/deck/versions?deck=' + name).then(function (r) { return r.json(); }),
            fetch('/api/deck/history?deck=' + name).then(function (r) { return r.json(); })
        ]).then(function (results) {
            renderVersions(results[0].versions || []);
            renderHistoryEvents(results[1].history || []);
        }).catch(function () {
            historyStatus('Could not load history.', 'error');
        });
    }

    function renderVersions(versions) {
        var el = $('#deck-versions-list');
        if (!el) return;
        if (!versions.length) {
            el.innerHTML = '<p class="history-empty">No versions yet. Click “Snapshot current”.</p>';
            return;
        }
        el.innerHTML = versions.map(function (version) {
            return '<div class="history-version-row">' +
                '<div><strong>' + escapeHtml(version.commander || 'No commander') + '</strong>' +
                '<div class="history-version-meta">' + escapeHtml(historyDate(version.createdAt)) +
                ' · ' + escapeHtml(version.total) + ' cards</div></div>' +
                '<div class="history-version-actions">' +
                    '<button type="button" data-version-diff="' + escapeAttr(version.filename) + '">Diff</button>' +
                    '<button type="button" data-version-restore="' + escapeAttr(version.filename) + '">Restore</button>' +
                '</div>' +
            '</div>';
        }).join('');
        el.querySelectorAll('[data-version-diff]').forEach(function (btn) {
            btn.addEventListener('click', function () { loadVersionDiff(btn.dataset.versionDiff); });
        });
        el.querySelectorAll('[data-version-restore]').forEach(function (btn) {
            btn.addEventListener('click', function () { restoreVersion(btn.dataset.versionRestore); });
        });
    }

    function renderHistoryEvents(events) {
        var el = $('#deck-history-list');
        if (!el) return;
        if (!events.length) {
            el.innerHTML = '<p class="history-empty">No change events yet.</p>';
            return;
        }
        el.innerHTML = events.slice().reverse().slice(0, 100).map(function (event) {
            var card = event.card && event.card.name ? event.card.name : '';
            var action = event.action === 'remove' ? '−' : '+';
            var section = event.section && event.section !== 'main' ? ' · ' + event.section : '';
            return '<div class="history-event-row">' +
                '<div><strong>' + escapeHtml(action + ' ' + card) + '</strong>' +
                '<div class="history-event-meta">' + escapeHtml(historyDate(event.timestamp)) + escapeHtml(section) + '</div></div>' +
                '<span class="history-event-meta">' + escapeHtml(event.quantity || 1) + '</span>' +
            '</div>';
        }).join('');
    }

    function snapshotDeckVersion() {
        if (!deck.name) { historyStatus('Save the deck first.', 'error'); return; }
        historyStatus('Saving snapshot…');
        // Snapshot the live editor state, not the possibly-stale on-disk save
        // (autosave is debounced). The server accepts a full deck object.
        fetch('/api/deck/versions/snapshot', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: deck.name, deck: deck.toExport() })
        }).then(function (r) { return r.json(); }).then(function (data) {
            if (data.error) throw new Error(data.error);
            if (!data.success) { historyStatus('No snapshot created (' + data.reason + ').', 'error'); return; }
            historyStatus('Snapshot created.', 'ok');
            loadHistoryTab();
        }).catch(function (err) { historyStatus(err.message, 'error'); });
    }

    function restoreVersion(filename) {
        if (!deck.name) return;
        if (!window.confirm('Restore this version? The current deck will be snapshotted first.')) return;
        // A pending debounced save would fire after the restore write and
        // overwrite the restored file. Cancel it before the request.
        if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
        needsSave = false;
        fetch('/api/deck/versions/restore', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ deck: deck.name, filename: filename })
        }).then(function (r) { return r.json(); }).then(function (data) {
            if (data.error) throw new Error(data.error);
            historyStatus('Version restored.', 'ok');
            loadSavedDeckByName(deck.name);
            loadHistoryTab();
        }).catch(function (err) { historyStatus(err.message, 'error'); });
    }

    function loadVersionDiff(filename) {
        if (!deck.name) return;
        var diffEl = $('#deck-version-diff');
        fetch('/api/deck/version/diff?deck=' + encodeURIComponent(deck.name) +
              '&filename=' + encodeURIComponent(filename))
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data.error) throw new Error(data.error);
                var c = data.comparison || {};
                var s = c.summary || {};
                var html = '<h4>Current deck vs snapshot</h4>' +
                    '<div>+' + escapeHtml(s.added || 0) + ' added · −' +
                    escapeHtml(s.removed || 0) + ' removed · ' +
                    escapeHtml(s.changed || 0) + ' quantity changes' +
                    (s.moved ? ' · ' + escapeHtml(s.moved) + ' section moves' : '') +
                    (s.marked ? ' · ' + escapeHtml(s.marked) + ' removal marks' : '') +
                    (s.retagged ? ' · ' + escapeHtml(s.retagged) + ' tag changes' : '') +
                    (s.notes ? ' · ' + escapeHtml(s.notes) + ' note changes' : '') +
                    (s.printing ? ' · ' + escapeHtml(s.printing) + ' printing swaps' : '') +
                    '</div>';
                function list(title, items, formatter) {
                    if (!items || !items.length) return '';
                    return '<h4>' + escapeHtml(title) + '</h4><ul>' + items.map(function (item) {
                        return '<li>' + escapeHtml(item.name) + ' ' +
                            formatter(item) + '</li>';
                    }).join('') + '</ul>';
                }
                html += list('Only in current', c.removed, function () { return ''; });
                html += list('Only in snapshot', c.added, function () { return ''; });
                html += list('Quantity changes', c.changed, function (item) {
                    return '(' + escapeHtml(item.from) + ' → ' + escapeHtml(item.to) + ')';
                });
                html += list('Section moves', c.moves, function (item) {
                    return '(' + escapeHtml(item.from) + ' → ' + escapeHtml(item.to) + ')';
                });
                html += list('Removal marks', c.marked, function (item) {
                    return '(' + (item.from ? 'marked' : 'unmarked') + ' → ' +
                        (item.to ? 'marked' : 'unmarked') + ')';
                });
                html += list('Tag changes', c.retagged, function (item) {
                    return '(' + escapeHtml((item.from || []).join(', ') || 'none') + ' → ' +
                        escapeHtml((item.to || []).join(', ') || 'none') + ')';
                });
                html += list('Note changes', c.notes, function (item) {
                    return '(' + escapeHtml(item.from || 'none') + ' → ' +
                        escapeHtml(item.to || 'none') + ')';
                });
                html += list('Printing swaps', c.printing, function (item) {
                    var from = (item.from && (item.from.setCode + ' ' + item.from.number)) || '?';
                    var to = (item.to && (item.to.setCode + ' ' + item.to.number)) || '?';
                    return '(' + escapeHtml(from) + ' → ' + escapeHtml(to) + ')';
                });
                diffEl.innerHTML = html;
                diffEl.hidden = false;
            }).catch(function (err) { historyStatus(err.message, 'error'); });
    }

    function init() {
        initToolTabs();
        initPanelCollapse();
        initSearch();
        initDropZones();
        initDropZoneCleanup();
        initButtons();
        initSortSelect();
        initGroupSelect();
        initOverflowSelect();
        initQuickAdd();
        initSectionManagement();
        initGuideline();
        initHistoryTab();
        initHandSim();
        initPowerPanel();

        // Read config from Flask session
        if (window._mtgConfig) {
            globalPricingStore = window._mtgConfig.pricingStore || 'usd';
            historyWarningDays = window._mtgConfig.historyWarningDays || 30;
        }

        initRefreshPricesButton();
        initPricingStoreSelect();
        initSectionIncludeCheckboxes();
        initHistoryDeleteButton();
        enableGlobalDrag();
        enableCardPanelAddToDeck();
        initCardContextMenus();
        initTagHoverPreview();

        // Listen for eval data from embedded Commander Eval iframe
        window.addEventListener('message', function (e) {
            if (!e.data || e.data.type !== 'mtg-eval-data') return;
            deck.evalData = e.data.data;
            saveCurrentDeck();
        });

        // Click on deck card rows opens the card detail side panel
        // Click on deck section headers toggles collapse
        var deckSections = $('#deck-sections');
        if (deckSections) {
            deckSections.addEventListener('click', function (e) {
                // Section header toggle
                var header = e.target.closest('.deck-section-header');
                if (header && !e.target.closest('button')) {
                    toggleSection(header);
                    return;
                }
                // Don't open panel when clicking buttons
                if (e.target.closest('button')) return;
                var row = e.target.closest('.deck-card-row');
                if (!row) return;
                var setCode = row.dataset.setCode;
                var number = row.dataset.number;
                if (setCode && number) {
                    closeTagPopover();
                    openPanel(setCode, number);
                }
            });
        }

        // Click on custom section card rows opens the card detail side panel
        // Click on custom section headers toggles collapse
        var customSections = $('#custom-sections');
        if (customSections) {
            customSections.addEventListener('click', function (e) {
                // Section header toggle — exclude delete button clicks
                var header = e.target.closest('.custom-section-header');
                if (header && !e.target.closest('.section-delete-btn')) {
                    toggleSection(header);
                    return;
                }

                if (e.target.closest('button')) return;
                var row = e.target.closest('.deck-card-row');
                if (!row) return;
                var setCode = row.dataset.setCode;
                var number = row.dataset.number;
                if (setCode && number) {
                    closeTagPopover();
                    openPanel(setCode, number);
                }
            });
        }

        // Card hover preview — show card image on mouse hover
        initCardHoverPreview();

        // Flush any pending debounced save when the user navigates away.
        // Do not clear the timer here: on visibilitychange the page may stay
        // alive, so the debounced fetch is a fallback if the beacon is rejected.
        window.addEventListener('beforeunload', function () {
            if (needsSave && deck.name) {
                saveDeckToServer(deck, true);  // fire-and-forget via sendBeacon
            }
            flushHistory(true); // fire-and-forget history events
        });

        // Also flush on visibility change (tab close / mobile background)
        window.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'hidden') {
                if (needsSave && deck.name) {
                    // Use a keepalive fetch (not sendBeacon) so, if the page
                    // stays alive, the response's content hash updates the
                    // optimistic-concurrency token. beforeunload still uses
                    // the beacon fallback for a real close.
                    saveDeckToServer(deck, false, true);
                }
                flushHistory(true); // fire-and-forget history events
            }
        });

        // Load tag catalog first, then load deck
        var urlParams = new URLSearchParams(window.location.search);
        var deckName = urlParams.get('deck');
        loadTagCatalog(function () {
            if (deckName) {
                // URLSearchParams already percent-decodes; a second decode
                // throws for names containing a literal "%".
                loadSavedDeckByName(deckName);
            } else {
                renderAll();
            }
        });

        // Link to saved decks page when empty
        var emptyState = $('#deck-empty-state');
        if (emptyState) {
            emptyState.innerHTML = '<p>No cards yet. Search for cards or drag-and-drop to start building.</p>';
        }
    }

    // Run on DOM ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

})();
