"""Execution tests for the Deck Builder's pure logic (static/deck-builder.js).

The deck builder is a single ~3,900-line ES5 IIFE with no module system, so the
pure functions and the `Deck` data model are normally only reachable through the
DOM. This harness loads the file into a QuickJS context, stubs the DOM/browser
globals with autovivifying Proxies, and neutralizes the auto-running `init()`
bootstrap so the IIFE body still defines every internal function but never
reaches for real DOM/fetch.

The pure functions are then exposed on a `__exposed` global and driven through a
JSON round-trip bridge (in: `json.dumps`, out: `JSON.stringify` + `json.loads`).

Why this matters: the goal is to refactor deck-builder.js (dedupe the two
tag-popover builders, remove the dead `STORAGE_PREFIX`/`renderTagFilterBar`
symbols, etc.) without breaking behavior. These execution tests pin the current
behavior of the logic most likely to move during that refactor, so a regression
surfaces as a failing assertion rather than a broken page.
"""

import json

import pytest

import quickjs

SRC_PATH = "static/deck-builder.js"


# --------------------------------------------------------------------------- #
# Harness — transform + stub globals + expose internals
# --------------------------------------------------------------------------- #

# The auto-run tail. We replace it so `init()` never executes, but every
# function declaration in the IIFE body is still defined.
_AUTORUN_TAIL = """    // Run on DOM ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

})();"""

# Replaces the tail: expose the pure logic on `globalThis.__exposed` (closure
# aware, so `deck`/`priceCache`/etc. resolve to the IIFE's own bindings).
_EXPOSE_JS = """    // ── test harness: expose pure logic (closure-aware) ──
    function __db_reset() {
        deck = new Deck();
        priceCache = {};
        globalPricingStore = 'usd';
        currentSort = 'name';
        historyBuffer.length = 0;
        cachedGuidelineTemplates = [];
        categorizedCards = {};
        handSimResult = null;
        handSimResultSignature = '';
        handSimHistory = [];
        handSimHistoryKey = null;
        handSimKeepLimit = HAND_SIM_DEFAULT_KEEP;
        handSimSelectedRunId = null;
        handSimTagSelection = {};
        handSimAddedCards = [];
        handSimRemovedCards = [];
        try { localStorage.clear(); } catch (e) { /* ignore */ }
        // Re-bind the exposed slots to the IIFE's own (new) variables. Reaching
        // into the object literal here avoids the copy-on-assign aliasing that
        // primitive globals (priceCache, globalPricingStore) otherwise hit.
        __exposed.deck = deck;
        __exposed.priceCache = priceCache;
        __exposed.globalPricingStore = globalPricingStore;
        __exposed.currentSort = currentSort;
        __exposed.getDeckPricingStore = getDeckPricingStore;
        __exposed.getCardPrice = getCardPrice;
        __exposed.computeDeckCost = computeDeckCost;
        __exposed.isOffColorCard = isOffColorCard;
        __exposed.sortCardsForDisplay = sortCardsForDisplay;
    }
    globalThis.__exposed = {
        parseTypes: parseTypes,
        classifyCard: classifyCard,
        buildHandSimPool: buildHandSimPool,
        simulateHands: simulateHands,
        simulateTurns: simulateTurns,
        turnSimParseCost: turnSimParseCost,
        turnSimCanPay: turnSimCanPay,
        powerPlanListHtml: powerPlanListHtml,
        powerPlanAdd: powerPlanAdd,
        powerSimSignature: powerSimSignature,
        goldfishIsFresh: goldfishIsFresh,
        handSimSignature: handSimSignature,
        handSimDefaultRoles: handSimDefaultRoles,
        handSimBuildHtml: handSimBuildHtml,
        handSimAddRun: handSimAddRun,
        handSimSyncHistoryForDeck: handSimSyncHistoryForDeck,
        handSimLandColors: handSimLandColors,
        handSimColorList: handSimColorList,
        applyHandSimAdjustments: applyHandSimAdjustments,
        resolveHandSimDropCard: resolveHandSimDropCard,
        handSimValidateAdjustments: handSimValidateAdjustments,
        _setHandSimAdjustmentLists: function (added, removed) {
            handSimAddedCards = added || [];
            handSimRemovedCards = removed || [];
        },
        _getHandSimState: function () {
            return {
                keep: handSimKeepLimit,
                key: handSimHistoryKey,
                length: handSimHistory.length,
                history: handSimHistory
            };
        },
        getCardRoles: getCardRoles,
        getPrimaryCategory: getPrimaryCategory,
        analysisPayload: analysisPayload,
        replaceCommander: replaceCommander,
        isUnsafeSectionName: isUnsafeSectionName,
        searchResultCardHtml: searchResultCardHtml,
        Deck: Deck,
        getSectionKey: getSectionKey,
        getManaValueGroup: getManaValueGroup,
        compareManaValueGroups: compareManaValueGroups,
        getColorGroup: getColorGroup,
        compareColorGroups: compareColorGroups,
        renderCardTagSummary: renderCardTagSummary,
        renderCardRow: renderCardRow,
        gameChangerBadgeHtml: gameChangerBadgeHtml,
        isGameChangerCard: isGameChangerCard,
        sortCardsForDisplay: sortCardsForDisplay,
        shouldShowQuantityWarning: shouldShowQuantityWarning,
        isOffColorCard: isOffColorCard,
        renderManaSymbols: renderManaSymbols,
        renderManaChips: renderManaChips,
        escapeAttr: escapeAttr,
        getDeckPricingStore: getDeckPricingStore,
        getCardPrice: getCardPrice,
        formatPrice: formatPrice,
        computeDeckCost: computeDeckCost,
        _extractScryfallId: _extractScryfallId,
        _extractScryfallIdFromTransfer: _extractScryfallIdFromTransfer,
        _extractCardNameFromTransfer: _extractCardNameFromTransfer,
        deck: deck,
        priceCache: priceCache,
        globalPricingStore: globalPricingStore,
        currentSort: currentSort,
        // Setters that mutate the IIFE's own closure variables (a plain property
        // assignment on __exposed would only change the exposed slot, not the
        // closure the functions actually read).
        _setSort: function (s) { currentSort = s; },
        _setGlobalStore: function (s) { globalPricingStore = s; },
        _reset: __db_reset
    };

})();"""

# Browser globals the IIFE references at load time (window._goSearchPage,
# window._goSimilarPage assignments; `$`/`$$` are function declarations so they
# only touch document when *called*). A Proxy whose every property is itself
# lets any `window.x.y.z = ...` or `document.createElement` no-op safely.
_GLOBALS_JS = """
function __viv() {
    var f = function () { return __viv(); };
    return new Proxy(f, {
        get: function (t, k) {
            if (k === Symbol.toPrimitive) return function () { return ''; };
            if (k === 'toString') return function () { return '[stub]'; };
            return __viv();
        },
        set: function (t, k, v) { return true; },
        apply: function () { return __viv(); },
        construct: function () { return __viv(); }
    });
}
var window = __viv();
var document = __viv();
var navigator = __viv();
var __lsData = {};
var localStorage = {
    getItem: function (k) {
        return Object.prototype.hasOwnProperty.call(__lsData, k) ? __lsData[k] : null;
    },
    setItem: function (k, v) { __lsData[k] = String(v); },
    removeItem: function (k) { delete __lsData[k]; },
    clear: function () { __lsData = {}; }
};
var fetch = function () { return Promise.resolve({ json: function () { return Promise.resolve({}); }, ok: true }); };
var XMLHttpRequest = function () { this.status = 0; this.responseText = ''; this.open = function () {}; this.send = function () {}; };
var Blob = function () {};
var MutationObserver = function () { this.observe = function () {}; this.disconnect = function () {}; };
var URLSearchParams = function () { this.get = function () { return null; }; };
var setTimeout = function () { return 0; };
var clearTimeout = function () {};
"""


def _transformed_source():
    src = open(SRC_PATH).read()
    assert _AUTORUN_TAIL in src, "auto-run tail moved — update the harness transform"
    return src.replace(_AUTORUN_TAIL, _EXPOSE_JS)


class JSBridge:
    """Wraps a QuickJS context with deck-builder loaded, exposing `run`.

    `run(expr)` evaluates an arbitrary JS expression and returns its value as a
    Python object via a JSON.stringify round-trip. `reset()` restores the IIFE's
    singleton state (deck, priceCache, sort) between tests.
    """

    def __init__(self):
        self.ctx = quickjs.Context()
        self.ctx.eval(_GLOBALS_JS)
        self.ctx.eval(_transformed_source())

    def run(self, expr):
        """Evaluate `expr`, return its JSON round-trip as Python.

        `undefined` (e.g. a void function) round-trips to None, same as null.
        """
        raw = self.ctx.eval("JSON.stringify(" + expr + ")")
        return json.loads(raw) if raw is not None else None

    def eval(self, expr):
        """Evaluate `expr` for side effects only."""
        self.ctx.eval(expr)

    def reset(self):
        self.eval("__exposed._reset();")


@pytest.fixture(scope="session")
def js():
    bridge = JSBridge()
    yield bridge


@pytest.fixture(autouse=True)
def _fresh_state(js):
    """Every test starts from clean singleton state (deck/priceCache/sort)."""
    js.reset()
    yield


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def card(**over):
    """A minimally-shaped card object for the Deck model / classification."""
    base = {
        "uuid": "u1",
        "setCode": "SET",
        "number": "1",
        "name": "Card",
        "types": "Creature",
        "type": "Creature",  # full type line (distinct from comma-separated `types`)
        "supertypes": "",
        "subtypes": "",
        "text": "",
        "colors": "",
        "colorIdentity": "",
        "manaCost": "",
        "manaValue": 3,
        "quantity": 1,
        "scryfallId": "",
        "tags": [],
        "note": "",
        "imageUrl": "",
    }
    base.update(over)
    return base


def js_card(c, **over):
    """Serialize a Python card dict into a JS object literal (drops null-free)."""
    merged = dict(c)
    merged.update(over)
    return json.dumps(merged)


# --------------------------------------------------------------------------- #
# parseTypes
# --------------------------------------------------------------------------- #

def test_parseTypes_splits_trims_lowercases(js):
    r = js.run("__exposed.parseTypes(' Creature, Land , Instant ')")
    assert r == ["creature", "land", "instant"]


def test_parseTypes_handles_empty_and_whitespace(js):
    assert js.run("__exposed.parseTypes('')") == []
    assert js.run("__exposed.parseTypes('  ,  , ')") == []
    assert js.run("__exposed.parseTypes(null)") == []
    assert js.run("__exposed.parseTypes(undefined)") == []


def test_parseTypes_no_dedup_preserves_order(js):
    r = js.run("__exposed.parseTypes('Creature, Creature, Land')")
    assert r == ["creature", "creature", "land"]


# --------------------------------------------------------------------------- #
# classifyCard
# --------------------------------------------------------------------------- #

def test_classify_tag_override_wins(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Creature", text="", tags=["Draw"])) + ")")
    assert r == "Draw"


def test_classify_tag_override_case_insensitive(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Creature", text="destroy target creature", tags=["removal"])) + ")")
    assert r == "Removal"


def test_classify_lands(js):
    assert js.run("__exposed.classifyCard(" + js_card(card(types="Land")) + ")") == "Lands"
    # Basic lands carry supertypes="Basic" but still types="Land" (the type line,
    # not the comma list). The classifier keys off `types` containing "land".
    assert js.run("__exposed.classifyCard(" + js_card(
        card(types="Land", supertypes="Basic")) + ")") == "Lands"


def test_classify_ramp_land_search(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Sorcery", text="Search your library for a land card")) + ")")
    assert r == "Ramp"


def test_classify_ramp_mana_rock(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Artifact", text="Add {C}{C} to your mana pool")) + ")")
    assert r == "Ramp"


def test_classify_ramp_mana_dork(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Creature", text="{T}: Add {G} to your mana pool")) + ")")
    assert r == "Ramp"


def test_classify_ramp_ritual(js):
    # The ritual rule matches `(instant|sorcery)` against the full type *line*
    # (`card.type`), so the card must carry `type: "Instant"`.
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Instant", type="Instant", text="Add {R}{R}{R} to your mana pool")) + ")")
    assert r == "Ramp"


def test_classify_ramp_land_to_battlefield(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Sorcery", text="Put a land card onto the battlefield")) + ")")
    assert r == "Ramp"


def test_classify_ramp_treasure(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Instant", text="Create a Treasure token")) + ")")
    assert r == "Ramp"


def test_classify_removal_targeted_and_wipes(js):
    cases = [
        "Destroy target creature.",
        "Exile target permanent.",
        "Counter target spell.",
        "Destroy all creatures.",
        "Exile all graveyards.",
        "Target player sacrifices a creature.",
    ]
    for text in cases:
        assert js.run("__exposed.classifyCard(" + js_card(card(
            types="Instant", text=text)) + ")") == "Removal", text


def test_classify_removal_damage(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Sorcery", text="Deal 3 damage to target creature")) + ")")
    assert r == "Removal"


def test_classify_draw_plain(js):
    assert js.run("__exposed.classifyCard(" + js_card(card(
        types="Sorcery", text="Draw two cards")) + ")") == "Draw"


def test_classify_draw_hate_excluded(js):
    # "can't draw" / "draw step" / "draw more than" must NOT classify as Draw.
    assert js.run("__exposed.classifyCard(" + js_card(card(
        types="Enchantment", text="Players can't draw cards")) + ")") == "Core"
    assert js.run("__exposed.classifyCard(" + js_card(card(
        types="Enchantment", text="You draw an extra card in your draw step")) + ")") == "Core"
    assert js.run("__exposed.classifyCard(" + js_card(card(
        types="Enchantment", text="No player may draw more than one card")) + ")") == "Core"


def test_classify_loot_excluded(js):
    # Draw + discard (loot) must not count as pure card advantage.
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Instant", text="Draw a card, then discard a card")) + ")")
    assert r == "Core"


def test_classify_core_fallback(js):
    r = js.run("__exposed.classifyCard(" + js_card(card(
        types="Creature", text="Vigilance, trample")) + ")")
    assert r == "Core"


# --------------------------------------------------------------------------- #
# Deck model — commander
# --------------------------------------------------------------------------- #

def test_deck_add_legendary_creature_as_commander(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var res = d.addCard(%s);
        return { res: res, name: d.commander && d.commander.name, total: d.getTotalCount() };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True,
                           isCreature=True, colorIdentity="W")))
    assert r["res"]["isCommander"] is True
    assert r["name"] == "The General"
    assert r["total"] == 1


def test_deck_second_legendary_blocked(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);
        var res = d.addCard(%s);
        return res;
    })()""" % (js_card(card(uuid="u1", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2", isLegendary=True, isCreature=True))))
    assert "error" in r and "Commander slot already filled" in r["error"]


def test_deck_readd_same_commander_ok(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);
        var res = d.addCard(%s);
        return res;
    })()""" % (js_card(card(uuid="u1", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u1", isLegendary=True, isCreature=True))))
    assert r.get("isCommander") is True


def test_deck_addCard_rejects_missing_uuid(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.addCard({ name: 'No UUID' });
    })()""")
    assert r["error"] == "Invalid card data."


# --------------------------------------------------------------------------- #
# Deck model — main deck (99)
# --------------------------------------------------------------------------- #

def test_deck_add_regular_card(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var res = d.addCard(%s);
        return { res: res, cards: d.cards.length, total: d.getTotalCount() };
    })()""" % js_card(card(uuid="u1", name="Creature One")))
    assert r["res"]["ok"] is True
    assert r["cards"] == 1
    assert r["total"] == 1


def test_deck_add_same_card_increments_quantity(js):
    # Basic lands are the singleton exception.
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);
        d.addCard(%s);
        return { cards: d.cards.length, qty: d.cards[0].quantity, total: d.getTotalCount() };
    })()""" % (
        js_card(card(uuid="u1", name="Forest", supertypes="Basic")),
        js_card(card(uuid="u1", name="Forest", supertypes="Basic")),
    ))
    assert r["cards"] == 1
    assert r["qty"] == 2
    assert r["total"] == 2


def test_deck_singleton_limit(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var first = d.addCard(%s);
        var second = d.addCard(%s);
        return { qty: d.cards[0].quantity, first: first, second: second };
    })()""" % (js_card(card(uuid="u1")), js_card(card(uuid="u1"))))
    assert r["qty"] == 1
    assert r["first"]["ok"] is True
    assert r["second"]["error"] == "Only one copy of this card is allowed in a Commander deck."


def test_deck_any_number_exemption(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.addCard(c);
        d.addCard(c);
        return d.cards[0].quantity;
    })()""" % js_card(card(
        uuid="u1", name="Hare Apparent",
        text="A deck can have any number of cards named Hare Apparent.")))
    assert r == 2


def test_deck_100_card_cap_overflows_to_maybeboard(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        for (var i = 0; i < 100; i++) {
            d.addCard({ uuid: 'u' + i, name: 'Card' + i, types: 'Creature', quantity: 1 });
        }
        var res = d.addCard({ uuid: 'overflow', name: 'Overflow', types: 'Creature' });
        return {
            total: d.getTotalCount(),
            res: res,
            maybeboard: d.sections['Maybeboard'] || []
        };
    })()""")
    assert r["total"] == 100
    assert r["res"]["ok"] is True
    assert r["res"]["overflow"] is True
    assert r["res"]["section"] == "Maybeboard"
    assert r["res"]["createdSection"] is True
    assert r["maybeboard"][0]["name"] == "Overflow"


def test_deck_overflow_section_roundtrips(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        d.overflowSection = 'Sideboard';
        var d2 = new __exposed.Deck();
        d2.fromImport(d.toExport());
        return { section: d2.overflowSection, hasSideboard: !!d2.sections['Sideboard'] };
    })()""")
    assert r["section"] == "Sideboard"
    assert r["hasSideboard"] is True


def test_deck_overflow_uses_selected_section(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        d.overflowSection = 'Sideboard';
        for (var i = 0; i < 100; i++) {
            d.addCard({ uuid: 'u' + i, name: 'Card' + i, types: 'Creature', quantity: 1 });
        }
        var res = d.addCard({ uuid: 'overflow', name: 'Overflow', types: 'Creature' });
        return {
            res: res,
            sideboard: d.sections['Sideboard'] || [],
            maybeboard: d.sections['Maybeboard'] || []
        };
    })()""")
    assert r["res"]["overflow"] is True
    assert r["res"]["section"] == "Sideboard"
    assert r["res"]["createdSection"] is False
    assert r["sideboard"][0]["name"] == "Overflow"
    assert r["maybeboard"] == []


def test_deck_addCardTo99_rejects_current_commander(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.commander = c;
        var res = d.addCardTo99(c);
        return { res: res, cards: d.cards.length, total: d.getTotalCount(),
                 commander: d.commander ? d.commander.name : null };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert "already your commander" in r["res"]["error"]
    assert r["cards"] == 0
    assert r["total"] == 1
    assert r["commander"] == "The General"


def test_deck_addCardTo99_allows_other_legendary_creature(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.commander = %s;
        var res = d.addCardTo99(%s);
        return { res: res, cards: d.cards.map(function (c) { return c.name; }),
                 total: d.getTotalCount() };
    })()""" % (
        js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)),
        js_card(card(uuid="u2", name="Lieutenant", isLegendary=True, isCreature=True)),
    ))
    assert r["res"]["ok"] is True
    assert r["cards"] == ["Lieutenant"]
    assert r["total"] == 2


def test_deck_replaceCommander_removes_existing_99_copy(js):
    r = js.run("""(function () {
        // replaceCommander is a closure helper and operates on the singleton.
        var d = __exposed.deck;
        var c = %s;
        d.addCardTo99(c);
        var promoted = __exposed.replaceCommander(c);
        return { promoted: promoted, cards: d.cards.length, total: d.getTotalCount(),
                 commander: d.commander && d.commander.name };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert r["promoted"] is True
    assert r["cards"] == 0
    assert r["total"] == 1
    assert r["commander"] == "The General"


def test_deck_addCard_promotes_existing_99_copy_to_commander(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.addCardTo99(c);       // no commander yet -> main deck
        var res = d.addCard(c); // promotes it to the commander slot
        return { res: res, cards: d.cards.length, total: d.getTotalCount(),
                 commander: d.commander && d.commander.name };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert r["res"]["isCommander"] is True
    assert r["cards"] == 0
    assert r["total"] == 1
    assert r["commander"] == "The General"


def test_deck_fromImport_drops_commander_copy_from_main(js):
    r = js.run("""(function () {
        var commander = %s;
        var other = %s;
        var d = new __exposed.Deck();
        d.fromImport({
            name: 'Legacy Save',
            commander: commander,
            cards: [Object.assign({}, commander, { quantity: 1 }), other]
        });
        return {
            names: d.cards.map(function (c) { return c.name; }),
            total: d.getTotalCount(),
            commander: d.commander && d.commander.name
        };
    })()""" % (
        js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)),
        js_card(card(uuid="u2", name="Sol Ring", types="Artifact")),
    ))
    assert r["names"] == ["Sol Ring"]
    assert r["total"] == 2          # commander + Sol Ring, not 3
    assert r["commander"] == "The General"


def test_deck_getTotalCount_does_not_double_count_stale_commander_copy(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.commander = c;
        d.cards = [Object.assign({}, c, { quantity: 1 })];
        return d.getTotalCount();
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert r == 1


def test_deck_addWithQuantity_rejects_current_commander(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.commander = c;
        var res = d.addWithQuantity(c, 1);
        return { res: res, cards: d.cards.length, total: d.getTotalCount() };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert "already your commander" in r["res"]["error"]
    assert r["cards"] == 0
    assert r["total"] == 1


def test_deck_move_commander_copy_to_main_is_rejected(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var c = %s;
        d.commander = c;
        d.createSection('Sideboard');
        d.addToSection('Sideboard', c);
        var res = d.moveCardBetweenSections(d.sections['Sideboard'][0], 'Sideboard', '');
        return { error: res.error, main: d.cards.length,
                 side: d.sections['Sideboard'].length };
    })()""" % js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)))
    assert "already your commander" in r["error"]
    assert r["main"] == 0
    assert r["side"] == 1


# --------------------------------------------------------------------------- #
# Deck model — sections
# --------------------------------------------------------------------------- #

def test_deck_addToSection_requires_existing_section(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.addToSection('Maybeboard', %s);
    })()""" % js_card(card(uuid="u1")))
    assert "does not exist" in r["error"]


def test_deck_section_add_increment_remove(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Maybeboard');
        d.addToSection('Maybeboard', %s);
        d.addToSection('Maybeboard', %s);
        var count = d.getSectionCount('Maybeboard');
        var removed = d.removeFromSection('Maybeboard', 'u1');
        return { count: count, removed: removed, after: d.getSectionCount('Maybeboard') };
    })()""" % (js_card(card(uuid="u1")), js_card(card(uuid="u1"))))
    assert r["count"] == 2
    assert r["removed"] is True
    assert r["after"] == 0


def test_deck_setSectionQuantity(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        var ok = d.setSectionQuantity('Sideboard', 'u1', 3);
        var bad = d.setSectionQuantity('Sideboard', 'u1', 0);
        return { ok: ok, qty: d.sections['Sideboard'][0].quantity, bad: bad };
    })()""" % js_card(card(uuid="u1")))
    assert r["ok"] is True
    assert r["qty"] == 3
    assert r["bad"] is False


def test_deck_createSection_validation(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var empty = d.createSection('   ');
        var reserved = d.createSection('main');
        var ok = d.createSection('Custom');
        var dup = d.createSection('Custom');
        return { empty: empty, reserved: reserved, ok: ok, dup: dup };
    })()""")
    assert r["empty"]["error"] == "Section name is required."
    assert r["reserved"]["error"] == "Reserved name."
    assert r["ok"]["ok"] is True and r["ok"]["name"] == "Custom"
    assert r["dup"]["error"] == "Section already exists."


def test_deck_deleteSection(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Temp');
        var ok = d.deleteSection('Temp');
        var missing = d.deleteSection('Temp');
        return { ok: ok, missing: missing };
    })()""")
    assert r["ok"]["ok"] is True
    assert r["missing"]["error"] == "Section not found."


def test_deck_moveCardBetweenSections_preserves_quantity(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 3);
        d.createSection('Sideboard');
        d.moveCardBetweenSections(d.cards[0], '', 'Sideboard');
        var inSection = d.getSectionCount('Sideboard');
        var inMain = d.cards.length;
        var qty = d.sections['Sideboard'][0].quantity;
        d.moveCardBetweenSections(d.sections['Sideboard'][0], 'Sideboard', '');
        return { inSection: inSection, inMain: inMain, qty: qty, mainQty: d.cards[0].quantity };
    })()""" % js_card(card(uuid="u1", name="Island", supertypes="Basic")))
    assert r["inSection"] == 3
    assert r["inMain"] == 0
    assert r["qty"] == 3
    assert r["mainQty"] == 3  # quantity survives the round-trip


def test_deck_moveCardBetweenSections_merges_duplicate_uuid(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        // Same uuid already in the target section at qty 2.
        d.addToSection('Sideboard', %s);
        d.sections['Sideboard'][0].quantity = 2;
        // Add the same uuid to the main deck (qty 1), then move it into Sideboard.
        d.addCardTo99(%s);
        d.moveCardBetweenSections(d.cards[0], '', 'Sideboard');
        return { sideboardLen: d.sections['Sideboard'].length, qty: d.sections['Sideboard'][0].quantity, mainLen: d.cards.length };
    })()""" % (js_card(card(uuid="u1")), js_card(card(uuid="u1"))))
    assert r["sideboardLen"] == 1      # no duplicate entry
    assert r["qty"] == 3               # 2 + 1 merged
    assert r["mainLen"] == 0           # removed from source


def test_deck_moveCardBetweenSections_missing_target_keeps_source(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        // Move into a nonexistent section must error and NOT remove from source.
        var result = d.moveCardBetweenSections(d.sections['Sideboard'][0], 'Sideboard', 'Nope');
        return { error: result.error, stillThere: d.sections['Sideboard'].length };
    })()""" % js_card(card(uuid="u1")))
    assert "does not exist" in r["error"]
    assert r["stillThere"] == 1


# --------------------------------------------------------------------------- #
# Deck model — remove / quantities / totals / clear / CI
# --------------------------------------------------------------------------- #

def test_deck_removeCard_commander_and_main(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);          // commander
        d.addCard(%s);          // main
        var remCmd = d.removeCard('u1');
        var remMain = d.removeCard('u2');
        var missing = d.removeCard('u9');
        return { remCmd: remCmd, commander: d.commander, remMain: remMain, missing: missing };
    })()""" % (js_card(card(uuid="u1", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2"))))
    assert r["remCmd"] is True
    assert r["commander"] is None
    assert r["remMain"] is True
    assert r["missing"] is False


def test_deck_addWithQuantity_bulk_and_cap(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var ok = d.addWithQuantity(%s, 10);
        var qty = d.cards[0].quantity;
        var over = d.addWithQuantity({ uuid: 'big', name: 'Big' }, 200);
        return { ok: ok, qty: qty, over: over };
    })()""" % js_card(card(uuid="u1", name="Forest", supertypes="Basic")))
    assert r["ok"]["ok"] is True
    assert r["qty"] == 10
    assert "exceed" in r["over"]["error"]


def test_deck_addWithQuantity_allows_basic_lands(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 30);
        return d.cards[0].quantity;
    })()""" % js_card(card(uuid="u1", name="Forest", supertypes="Basic")))
    assert r == 30


def test_deck_addWithQuantity_rejects_multiple_nonbasics(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.addWithQuantity(%s, 2);
    })()""" % js_card(card(uuid="u1")))
    assert "Only one copy" in r["error"]


def test_deck_setQuantity_rollback_over_cap(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        // 98 unique cards -> 98 in the 99, then 'u98' at qty 1 -> total 99.
        for (var i = 0; i < 98; i++) d.addWithQuantity({ uuid: 'u' + i, name: 'C' + i }, 1);
        d.addWithQuantity(%s, 1);   // 'u98' basic land, total now 99
        var ok = d.setQuantity('u98', 2);   // would be 100 -> allowed
        var over = d.setQuantity('u98', 5); // would be 103 -> rollback to 2
        return { ok: ok, over: over, qty: d.cards[d.cards.length-1].quantity, total: d.getTotalCount() };
    })()""" % js_card(card(uuid="u98", name="Island", supertypes="Basic")))
    assert r["ok"] is True
    assert r["over"] is False
    assert r["qty"] == 2     # rolled back to the pre-failed quantity
    assert r["total"] == 100  # still 100, rollback happened


def test_deck_getTotalCount_includes_commander(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);   // commander
        d.addCard(%s);   // main
        d.addCard(%s);   // main (same card -> qty 2)
        return d.getTotalCount();
    })()""" % (js_card(card(uuid="u1", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2", name="Forest", supertypes="Basic")),
               js_card(card(uuid="u2", name="Forest", supertypes="Basic"))))
    assert r == 3  # 1 commander + 2 basic-land copies


def test_deck_clear_resets_everything(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.name = 'My Deck';
        d.addCard(%s);
        d.addCard(%s);
        d.createSection('Sideboard');
        d.clear();
        return { name: d.name, commander: d.commander, cards: d.cards.length,
                 sections: Object.keys(d.sections).length };
    })()""" % (js_card(card(uuid="u1", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2"))))
    assert r == {"name": "", "commander": None, "cards": 0, "sections": 0}


def test_deck_getCommanderCI(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);
        return d.getCommanderCI();
    })()""" % js_card(card(uuid="u1", isLegendary=True, isCreature=True, colorIdentity="W, U")))
    assert r == "W, U"


# --------------------------------------------------------------------------- #
# Deck model — toExport / fromImport round-trip
# --------------------------------------------------------------------------- #

def test_deck_toExport_fromImport_roundtrip(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.name = 'Test Deck';
        d.addCard(%s);             // commander
        d.addWithQuantity(%s, 2);  // main x2
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        var exported = d.toExport();

        var d2 = new __exposed.Deck();
        d2.fromImport(exported);

        return {
            name: d2.name,
            commander: d2.commander && d2.commander.name,
            mainCount: d2.getTotalCount(),
            sideCount: d2.getSectionCount('Sideboard'),
            mainQty: d2.cards[0].quantity,
            hasTags: Array.isArray(d2.cards[0].tags)
        };
    })()""" % (js_card(card(uuid="u1", name="Gen", isLegendary=True, isCreature=True, colorIdentity="W")),
               js_card(card(uuid="u2", name="Two-of", supertypes="Basic", tags=["Draw"])),
               js_card(card(uuid="u3", name="Side", types="Instant"))))
    assert r["name"] == "Test Deck"
    assert r["commander"] == "Gen"
    assert r["mainCount"] == 3      # 1 commander + 2 copies of Two-of
    assert r["sideCount"] == 1
    assert r["mainQty"] == 2
    assert r["hasTags"] is True


def test_deck_fromImport_defaults_quantity_and_tags(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.fromImport({ cards: [{ uuid: 'u1', name: 'NoQty' }] });
        return { qty: d.cards[0].quantity, tags: d.cards[0].tags };
    })()""")
    assert r["qty"] == 1
    assert r["tags"] == []


# --------------------------------------------------------------------------- #
# Deck model — card notes
# --------------------------------------------------------------------------- #

def test_deck_setCardNote_main_deck(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        var result = d.setCardNote('u1', '', 'Tutor target — fetch Sol Ring');
        return { ok: result.ok, note: d.cards[0].note };
    })()""" % js_card(card(uuid="u1")))
    assert r["ok"] is True
    assert r["note"] == "Tutor target — fetch Sol Ring"


def test_deck_setCardNote_section(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        var result = d.setCardNote('u1', 'Sideboard', 'Board in vs control');
        return { ok: result.ok, note: d.sections['Sideboard'][0].note, mainUntouched: d.cards.length };
    })()""" % js_card(card(uuid="u1")))
    assert r["ok"] is True
    assert r["note"] == "Board in vs control"
    assert r["mainUntouched"] == 0


def test_deck_setCardNote_missing_card(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.setCardNote('nope', '', 'x');
    })()""")
    assert "not found" in r["error"]


def test_deck_setCardNote_clears_with_empty_string(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.setCardNote('u1', '', 'old note');
        d.setCardNote('u1', '', '');
        return d.cards[0].note;
    })()""" % js_card(card(uuid="u1")))
    assert r == ""


def test_deck_note_survives_toExport_roundtrip(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.setCardNote('u1', '', 'A persistent note');
        var exported = d.toExport();
        var d2 = new __exposed.Deck();
        d2.fromImport(exported);
        return d2.cards[0].note;
    })()""" % js_card(card(uuid="u1")))
    assert r == "A persistent note"


def test_deck_setRemovalMark_main_and_section(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        var mainResult = d.setRemovalMark('u1', '', true);
        var sectionResult = d.setRemovalMark('u2', 'Sideboard', true);
        return {
            mainOk: mainResult.ok,
            sectionOk: sectionResult.ok,
            mainMarked: d.cards[0].markedForRemoval,
            sectionMarked: d.sections['Sideboard'][0].markedForRemoval
        };
    })()""" % (js_card(card(uuid="u1")), js_card(card(uuid="u2"))))
    assert r["mainOk"] is True
    assert r["sectionOk"] is True
    assert r["mainMarked"] is True
    assert r["sectionMarked"] is True


def test_deck_clearRemovalMark_removes_flag(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.setRemovalMark('u1', '', true);
        d.setRemovalMark('u1', '', false);
        return {
            marked: !!d.cards[0].markedForRemoval,
            hasKey: Object.prototype.hasOwnProperty.call(d.cards[0], 'markedForRemoval')
        };
    })()""" % js_card(card(uuid="u1")))
    assert r["marked"] is False
    assert r["hasKey"] is False


def test_deck_removalMark_survives_toExport_roundtrip(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.setRemovalMark('u1', '', true);
        var d2 = new __exposed.Deck();
        d2.fromImport(d.toExport());
        return d2.cards[0].markedForRemoval;
    })()""" % js_card(card(uuid="u1")))
    assert r is True


def test_renderCardRow_marks_replacement_candidate(js):
    r = js.run("__exposed.renderCardRow(%s)" % js_card(card(uuid="u1", markedForRemoval=True)))
    assert "marked-for-removal" in r


def test_renderCardRow_labels_game_changer(js):
    r = js.run("__exposed.renderCardRow(%s)" % js_card(card(
        uuid="u1", name="Rhystic Study", isGameChanger=True,
        gameChangerCategories=["Resource Advantage"])))
    assert "card-gamechanger-badge" in r
    assert ">Game Changer<" in r
    assert "Resource Advantage" in r


def test_renderCardRow_omits_game_changer_badge_for_regular_card(js):
    r = js.run("__exposed.renderCardRow(%s)" % js_card(card(
        uuid="u1", name="Sol Ring", isGameChanger=False,
        gameChangerCategories=[])))
    assert "card-gamechanger-badge" not in r
    assert ">Game Changer<" not in r


def test_isGameChangerCard_accepts_string_and_category_fallbacks(js):
    assert js.run("__exposed.isGameChangerCard({isGameChanger: '1'})") is True
    assert js.run("__exposed.isGameChangerCard({isGameChanger: 'true'})") is True
    assert js.run("__exposed.isGameChangerCard({gameChangerCategories: ['Tutors']})") is True
    assert js.run("__exposed.isGameChangerCard({isGameChanger: false, gameChangerCategories: []})") is False


def test_removalReportData_groups_cuts_and_same_type_replacements(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 1);
        d.setRemovalMark('cut1', '', true);
        d.addWithQuantity(%s, 1);
        d.createSection('Maybeboard');
        d.addToSection('Maybeboard', %s);
        d.addToSection('Maybeboard', %s);
        d.createSection('Sideboard');
        d.addToSection('Sideboard', %s);
        var report = d.removalReportData();
        return {
            cutCount: report.cutCount,
            replacementCount: report.replacementCount,
            groups: report.groups.map(function (g) {
                return {
                    type: g.type,
                    cuts: g.cuts.map(function (e) { return e.card.name; }),
                    replacements: g.replacements.map(function (e) { return e.card.name; }),
                    sections: g.replacements.map(function (e) { return e.section; })
                };
            })
        };
    })()""" % (
        js_card(card(uuid="cut1", name="Cut Creature", types="Creature", note="Too slow")),
        js_card(card(uuid="keep1", name="Keep Creature", types="Creature")),
        js_card(card(uuid="rep1", name="Replacement Creature", types="Creature", note="Better rate")),
        js_card(card(uuid="rep2", name="Replacement Instant", types="Instant")),
        js_card(card(uuid="rep3", name="Sideboard Creature", types="Creature")),
    ))
    assert r["cutCount"] == 1
    assert r["replacementCount"] == 2
    assert [g["type"] for g in r["groups"]] == ["Creature"]
    group = r["groups"][0]
    assert group["cuts"] == ["Cut Creature"]
    assert group["replacements"] == ["Replacement Creature", "Sideboard Creature"]
    assert group["sections"] == ["Maybeboard", "Sideboard"]


def test_removalReportHTML_includes_images_notes_and_type_groups(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.name = 'Report Deck';
        d.addWithQuantity(%s, 1);
        d.setRemovalMark('cut1', '', true);
        d.createSection('Maybeboard');
        d.addToSection('Maybeboard', %s);
        var html = d.toRemovalReportHTML(function (size, scryfallId) {
            return 'data:image/test;base64,' + scryfallId;
        });
        return {
            hasType: html.indexOf('<h2 class="type-title">Creature') !== -1,
            hasCut: html.indexOf('Cut Creature') !== -1,
            hasReplacement: html.indexOf('Replacement Creature') !== -1,
            hasCutImage: html.indexOf('data:image/test;base64,cut-scryfall') !== -1,
            hasReplacementImage: html.indexOf('data:image/test;base64,rep-scryfall') !== -1,
            hasCutNote: html.indexOf('Too slow') !== -1,
            hasReplacementNote: html.indexOf('Better rate') !== -1,
            hasReportTitle: html.indexOf('Report Deck — Removal &amp; Replacement Report') !== -1,
            hasPreview: html.indexOf('id="card-image-preview"') !== -1,
            hasHoverHandler: html.indexOf('mouseenter') !== -1
        };
    })()""" % (
        js_card(card(uuid="cut1", name="Cut Creature", types="Creature",
                     note="Too slow", scryfallId="cut-scryfall")),
        js_card(card(uuid="rep1", name="Replacement Creature", types="Creature",
                     note="Better rate", scryfallId="rep-scryfall")),
    ))
    assert r["hasType"] is True
    assert r["hasCut"] is True
    assert r["hasReplacement"] is True
    assert r["hasCutImage"] is True
    assert r["hasReplacementImage"] is True
    assert r["hasCutNote"] is True
    assert r["hasReplacementNote"] is True
    assert r["hasReportTitle"] is True
    assert r["hasPreview"] is True
    assert r["hasHoverHandler"] is True


# --------------------------------------------------------------------------- #
# Deck model — toTextExport (Moxfield / Archidekt deckbox text)
# --------------------------------------------------------------------------- #

def test_deck_toTextExport_commander_and_main(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);             // commander
        d.addWithQuantity(%s, 2);  // main x2
        return d.toTextExport();
    })()""" % (js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2", name="Mountain", supertypes="Basic"))))
    assert r == "1 The General\n\n2 Mountain\n"


def test_deck_toTextExport_sections_and_empty_omitted(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);
        d.addWithQuantity(%s, 3);
        d.createSection('Sideboard');
        d.createSection('Maybeboard');
        d.createSection('Empty Custom');
        d.addToSection('Sideboard', %s);
        d.addToSection('Maybeboard', %s);
        return d.toTextExport();
    })()""" % (js_card(card(uuid="u1", name="Gen", isLegendary=True, isCreature=True)),
               js_card(card(uuid="u2", name="Mountain", supertypes="Basic")),
               js_card(card(uuid="u3", name="Pyroblast", types="Instant")),
               js_card(card(uuid="u4", name="Extra", types="Instant"))))
    assert r == (
        "1 Gen\n"
        "\n"
        "3 Mountain\n"
        "\n"
        "Sideboard\n"
        "1 Pyroblast\n"
        "\n"
        "Maybeboard\n"
        "1 Extra\n"
    )


def test_deck_toTextExport_empty_deck(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.toTextExport();
    })()""")
    assert r == "\n"


# --------------------------------------------------------------------------- #
# Deck model — toOutlineTextExport (copy-pasteable outline)
# --------------------------------------------------------------------------- #

def test_deck_toOutlineTextExport_sections_and_examples(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.outline = [
            { name: 'Description', text: 'A spellslinger deck.', cards: [
                %s, %s
            ] },
            { name: 'Strategy', text: 'Ramp into a big turn.', cards: [] },
            { name: 'How to Win', text: '', cards: [] },
        ];
        return d.toOutlineTextExport();
    })()""" % (js_card(card(uuid="u1", name="Sol Ring")),
               js_card(card(uuid="u2", name="Arcane Signet"))))
    assert r == (
        "Description\n"
        "A spellslinger deck.\n"
        "Example cards: Sol Ring, Arcane Signet\n"
        "\n"
        "Strategy\n"
        "Ramp into a big turn.\n"
    )


def test_deck_toOutlineTextExport_empty_outline(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        return d.toOutlineTextExport();
    })()""")
    assert r == "\n"


def test_deck_ensureOutline_seeds_editable_defaults(js):
    # A fresh deck used to render three default sections without writing them
    # into deck.outline, so every edit/drop handler found undefined. ensureOutline
    # must seed the model on first read.
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var sections = d.ensureOutline();
        sections[0].text = 'A spellslinger deck.';
        return {
            count: d.outline.length,
            text: d.outline[0].text,
            names: d.outline.map(function (s) { return s.name; })
        };
    })()""")
    assert r["count"] == 3
    assert r["text"] == "A spellslinger deck."
    assert r["names"] == ["Description", "Strategy", "How to Win"]


# --------------------------------------------------------------------------- #
# Deck model — toPresentationHTML (self-contained presentation export)
# --------------------------------------------------------------------------- #

def _presentation_html(js, deck_expr):
    """Render a presentation with a fake imgResolver that returns a data URI."""
    return js.run("""(function () {
        var d = """ + deck_expr + """;
        return d.toPresentationHTML(function (size, id) {
            return 'data:image/jpeg;base64,' + size + ':' + id;
        });
    })()""")


def test_renderManaChips_basic_and_empty(js):
    r = js.run("__exposed.renderManaChips('{2}{W}{U}')")
    assert '<span class="mc mc-2">2</span>' in r
    assert '<span class="mc mc-w">W</span>' in r
    assert '<span class="mc mc-u">U</span>' in r
    assert js.run("__exposed.renderManaChips('')") == ""


def test_renderManaChips_hybrid_collapses_to_first_color(js):
    r = js.run("__exposed.renderManaChips('{W/U}')")
    assert '<span class="mc mc-w">W/U</span>' in r


def test_deck_toPresentationHTML_renders_outline_sections(js):
    html = _presentation_html(js, """(function () {
        var d = new __exposed.Deck();
        d.name = 'Test Deck';
        d.addCard(%s);             // commander
        d.outline = [
            { name: 'Strategy', text: 'Cheat things out', cards: [%s] },
            { name: 'How to Win', text: '', cards: [] }
        ];
        return d;
    })()""" % (js_card(card(uuid="u1", name="The General", isLegendary=True, isCreature=True,
                           type="Legendary Creature — Human", types="Creature",
                           manaCost="{2}{W}{B}", colorIdentity="W,B", text="Whenever...",
                           scryfallId="abc123")),
               js_card(card(uuid="u2", name="Sol Ring", types="Artifact", manaCost="{1}",
                           text="{T}: Add {C}{C}.", scryfallId="def456"))))

    # Commander hero + outline narrative
    assert "The General" in html
    assert "<h2>Strategy</h2>" in html
    assert "Cheat things out" in html
    assert "<h2>How to Win</h2>" in html
    # Example card rendered as a clickable thumbnail with the fake resolver URI
    assert 'class="card"' in html
    assert "Sol Ring" in html
    assert "data:image/jpeg;base64,normal:abc123" in html
    assert "data:image/jpeg;base64,small:def456" in html
    # Enlarged card image is inlined for the click-to-view modal
    assert "data:image/jpeg;base64,normal:def456" in html
    # No mana cost, type line, or oracle text on individual cards
    assert "card-mana" not in html
    assert "card-type" not in html
    assert "card-body" not in html
    assert "{T}: Add {C}{C}." not in html
    # Modal markup present for the enlarged-image view
    assert 'id="card-modal"' in html
    # No evalData content leaked into the export
    assert "Kill-on-sight" not in html
    assert "Strengths" not in html
    assert "Deck-Building Priorities" not in html
    # No external dependencies
    assert "<link" not in html
    assert 'src="http' not in html


def test_deck_toPresentationHTML_defaults_empty_outline(js):
    html = _presentation_html(js, """(function () {
        var d = new __exposed.Deck();
        d.addCard(%s);             // commander
        return d;                  // no outline set
    })()""" % js_card(card(uuid="u1", name="Gen", isLegendary=True, isCreature=True,
                          scryfallId="abc123")))

    assert "Gen" in html
    # Default section headings are seeded when outline is absent/empty
    assert "<h2>Description</h2>" in html
    assert "<h2>Strategy</h2>" in html
    assert "<h2>How to Win</h2>" in html
    # No eval-derived content
    assert "Kill-on-sight" not in html
    assert "Strengths" not in html
    assert "Deck-Building Priorities" not in html
    # No external dependencies
    assert "<link" not in html
    assert 'src="http' not in html


def test_deck_outline_round_trip(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.outline = [
            { name: 'Description', text: 'A note', cards: [%s] },
            { name: 'Strategy', text: 'Line 1\\nLine 2', cards: [] }
        ];
        var json = JSON.stringify(d.toExport());
        var d2 = new __exposed.Deck();
        d2.fromImport(JSON.parse(json));
        return JSON.stringify(d2.outline);
    })()""" % js_card(card(uuid="u9", name="Example Card", scryfallId="ex1")))

    assert "Description" in r
    assert "A note" in r
    assert "Strategy" in r
    assert "Line 1\\nLine 2" in r
    assert "Example Card" in r
    # clear() resets the outline
    r2 = js.run("""(function () {
        var d = new __exposed.Deck();
        d.outline = [{ name: 'X', text: 'y', cards: [] }];
        d.clear();
        return d.outline.length;
    })()""")
    assert r2 == 0


# --------------------------------------------------------------------------- #
# getSectionKey / sortCardsForDisplay / warnings / color identity
# --------------------------------------------------------------------------- #

def test_getSectionKey_priority_order(js):
    # getSectionKey splits the comma-separated `types` list and returns the first
    # token in TYPE_ORDER. "Artifact Creature" is a single (unknown) type token
    # -> "Other"; "Creature, Artifact" yields "Creature" (Creature precedes
    # Artifact in TYPE_ORDER).
    r = js.run("""(function () {
        return [
            __exposed.getSectionKey({ types: 'Creature, Artifact' }),
            __exposed.getSectionKey({ types: 'Instant' }),
            __exposed.getSectionKey({ types: 'Land' }),
            __exposed.getSectionKey({ types: 'Weird New Type' })
        ];
    })()""")
    assert r == ["Creature", "Instant", "Land", "Other"]


def test_getSectionKey_case_insensitive(js):
    r = js.run("__exposed.getSectionKey({ types: 'creature' })")
    assert r == "Creature"


def test_getManaValueGroup(js):
    r = js.run("""(function () {
        return [
            __exposed.getManaValueGroup({ manaValue: 4 }),
            __exposed.getManaValueGroup({ manaValue: 0 }),
            __exposed.getManaValueGroup({ manaValue: 7 }),
            __exposed.getManaValueGroup({})
        ];
    })()""")
    assert r == ["4", "0", "7+", "0"]


def test_compareManaValueGroups_orders_numeric_then_7plus(js):
    r = js.run("""(function () {
        return ['7+', '2', '0', '4'].sort(__exposed.compareManaValueGroups);
    })()""")
    assert r == ["0", "2", "4", "7+"]


def test_getColorGroup_printed_colors_and_identity_fallback(js):
    r = js.run("""(function () {
        return [
            __exposed.getColorGroup({ colors: 'W' }),
            __exposed.getColorGroup({ colors: 'W, U' }),
            __exposed.getColorGroup({ colors: '', colorIdentity: 'B, R' }),
            __exposed.getColorGroup({}),
            __exposed.getColorGroup({ colors: 'U', colorIdentity: 'U, G' })
        ];
    })()""")
    assert r == ["White", "Multicolor", "Multicolor", "Colorless", "Blue"]


def test_compareColorGroups_wubrg_then_multi_colorless(js):
    r = js.run("""(function () {
        return ['Colorless', 'Multicolor', 'Green', 'Blue', 'White']
            .sort(__exposed.compareColorGroups);
    })()""")
    assert r == ["White", "Blue", "Green", "Multicolor", "Colorless"]


def test_renderCardTagSummary_empty(js):
    r = js.run("__exposed.renderCardTagSummary({ uuid: 'u1' }, '')")
    assert "card-tag-summary empty-tags" in r
    assert "Add tags" in r
    assert "card-tag-summary-peek" not in r


def test_renderCardTagSummary_first_tag_plus_count_and_peek(js):
    r = js.run(
        "__exposed.renderCardTagSummary({ uuid: 'u1', tags: ['Ramp', 'Draw', 'Removal'] }, 'Sideboard')"
    )
    assert "card-tag-summary has-tags" in r
    assert "Ramp" in r
    assert "+2" in r
    assert "Draw" in r
    assert "Removal" in r
    assert "card-tag-summary-peek" in r
    assert 'data-section="Sideboard"' in r


def test_sortCardsForDisplay_by_name(js):
    r = js.run("""(function () {
        var cards = [{ name: 'Zebra', manaValue: 1 }, { name: 'Apple', manaValue: 5 }];
        __exposed.sortCardsForDisplay(cards);
        return cards.map(function (c) { return c.name; });
    })()""")
    assert r == ["Apple", "Zebra"]


def test_sortCardsForDisplay_by_mv(js):
    r = js.run("""(function () {
        __exposed.currentSort = 'mv';
        var cards = [{ name: 'B', manaValue: 5 }, { name: 'A', manaValue: 1 }];
        __exposed.sortCardsForDisplay(cards);
        return cards.map(function (c) { return c.name; });
    })()""")
    assert r == ["A", "B"]


def test_sortCardsForDisplay_mv_missing_treated_high(js):
    r = js.run("""(function () {
        __exposed.currentSort = 'mv';
        var cards = [{ name: 'NoMV' }, { name: 'HasMV', manaValue: 2 }];
        __exposed.sortCardsForDisplay(cards);
        return cards.map(function (c) { return c.name; });
    })()""")
    assert r == ["HasMV", "NoMV"]


def test_shouldShowQuantityWarning(js):
    c = card(supertypes="", text="", quantity=1)
    # quantity 1 -> no warning
    assert js.run("__exposed.shouldShowQuantityWarning(" + js_card(c) + ")") is False
    # quantity > 1 non-basic -> warning
    assert js.run("__exposed.shouldShowQuantityWarning(" + js_card(c, quantity=2) + ")") is True
    # basic land exempt
    assert js.run("__exposed.shouldShowQuantityWarning(" + js_card(
        c, quantity=10, supertypes="Basic") + ")") is False
    # "any number" oracle text exempt
    assert js.run("__exposed.shouldShowQuantityWarning(" + js_card(
        c, quantity=10, text="A deck can have any number of cards named Hare Apparent") + ")") is False


def test_isOffColorCard(js):
    r = js.run("""(function () {
        __exposed.deck.commander = { colorIdentity: 'W, U' };
        var onColor = __exposed.isOffColorCard({ colorIdentity: 'W' });
        var onColor2 = __exposed.isOffColorCard({ colorIdentity: 'U, W' });
        var offColor = __exposed.isOffColorCard({ colorIdentity: 'R' });
        var colorless = __exposed.isOffColorCard({ colorIdentity: '' });
        return { onColor: onColor, onColor2: onColor2, offColor: offColor, colorless: colorless };
    })()""")
    assert r["onColor"] is False
    assert r["onColor2"] is False
    assert r["offColor"] is True
    assert r["colorless"] is False


def test_isOffColorCard_colorless_commander(js):
    r = js.run("""(function () {
        __exposed.deck.commander = { colorIdentity: '' };
        return {
            colored: __exposed.isOffColorCard({ colorIdentity: 'W' }),
            colorless: __exposed.isOffColorCard({ colorIdentity: '' })
        };
    })()""")
    assert r["colored"] is True
    assert r["colorless"] is False


def test_isOffColorCard_no_commander_returns_false(js):
    assert js.run("__exposed.isOffColorCard({ colorIdentity: 'R' })") is False


# --------------------------------------------------------------------------- #
# Pricing
# --------------------------------------------------------------------------- #

def test_formatPrice(js):
    assert js.run("__exposed.formatPrice(null)") == "--"
    assert js.run("__exposed.formatPrice(undefined)") == "--"
    assert js.run("__exposed.formatPrice(1.5)") == "$1.50"
    assert js.run("__exposed.formatPrice(0)") == "$0.00"


def test_getDeckPricingStore_default_and_override(js):
    r = js.run("""(function () {
        var d = __exposed.deck;
        var a = __exposed.getDeckPricingStore();
        d.pricingStore = 'eur';
        var b = __exposed.getDeckPricingStore();
        d.pricingStore = null;
        __exposed._setGlobalStore('tix');
        var c = __exposed.getDeckPricingStore();
        return { a: a, b: b, c: c };
    })()""")
    assert r["a"] == "usd"
    assert r["b"] == "eur"
    assert r["c"] == "tix"


def test_getCardPrice(js):
    r = js.run("""(function () {
        __exposed.priceCache['abc-123'] = { usd: '2.50', eur: '1.80' };
        var has = __exposed.getCardPrice({ scryfallId: 'abc-123' });
        var missingCache = __exposed.getCardPrice({ scryfallId: 'nope' });
        var missingId = __exposed.getCardPrice({});
        return { has: has, missingCache: missingCache, missingId: missingId };
    })()""")
    assert r["has"] == 2.5
    assert r["missingCache"] is None
    assert r["missingId"] is None


def test_computeDeckCost_sums_and_flags_missing(js):
    r = js.run("""(function () {
        __exposed.priceCache['id1'] = { usd: '2.00' };
        __exposed.priceCache['id2'] = { usd: '0.50' };
        __exposed.deck.commander = { scryfallId: 'id1' };
        __exposed.deck.cards = [
            { scryfallId: 'id2', quantity: 2 },
            { scryfallId: 'missing', quantity: 1 }
        ];
        return __exposed.computeDeckCost();
    })()""")
    assert r["total"] == 3.0          # 2.00 + (0.50 * 2)
    assert r["hasAnyPrice"] is True
    assert r["hasMissingPrice"] is True
    assert r["prefix"] == "≥ "


def test_computeDeckCost_no_missing_no_prefix(js):
    r = js.run("""(function () {
        __exposed.priceCache['id1'] = { usd: '1.25' };
        __exposed.deck.cards = [{ scryfallId: 'id1', quantity: 4 }];
        return __exposed.computeDeckCost();
    })()""")
    assert r["total"] == 5.0
    assert r["hasMissingPrice"] is False
    assert r["prefix"] == ""


def test_computeDeckCost_respects_section_toggles(js):
    r = js.run("""(function () {
        __exposed.priceCache['main'] = { usd: '1.00' };
        __exposed.priceCache['side'] = { usd: '10.00' };
        __exposed.deck.cards = [{ scryfallId: 'main', quantity: 1 }];
        __exposed.deck.sections = { Sideboard: [{ scryfallId: 'side', quantity: 1 }] };
        __exposed.deck.pricingSections = { main: true, Sideboard: false };
        return __exposed.computeDeckCost();
    })()""")
    assert r["total"] == 1.0  # sideboard excluded


def test_computeDeckCost_empty_deck(js):
    r = js.run("__exposed.computeDeckCost()")
    assert r == {"total": 0, "hasAnyPrice": False, "hasMissingPrice": False, "prefix": ""}


# --------------------------------------------------------------------------- #
# renderManaSymbols / escapeAttr / scryfallId extraction
# --------------------------------------------------------------------------- #

def test_renderManaSymbols_generic_and_colored(js):
    r = js.run("__exposed.renderManaSymbols('{2}{W}')")
    assert r == ('<span class="ms ms-cost ms-2"></span>'
                 '<span class="ms ms-cost ms-w"></span>')


def test_renderManaSymbols_hybrid_and_phyrexian(js):
    # mana-font defines compact classes: ms-wu, ms-wp, ms-2w. Mana symbols
    # also need ms-cost so they are colored and hybrids render as one symbol.
    r = js.run("__exposed.renderManaSymbols('{W/U}{W/P}{2/W}{T}')")
    assert r == ('<span class="ms ms-cost ms-wu"></span>'
                 '<span class="ms ms-cost ms-wp"></span>'
                 '<span class="ms ms-cost ms-2w"></span>'
                 '<span class="ms ms-tap"></span>')


def test_renderManaSymbols_all_mana_symbols_are_colored(js):
    r = js.run(
        "__exposed.renderManaSymbols('{W}{U}{B}{R}{G}{C}{S}{1}{10}{X}{W/U}{2/W}{W/P}')"
    )
    assert r.count('ms-cost') == 13


def test_renderManaSymbols_hybrid_cost_has_one_symbol_per_pip(js):
    r = js.run("__exposed.renderManaSymbols('{1}{W/B}{W/B}')")
    assert r.count('<span class="ms ') == 3
    assert r.count('ms-cost') == 3


def test_renderManaSymbols_empty(js):
    assert js.run("__exposed.renderManaSymbols('')") == ""
    assert js.run("__exposed.renderManaSymbols(null)") == ""


def test_escapeAttr(js):
    r = js.run("__exposed.escapeAttr('a\"b<c>d\\'e')")
    assert r == "a&quot;b&lt;c&gt;d&#39;e"


def test_extractScryfallId(js):
    assert js.run("__exposed._extractScryfallId('https://example.com/card/12345678-1234-1234-1234-123456789012')") == \
        "12345678-1234-1234-1234-123456789012"
    assert js.run("__exposed._extractScryfallId('no id here')") is None


def test_extractScryfallIdFromTransfer_uri_list(js):
    r = js.run("""(function () {
        var dt = {
            getData: function (t) {
                return t === 'text/uri-list'
                    ? 'https://example.com/card/abcdefab-cdef-abcd-efab-abcdefabcdef'
                    : '';
            },
            files: []
        };
        return __exposed._extractScryfallIdFromTransfer(dt);
    })()""")
    assert r == "abcdefab-cdef-abcd-efab-abcdefabcdef"


def test_extractScryfallIdFromTransfer_html_fallback(js):
    r = js.run("""(function () {
        var dt = {
            getData: function (t) {
                return t === 'text/html'
                    ? '<img src="https://example.com/11111111-2222-3333-4444-555555555555">'
                    : '';
            },
            files: []
        };
        return __exposed._extractScryfallIdFromTransfer(dt);
    })()""")
    assert r == "11111111-2222-3333-4444-555555555555"


def test_extractScryfallIdFromTransfer_file_fallback(js):
    r = js.run("""(function () {
        var dt = {
            getData: function () { return ''; },
            files: [{ name: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.jpg' }]
        };
        return __exposed._extractScryfallIdFromTransfer(dt);
    })()""")
    assert r == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def test_extractScryfallIdFromTransfer_prefers_image_url(js):
    r = js.run("""(function () {
        var dt = {
            getData: function (t) {
                if (t === 'text/uri-list') {
                    return 'https://example.com/card/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';
                }
                if (t === 'text/html') {
                    return '<img src="https://cards.scryfall.io/normal/front/d/1/' +
                        'd1f67dc6-473c-4c98-bd03-cd1e53acb7e1.jpg?1787745713">';
                }
                return '';
            },
            files: []
        };
        return __exposed._extractScryfallIdFromTransfer(dt);
    })()""")
    assert r == "d1f67dc6-473c-4c98-bd03-cd1e53acb7e1"


def test_extractCardNameFromTransfer_strips_scryfall_set_suffix(js):
    r = js.run("""(function () {
        var dt = {
            getData: function (t) {
                if (t === 'text/html') {
                    return '<img src="https://cards.scryfall.io/normal/front/d/1/' +
                        'd1f67dc6-473c-4c98-bd03-cd1e53acb7e1.jpg" ' +
                        'alt="Lightning Bolt (The Zeta Set #184)">';
                }
                return '';
            },
            files: []
        };
        return __exposed._extractCardNameFromTransfer(dt);
    })()""")
    assert r == "Lightning Bolt"


def test_extractCardNameFromTransfer_keeps_dfc_name(js):
    r = js.run("""(function () {
        var dt = {
            getData: function (t) {
                if (t === 'text/html') {
                    return '<img alt="Delver of Secrets // Insectile Aberration ' +
                        '(Innistrad Remastered #457)">';
                }
                return '';
            },
            files: []
        };
        return __exposed._extractCardNameFromTransfer(dt);
    })()""")
    assert r == "Delver of Secrets // Insectile Aberration"


# --------------------------------------------------------------------------- #
# Search 2.0 JSON result rendering
# --------------------------------------------------------------------------- #

def test_search_result_card_html_has_deck_drag_attributes(js):
    source = (
        "__exposed.searchResultCardHtml("
        + js_card(card(name="Sol Ring", setCode="LTC", number="1",
                       manaCost="{1}", type="Artifact",
                       imageUrl="/img/normal/front/0/0/x.jpg"))
        + ")"
    )
    rendered = js.run(source)
    assert 'class="card-cell"' in rendered
    assert 'data-set-code="LTC"' in rendered
    assert 'data-number="1"' in rendered
    assert "Sol Ring" in rendered
    assert "Artifact" in rendered
    assert "ms-cost ms-1" in rendered


def test_search_result_card_html_escapes_text(js):
    source = (
        "__exposed.searchResultCardHtml("
        + js_card(card(name="<script>alert(1)</script>", setCode="SET", number="1"))
        + ")"
    )
    rendered = js.run(source)
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


# --------------------------------------------------------------------------- #
# Role panel compatibility
# --------------------------------------------------------------------------- #

def test_getCardRoles_uses_server_roles(js):
    source = (
        "__exposed.getCardRoles("
        + js_card(card(roles=["Ramp", "Fast Mana"], rolePrimary="Ramp"))
        + ")"
    )
    assert js.run(source) == ["Ramp", "Fast Mana"]


def test_getCardRoles_falls_back_to_legacy_classifier(js):
    rendered = js.run(
        "__exposed.getCardRoles("
        + js_card(card(text="{T}: Add {G}.", types="Creature"))
        + ")"
    )
    assert rendered == ["Ramp"]


def test_getPrimaryCategory_prefers_server_primary(js):
    source = (
        "__exposed.getPrimaryCategory("
        + js_card(card(roles=["Tutor"], rolePrimary="Core"))
        + ")"
    )
    assert js.run(source) == "Core"


def test_getPrimaryCategory_maps_legacy_ramp(js):
    source = (
        "__exposed.getPrimaryCategory("
        + js_card(card(text="{T}: Add {G}.", types="Creature"))
        + ")"
    )
    assert js.run(source) == "Ramp"


def test_getPrimaryCategory_maps_legacy_draw_and_removal(js):
    assert js.run(
        "__exposed.getPrimaryCategory("
        + js_card(card(types="Sorcery", type="Sorcery", text="Draw three cards."))
        + ")"
    ) == "Draw"
    assert js.run(
        "__exposed.getPrimaryCategory("
        + js_card(card(types="Instant", type="Instant", text="Destroy target permanent."))
        + ")"
    ) == "Removal"


def test_review_notes_round_trip(js):
    assert js.run(
        "(function(){var d = new __exposed.Deck(); d.reviewNotes = 'Squirrel tribal';"
        "return d.toExport().reviewNotes;})()"
    ) == "Squirrel tribal"
    assert js.run(
        "(function(){var d = new __exposed.Deck();"
        "d.fromImport({reviewNotes: 'Rule 0 notes'}); return d.reviewNotes;})()"
    ) == "Rule 0 notes"


# --------------------------------------------------------------------------- #
# QA deep-dive regressions (D-1, D-4, D-5, D-7, D-8, D-11, D-12, D-13)
# --------------------------------------------------------------------------- #

def test_analysis_payload_includes_doctor_owned_brief_fields(js):
    payload = js.run(
        "(function(){"
        "__exposed._reset();"
        "__exposed.deck.deckBrief = {version: 1, win_plans: ['combat']};"
        "__exposed.deck.reviewNotes = 'Rule 0: no extra turns';"
        "return __exposed.analysisPayload();"
        "})()"
    )
    assert payload["deckBrief"] == {"version": 1, "win_plans": ["combat"]}
    assert payload["reviewNotes"] == "Rule 0: no extra turns"


def test_move_from_section_to_full_main_is_rejected(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.addWithQuantity(%s, 100);
        d.createSection('Maybeboard');
        d.addToSection('Maybeboard', %s);
        var result = d.moveCardBetweenSections(d.sections['Maybeboard'][0], 'Maybeboard', '');
        return {
            error: result.error || '',
            total: d.getTotalCount(),
            stillInSection: d.getSectionCount('Maybeboard')
        };
    })()""" % (
        js_card(card(uuid="land", name="Forest", supertypes="Basic", types="Land")),
        js_card(card(uuid="extra", name="Extra Creature", types="Creature")),
    ))
    assert "exceed" in r["error"]
    assert r["total"] == 100
    assert r["stillInSection"] == 1


def test_create_section_rejects_prototype_pollution_names(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        var proto = d.createSection('__proto__');
        var ctor = d.createSection('constructor');
        var ok = d.createSection('Safe');
        return {
            proto: proto,
            ctor: ctor,
            ok: ok,
            keys: Object.keys(d.sections),
            unsafe: __exposed.isUnsafeSectionName('__proto__')
        };
    })()""")
    assert r["proto"]["error"] == "Reserved name."
    assert r["ctor"]["error"] == "Reserved name."
    assert r["ok"]["ok"] is True
    assert r["keys"] == ["Safe"]
    assert r["unsafe"] is True


def test_from_import_skips_prototype_pollution_sections(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.fromImport(JSON.parse('{"sections": {"__proto__": [{"uuid":"a"}], "constructor": [{"uuid":"b"}], "Safe": [{"uuid":"c"}]}}'));
        return { keys: Object.keys(d.sections), safeCount: d.getSectionCount('Safe') };
    })()""")
    assert r["keys"] == ["Safe"]
    assert r["safeCount"] == 1


def test_removal_report_uses_replace_badge_class(js):
    r = js.run("""(function () {
        var d = new __exposed.Deck();
        d.name = 'Report Deck';
        d.addWithQuantity(%s, 1);
        d.setRemovalMark('cut1', '', true);
        d.createSection('Maybeboard');
        d.addToSection('Maybeboard', %s);
        return d.toRemovalReportHTML(function () { return ''; });
    })()""" % (
        js_card(card(uuid="cut1", name="Cut Creature", types="Creature")),
        js_card(card(uuid="rep1", name="Replacement Creature", types="Creature")),
    ))
    assert 'class="badge replace"' in r
    assert 'class="badge replacement"' not in r


def test_history_section_is_escaped_and_closing_flush_is_keepalive():
    source = open(SRC_PATH).read()
    # D-1: section names are arbitrary user strings and must be escaped.
    assert "escapeHtml(historyDate(event.timestamp)) + escapeHtml(section)" in source
    # D-12: closing the tab must use a keepalive/beacon history flush.
    assert "navigator.sendBeacon(" in source
    assert "'/api/deck/history/save'" in source
    assert "keepalive: true" in source
    assert "flushHistory(true)" in source


def test_snapshot_uses_live_deck_and_restore_cancels_pending_save():
    source = open(SRC_PATH).read()
    # D-4: snapshot the editor state and cancel autosave before restoring.
    assert "deck: deck.toExport()" in source
    assert "if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }" in source
    assert "needsSave = false;" in source


def test_section_renders_hide_the_tag_hover_preview():
    source = open(SRC_PATH).read()
    # D-13: a detached tag button never fires pointerout after innerHTML swap.
    assert "function renderSections() {\n        hideTagHoverPreview();" in source
    assert "function renderCustomSections() {\n        hideTagHoverPreview();" in source


def test_live_deck_carries_the_optimistic_concurrency_token():
    source = open(SRC_PATH).read()
    # D-6: the builder echoes the loaded hash and handles a 409 conflict.
    assert "exportData.baseHash = deck._serverHash" in source
    assert "data.code === 'conflict'" in source
    assert "handleSaveConflict(data)" in source


def test_from_import_captures_server_content_hash(js):
    r = js.run(
        "(function(){var d = new __exposed.Deck();"
        "d.fromImport({name: 'Deck', _contentHash: 'abc123'});"
        "return {hash: d._serverHash, exported: d.toExport()._contentHash};})()"
    )
    assert r["hash"] == "abc123"
    assert r.get("exported") is None


# --------------------------------------------------------------------------- #
# Hand simulator
# --------------------------------------------------------------------------- #

def _hand_sim_deck(lands=24, spells=36):
    return {
        "name": "Sim Deck",
        "cards": [
            card(uuid="land-1", name="Forest", types="Land",
                 type="Basic Land — Forest", quantity=lands),
            card(uuid="spell-1", name="Test Spell", types="Creature",
                 type="Creature", text="", quantity=spells),
        ],
    }


def _sim(js, deck, **options):
    return js.run(
        "__exposed.simulateHands(" + json.dumps(deck) + ", " +
        json.dumps(options) + ")"
    )


def test_hand_sim_is_deterministic_for_a_seed(js):
    deck = _hand_sim_deck()
    options = dict(
        simulations=500, seed=12345, minLands=2, maxMulligans=1,
        freeMulligan=True, drawFirstTurn=True,
    )
    first = _sim(js, deck, **options)
    second = _sim(js, deck, **options)

    assert first == second
    assert first["seed"] == 12345
    assert first["simulations"] == 500
    assert first["poolSize"] == 60
    assert first["opening"]["averageHandSize"] > 5


def test_hand_sim_aggregates_are_internally_consistent(js):
    result = _sim(
        js, _hand_sim_deck(), simulations=1000, seed=7,
        minLands=0, maxMulligans=0, freeMulligan=False,
        drawFirstTurn=False,
    )

    assert "error" not in result
    assert result["turn"] is None
    assert result["mulligan"]["rate"] == 0
    assert result["mulligan"]["average"] == 0

    roles = js.run("__exposed.handSimDefaultRoles()")
    category_names = [cat["name"] for cat in result["opening"]["categories"]]
    assert category_names[:len(roles)] == roles
    assert category_names[0] == "Lands"

    land_cat = next(cat for cat in result["opening"]["categories"] if cat["name"] == "Lands")
    assert land_cat["deckCount"] == 24
    assert land_cat["opening"]["average"] == pytest.approx(result["opening"]["averageLands"])

    # Roles can overlap, so the average number of role hits is not the hand size.
    for cat in result["opening"]["categories"]:
        assert 0 <= cat["opening"]["atLeastOneRate"] <= 1
        assert 0 <= cat["opening"]["average"] <= result["opening"]["averageHandSize"]
        assert cat["deckCount"] <= 60

    # The land histogram is a probability distribution.
    assert sum(row["rate"] for row in result["opening"]["lands"]) == pytest.approx(1.0)

    # Card frequencies are land-only: singleton non-land cards all share the
    # same opening odds, so they are not part of the dataset.
    assert [card_row["name"] for card_row in result["cards"]] == ["Forest"]
    assert sum(card_row["quantity"] for card_row in result["cards"]) == 24
    assert all(card_row["isLand"] for card_row in result["cards"])

    for card_row in result["cards"]:
        assert 0 <= card_row["opening"]["inclusionRate"] <= 1


def test_hand_sim_mulligans_and_bottoms_under_london_rules(js):
    # No lands at all: the rule always triggers, and two mulligans bottom two.
    deck = {"cards": [card(uuid="spell", name="Bear", types="Creature", quantity=40)]}
    result = _sim(
        js, deck, simulations=100, seed=1, minLands=2, maxMulligans=2,
        freeMulligan=False, drawFirstTurn=False,
    )

    assert result["mulligan"]["rate"] == 1
    assert result["mulligan"]["distribution"][2]["rate"] == 1
    assert result["opening"]["averageHandSize"] == 5
    assert result["opening"]["lands"][0]["rate"] == 1


def test_hand_sim_free_first_mulligan_keeps_seven(js):
    deck = {"cards": [card(uuid="spell", name="Bear", types="Creature", quantity=40)]}
    result = _sim(
        js, deck, simulations=100, seed=1, minLands=2, maxMulligans=1,
        freeMulligan=True, drawFirstTurn=False,
    )

    assert result["mulligan"]["rate"] == 1
    assert result["mulligan"]["distribution"][1]["rate"] == 1
    assert result["opening"]["averageHandSize"] == 7


def test_hand_sim_first_turn_draw_adds_one_card(js):
    deck = {"cards": [card(uuid="land", name="Forest", types="Land", quantity=30)]}
    result = _sim(
        js, deck, simulations=100, seed=3, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=True,
    )

    assert result["opening"]["lands"][7]["rate"] == 1
    assert result["turn"]["lands"][8]["rate"] == 1
    assert result["turn"]["averageLands"] == 8


def test_hand_sim_reports_land_inclusion_rates(js):
    deck = {
        "cards": [
            card(uuid="target", name="Rare Land", types="Land"),
            card(uuid="filler", name="Filler", types="Creature", quantity=98),
        ],
    }
    result = _sim(
        js, deck, simulations=20000, seed=99, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=True,
    )

    assert [c["name"] for c in result["cards"]] == ["Rare Land"]
    target = result["cards"][0]
    # Hypergeometric expectation: 7/99 opening, 8/99 after the turn draw.
    assert 0.06 <= target["opening"]["inclusionRate"] <= 0.09
    assert target["opening"]["inclusionRate"] <= target["turn"]["inclusionRate"]


def test_hand_sim_pool_ignores_commander_and_sections(js):
    deck = {
        "commander": {
            "uuid": "cmd", "name": "Commander", "types": "Creature",
        },
        "cards": [
            {"uuid": "a", "name": "A", "types": "Land", "quantity": 3},
        ],
        "sections": {
            "Maybeboard": [
                {"uuid": "b", "name": "B", "types": "Creature", "quantity": 1},
            ],
        },
    }
    pool = js.run("__exposed.buildHandSimPool(" + json.dumps(deck) + ")")

    assert len(pool) == 3
    assert all(entry["key"] == "a" and entry["isLand"] and "Lands" in entry["roles"]
               for entry in pool)


def test_hand_sim_rejects_an_empty_main_deck(js):
    result = _sim(js, {"cards": []}, simulations=10, seed=1)
    assert result["error"] == "Add cards to the main deck first."


def test_hand_sim_signature_tracks_quantity_changes(js):
    deck = _hand_sim_deck()
    first = js.run("__exposed.handSimSignature(" + json.dumps(deck) + ")")
    deck["cards"][0]["quantity"] = 25
    second = js.run("__exposed.handSimSignature(" + json.dumps(deck) + ")")
    assert first != second


def test_hand_sim_counts_a_card_in_multiple_roles(js):
    deck = {
        "cards": [
            card(uuid="multi", name="Multi Role", types="Creature",
                 roles=["Ramp", "Card Draw"], rolesVersion=1, quantity=6),
            card(uuid="filler", name="Filler", types="Creature",
                 roles=[], rolesVersion=1, quantity=44),
        ],
    }
    result = _sim(
        js, deck, simulations=2000, seed=11, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=False,
    )

    by_name = {cat["name"]: cat for cat in result["opening"]["categories"]}
    assert by_name["Ramp"]["deckCount"] == 6
    assert by_name["Card Draw"]["deckCount"] == 6
    assert by_name["Ramp"]["opening"]["average"] > 0
    assert by_name["Card Draw"]["opening"]["average"] == pytest.approx(
        by_name["Ramp"]["opening"]["average"]
    )


def test_hand_sim_tag_roles_are_optional(js):
    deck = {
        "cards": [
            card(uuid="tagged", name="Token Maker", types="Creature",
                 roles=[], rolesVersion=1, tags=["Tokens"], quantity=10),
            card(uuid="filler", name="Filler", types="Creature",
                 roles=[], rolesVersion=1, quantity=20),
        ],
    }
    with_tags = _sim(
        js, deck, simulations=1000, seed=13, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=False, tagRoles=["Tokens"],
    )
    by_name = {cat["name"]: cat for cat in with_tags["opening"]["categories"]}
    assert by_name["Tokens"]["deckCount"] == 10
    assert by_name["Tokens"]["opening"]["average"] > 0

    without_tags = _sim(
        js, deck, simulations=100, seed=13, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=False, tagRoles=[],
    )
    assert "Tokens" not in [
        cat["name"] for cat in without_tags["opening"]["categories"]
    ]


def test_hand_sim_accepts_a_configured_default_role_list(js):
    result = _sim(
        js, _hand_sim_deck(), simulations=100, seed=17, minLands=0,
        maxMulligans=0, freeMulligan=False, drawFirstTurn=False,
        defaultRoles=["Lands", "Tutor"],
    )
    names = [cat["name"] for cat in result["opening"]["categories"]]
    assert names[:2] == ["Lands", "Tutor"]


def test_hand_sim_html_export_has_timestamps_and_escapes_names(js):
    result = _sim(
        js, _hand_sim_deck(), simulations=100, seed=19, minLands=0,
        maxMulligans=0, freeMulligan=False, drawFirstTurn=True,
    )
    result["timestamp"] = "2026-12-06T15:04:05"
    result["adjustments"] = [{"name": "Forest", "delta": 2}]
    html = js.run(
        "__exposed.handSimBuildHtml(" + json.dumps(result) + ", " + json.dumps({
            "deckName": "<Deck>",
            "commander": {"name": "Commander <One>"},
            "history": [],
            "generatedAt": "2026-12-06T16:00:00",
        }) + ")"
    )

    assert "Opening Hand Simulation" in html
    assert "2026-12-06 15:04:05" in html
    assert "2026-12-06 16:00:00" in html
    assert "&lt;Deck&gt;" in html
    assert "Commander &lt;One&gt;" in html
    assert "Role categories" in html
    assert "Land distribution" in html
    assert "Land colors" in html
    assert "Land frequencies" in html
    assert "Color minimums" in html
    assert "+2 Forest" in html


def test_hand_sim_history_is_per_deck_and_trims_to_five(js):
    js.eval(
        "__exposed.deck.name = 'Test Deck';"
        "__exposed.deck.cards = [{uuid:'a', name:'A', types:'Land', tags:[], quantity:10}];"
        "__exposed.handSimSyncHistoryForDeck();"
        "function __mkRun(i) { return {"
        "simulations: 100 + i, seed: i, drawFirstTurn: true, poolSize: 10,"
        "opening: {averageLands: 2.5, averageHandSize: 7},"
        "mulligan: {minLands: 2, maxMulligans: 1, freeMulligan: true, rate: 0.2},"
        "cards: [{name:'A', roles:['Lands'], quantity:10}]"
        "}; }"
        "for (var i = 0; i < 7; i++) { __exposed.handSimAddRun(__mkRun(i), {tagRoles:[]}); }"
    )

    state = js.run("__exposed._getHandSimState()")
    assert state["keep"] == 5
    assert state["length"] == 5
    assert state["key"] == "mtg-search-hand-sim:Test Deck"
    assert [run["result"]["simulations"] for run in state["history"]] == [
        106, 105, 104, 103, 102,
    ]

    raw = js.ctx.eval("localStorage.getItem('mtg-search-hand-sim:Test Deck')")
    stored = json.loads(raw)
    assert stored["keep"] == 5
    assert len(stored["runs"]) == 5

    # Another deck starts with its own empty history.
    js.eval(
        "__exposed.deck.name = 'Other Deck';"
        "__exposed.handSimSyncHistoryForDeck();"
        "__exposed.handSimAddRun(__mkRun(200), {tagRoles:[]});"
    )
    other = js.run("__exposed._getHandSimState()")
    assert other["key"] == "mtg-search-hand-sim:Other Deck"
    assert other["length"] == 1

    # Switching back restores the original deck's retained runs.
    js.eval(
        "__exposed.deck.name = 'Test Deck';"
        "__exposed.handSimSyncHistoryForDeck();"
    )
    back = js.run("__exposed._getHandSimState()")
    assert back["length"] == 5


def test_hand_sim_land_color_inference(js):
    plains = card(name="Plains", types="Land", colorIdentity="W",
                  text="({T}: Add {W}.)")
    assert js.run("__exposed.handSimLandColors(" + json.dumps(plains) + ", [])") == ["W"]

    dual = card(name="Battlefield Forge", types="Land", colorIdentity="R, W",
                text="{T}: Add {C}.\n{T}: Add {R} or {W}.")
    assert set(js.run("__exposed.handSimLandColors(" + json.dumps(dual) + ", [])")) == {"R", "W", "C"}

    any_color = card(name="Command Tower", types="Land", colorIdentity="",
                     text="{T}: Add one mana of any color in your commander's color identity.")
    assert js.run(
        "__exposed.handSimLandColors(" + json.dumps(any_color) + ", ['W','U'])"
    ) == ["W", "U"]

    colorless = card(name="Ash Barrens", types="Land", colorIdentity="",
                     text="{T}: Add {C}.")
    assert js.run("__exposed.handSimLandColors(" + json.dumps(colorless) + ", [])") == ["C"]


def test_hand_sim_reports_land_color_breakdown(js):
    deck = {
        "commander": {"name": "Cmd", "colorIdentity": "W, U"},
        "cards": [
            card(uuid="plains", name="Plains", types="Land", colorIdentity="W",
                 text="({T}: Add {W}.)", quantity=10),
            card(uuid="island", name="Island", types="Land", colorIdentity="U",
                 text="({T}: Add {U}.)", quantity=10),
            card(uuid="dual", name="Dual", types="Land", colorIdentity="W, U",
                 text="{T}: Add {W} or {U}.", quantity=5),
            card(uuid="waste", name="Waste", types="Land", colorIdentity="",
                 text="{T}: Add {C}.", quantity=74),
        ],
    }
    result = _sim(
        js, deck, simulations=1000, seed=23, minLands=0, maxMulligans=0,
        freeMulligan=False, drawFirstTurn=False,
    )

    colors = {color["key"]: color for color in result["landColors"]["colors"]}
    assert set(colors) == {"W", "U", "B", "R", "G", "C"}
    assert colors["W"]["deckCount"] == 15
    assert colors["U"]["deckCount"] == 15
    assert colors["C"]["deckCount"] == 74
    assert colors["W"]["opening"]["atLeastOneRate"] > 0
    assert result["landColors"]["minimums"] == {
        "W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0,
    }


def test_hand_sim_color_minimums_trigger_and_satisfy_mulligans(js):
    impossible = {
        "cards": [
            card(uuid="plains", name="Plains", types="Land", colorIdentity="W", quantity=1),
            card(uuid="island", name="Island", types="Land", colorIdentity="U", quantity=99),
        ],
    }
    missed = _sim(
        js, impossible, simulations=100, seed=29, minLands=0, maxMulligans=1,
        freeMulligan=False, drawFirstTurn=False,
        colorMinimums={"W": 2},
    )
    assert missed["mulligan"]["rate"] == 1
    assert missed["mulligan"]["distribution"][1]["rate"] == 1
    assert missed["opening"]["averageHandSize"] == 6

    satisfiable = {
        "cards": [card(uuid="plains", name="Plains", types="Land",
                       colorIdentity="W", quantity=40)],
    }
    kept = _sim(
        js, satisfiable, simulations=100, seed=29, minLands=0, maxMulligans=1,
        freeMulligan=False, drawFirstTurn=False,
        colorMinimums={"W": 2},
    )
    assert kept["mulligan"]["rate"] == 0
    assert kept["opening"]["averageHandSize"] == 7


def test_hand_sim_adjustments_use_a_copy(js):
    deck = {
        "name": "Sandbox Deck",
        "cards": [
            card(uuid="forest", name="Forest", types="Land", quantity=10),
            card(uuid="ring", name="Sol Ring", types="Artifact", quantity=1),
        ],
    }
    adjustments = {
        "added": [
            {"name": "Forest", "quantity": 5, "card": card(uuid="forest", name="Forest", types="Land")},
            {"name": "Island", "quantity": 2, "card": card(uuid="island", name="Island", types="Land")},
        ],
        "removed": [
            {"name": "Sol Ring", "quantity": 1, "card": card(uuid="ring", name="Sol Ring", types="Artifact")},
        ],
    }
    result = js.run(
        "(function(){var d=" + json.dumps(deck) + ";var a=" + json.dumps(adjustments) + ";"
        "var out=__exposed.applyHandSimAdjustments(d,a);"
        "return {cards: out.cards, original: d.cards};})()"
    )

    adjusted = {c["name"]: c["quantity"] for c in result["cards"]}
    original = {c["name"]: c["quantity"] for c in result["original"]}
    assert adjusted == {"Forest": 15, "Island": 2}
    assert original == {"Forest": 10, "Sol Ring": 1}


def test_init_tool_autocomplete_guards_a_missing_input():
    source = open(SRC_PATH).read()
    fn = source[source.index("function initToolAutocomplete"):]
    # A missing input must return before trying to append a newly created list
    # to input.parentNode. A cached older template without a new tool input
    # otherwise aborts init() and prevents the saved deck from loading.
    assert fn.index("if (!input) return;") < fn.index("list.id = listId")


def test_hand_sim_sandbox_enforces_the_100_card_rule(js):
    js.eval(
        "__exposed.deck.name = 'Sandbox';"
        "__exposed.deck.commander = {uuid:'cmd', name:'Commander'};"
        "__exposed.deck.cards = [{name:'Forest', types:'Land', quantity:99}];"
        "__exposed._setHandSimAdjustmentLists(["
        "{name:'Plains', quantity:1, card:{name:'Plains', types:'Land'}}"
        "], []);"
    )
    over = js.run("__exposed.handSimValidateAdjustments()")
    assert over["mainCount"] == 100
    assert over["total"] == 101
    assert any("limit is 100" in error for error in over["errors"])

    js.eval(
        "__exposed._setHandSimAdjustmentLists(["
        "{name:'Plains', quantity:1, card:{name:'Plains', types:'Land'}}"
        "], [{name:'Forest', quantity:1}]);"
    )
    valid = js.run("__exposed.handSimValidateAdjustments()")
    assert valid["mainCount"] == 99
    assert valid["total"] == 100
    assert valid["errors"] == []


def test_hand_sim_sandbox_allows_basic_land_quantities_but_not_singletons(js):
    js.eval(
        "__exposed.deck.commander = null;"
        "__exposed.deck.cards = ["
        "{name:'Forest', types:'Land', quantity:10},"
        "{name:'Sol Ring', types:'Artifact', quantity:1}"
        "];"
        "__exposed._setHandSimAdjustmentLists(["
        "{name:'Forest', quantity:3, card:{name:'Forest', types:'Land'}}"
        "], []);"
    )
    lands = js.run("__exposed.handSimValidateAdjustments()")
    assert lands["errors"] == []

    js.eval(
        "__exposed._setHandSimAdjustmentLists(["
        "{name:'Sol Ring', quantity:2, card:{name:'Sol Ring', types:'Artifact'}}"
        "], []);"
    )
    singleton = js.run("__exposed.handSimValidateAdjustments()")
    assert any("Only one copy of Sol Ring" in error for error in singleton["errors"])


def test_hand_sim_drop_resolver_reads_a_deck_row(js):
    js.eval(
        "__exposed.deck.cards = [{uuid:'u1', name:'Forest', types:'Land', quantity:10}];"
    )
    result = js.run(
        "(function(){var out={};"
        "var dt={getData:function(k){"
        "if(k==='application/mtg-card-move') return JSON.stringify({"
        "uuid:'u1', cardName:'Forest', sourceSection:'', setCode:'TST', number:'1'"
        "}); return '';}};"
        "__exposed.resolveHandSimDropCard(dt,function(card,err){"
        "out={name:card&&card.name,err:err};});"
        "return out;})()"
    )
    assert result["name"] == "Forest"
    assert result["err"] is None


def test_hand_sim_drop_resolver_rejects_unknown_payloads(js):
    result = js.run(
        "(function(){var out={};"
        "var dt={getData:function(){return '';}};"
        "__exposed.resolveHandSimDropCard(dt,function(card,err){"
        "out={name:card&&card.name,err:err};});"
        "return out;})()"
    )
    assert result["name"] is None
    assert "Could not identify" in result["err"]


# --------------------------------------------------------------------------- #
# Turn goldfish (simulateTurns)
# --------------------------------------------------------------------------- #

def _turn_deck(lands=40):
    """A minimal mono-blue deck: islands plus vanilla spells, 99 cards total."""
    cards = [card(uuid="island", name="Island", types="Land", type="Land",
                  colorIdentity="U", manaCost="", manaValue=0)]
    cards[0]["quantity"] = lands
    filler = card(uuid="spell", name="Spell", types="Sorcery",
                  type="Sorcery", colorIdentity="U", manaCost="{1}{U}",
                  manaValue=2)
    filler["quantity"] = max(1, 99 - lands)
    cards.append(filler)
    return {
        "commander": card(uuid="cmdr", name="Cmdr", types="Creature",
                          type="Creature", colorIdentity="U",
                          manaCost="{2}{U}{U}", manaValue=4),
        "cards": cards,
    }


def test_turn_sim_parse_cost_handles_colors_hybrid_and_generic(js):
    result = js.run("__exposed.turnSimParseCost('{2}{U}{U}')")
    assert result["generic"] == 2
    assert result["pips"]["U"] == 2
    hybrid = js.run("__exposed.turnSimParseCost('{W/U}{R}')")
    assert hybrid["hybrid"] == [["W", "U"]]
    assert hybrid["pips"]["R"] == 1
    phyrexian = js.run("__exposed.turnSimParseCost('{W/P}')")
    assert phyrexian["pips"]["W"] == 1


def test_turn_sim_commander_castability_improves_with_more_lands(js):
    rich = _turn_deck(lands=40)
    poor = _turn_deck(lands=14)
    args = dict(simulations=300, seed=7, turns=6, minLands=1, maxMulligans=1)
    rich_result = js.run(
        "__exposed.simulateTurns(" + json.dumps(rich) + ", " + json.dumps(args) + ")"
    )
    poor_result = js.run(
        "__exposed.simulateTurns(" + json.dumps(poor) + ", " + json.dumps(args) + ")"
    )
    assert rich_result["commander"]["pCastableBy4"] > poor_result["commander"]["pCastableBy4"]


def test_turn_sim_taplands_delay_the_commander(js):
    untapped = _turn_deck()
    tapped = _turn_deck()
    tapped["cards"][0]["text"] = "Island enters the battlefield tapped."
    args = dict(simulations=300, seed=11, turns=6, minLands=1, maxMulligans=1)
    fast = js.run(
        "__exposed.simulateTurns(" + json.dumps(untapped) + ", " + json.dumps(args) + ")"
    )
    slow = js.run(
        "__exposed.simulateTurns(" + json.dumps(tapped) + ", " + json.dumps(args) + ")"
    )
    assert fast["commander"]["pCastableBy4"] > slow["commander"]["pCastableBy4"]
    assert fast["mana"][0]["avgMana"] >= slow["mana"][0]["avgMana"]


def test_turn_sim_detects_commander_color_screw(js):
    deck = _turn_deck()
    # Islands cannot pay {B}{B}{B}{B}.
    deck["commander"] = card(uuid="cmdr", name="Cmdr", types="Creature",
                             type="Creature", colorIdentity="B",
                             manaCost="{B}{B}{B}{B}", manaValue=4)
    result = js.run(
        "__exposed.simulateTurns(" + json.dumps(deck) +
        ", " + json.dumps(dict(simulations=300, seed=3, turns=6,
                               minLands=1, maxMulligans=1)) + ")"
    )
    assert result["commander"]["colorScrewRate"] > 0.5
    assert result["commander"]["pCastableBy4"] < 0.1


def test_turn_sim_is_deterministic_for_a_seed(js):
    deck = _turn_deck()
    args = dict(simulations=150, seed=99, turns=5, minLands=1, maxMulligans=1)
    first = js.run("__exposed.simulateTurns(" + json.dumps(deck) + ", " + json.dumps(args) + ")")
    second = js.run("__exposed.simulateTurns(" + json.dumps(deck) + ", " + json.dumps(args) + ")")
    assert first == second


def test_turn_sim_reports_plan_online_for_declared_plan_cards(js):
    deck = _turn_deck()
    deck["cards"].append(card(uuid="wincon", name="Wincon", types="Sorcery",
                              type="Sorcery", colorIdentity="U",
                              manaCost="{2}{U}", manaValue=3))
    result = js.run(
        "__exposed.simulateTurns(" + json.dumps(deck) +
        ", " + json.dumps(dict(simulations=300, seed=5, turns=6,
                               minLands=1, maxMulligans=1,
                               planCards=["Wincon"])) + ")"
    )
    assert result["plan"]["cards"] == ["Wincon"]
    assert 0 <= result["plan"]["pOnlineBy6"] <= 1
    assert result["plan"]["onlineRate"] > 0


def test_turn_sim_can_disable_the_commander(js):
    deck = _turn_deck()
    result = js.run(
        "__exposed.simulateTurns(" + json.dumps(deck) +
        ", " + json.dumps(dict(simulations=50, seed=1, turns=4,
                               includeCommander=False)) + ")"
    )
    assert result["commander"] is None
    assert result["includeCommander"] is False


def test_turn_sim_rejects_an_empty_deck(js):
    result = js.run("__exposed.simulateTurns({cards: []}, {})")
    assert "error" in result


def test_power_plan_list_renders_empty_state_and_chips(js):
    empty = js.run("__exposed.powerPlanListHtml([])")
    assert "No key cards added yet" in empty
    html = js.run("__exposed.powerPlanListHtml(['Sol Ring', 'Rhystic Study'])")
    assert 'data-power-remove-card="Sol Ring"' in html
    assert 'data-power-remove-card="Rhystic Study"' in html
    assert "power-plan-chip" in html


def test_power_plan_add_trims_and_dedupes_case_insensitively(js):
    one = js.run("__exposed.powerPlanAdd([], '  Sol Ring  ')")
    assert one == ["Sol Ring"]
    two = js.run("__exposed.powerPlanAdd(['Sol Ring'], 'sol ring')")
    assert two == ["Sol Ring"]
    three = js.run("__exposed.powerPlanAdd(['Sol Ring'], 'Rhystic Study')")
    assert three == ["Sol Ring", "Rhystic Study"]
    assert js.run("__exposed.powerPlanAdd(['Sol Ring'], '   ')") == ["Sol Ring"]


def _sig_deck():
    return {
        "commander": card(uuid="cmdr", name="Cmdr", types="Creature",
                          type="Legendary Creature", manaCost="{1}{W}{B}",
                          manaValue=3, colorIdentity="W, B"),
        "cards": [card(uuid="a", name="A", types="Creature", type="Creature",
                       manaCost="{1}{W}", manaValue=2, colorIdentity="W",
                       roles=["Counters"])],
    }


def test_power_sim_signature_tracks_deck_and_plan(js):
    deck = _sig_deck()
    brief = {"plan_cards": ["A"], "commander_role": "enabler"}
    base = js.run(
        "__exposed.powerSimSignature(" + json.dumps(deck) + "," + json.dumps(brief) + ")"
    )
    again = js.run(
        "__exposed.powerSimSignature(" + json.dumps(deck) + "," + json.dumps(brief) + ")"
    )
    assert base == again

    changed_qty = _sig_deck()
    changed_qty["cards"][0]["quantity"] = 2
    assert base != js.run(
        "__exposed.powerSimSignature(" + json.dumps(changed_qty) + "," + json.dumps(brief) + ")"
    )

    changed_cmd = _sig_deck()
    changed_cmd["commander"]["manaCost"] = "{2}{W}{B}"
    assert base != js.run(
        "__exposed.powerSimSignature(" + json.dumps(changed_cmd) + "," + json.dumps(brief) + ")"
    )

    changed_plan = {"plan_cards": ["B"], "commander_role": "enabler"}
    assert base != js.run(
        "__exposed.powerSimSignature(" + json.dumps(deck) + "," + json.dumps(changed_plan) + ")"
    )

    # The commander role changes profile interpretation, not the simulation.
    changed_role = {"plan_cards": ["A"], "commander_role": "wincon"}
    assert base == js.run(
        "__exposed.powerSimSignature(" + json.dumps(deck) + "," + json.dumps(changed_role) + ")"
    )


def test_deck_from_import_loads_goldfish_and_clear_drops_it(js):
    result = js.run(
        "(function(){"
        "var d = new __exposed.Deck();"
        "d.fromImport({name:'X', commander:{uuid:'c', name:'C'}, cards:[], sections:{}, "
        "goldfish:{signature:'s', result:{simulations:10}, updatedAt:'t'}});"
        "var loaded = d.goldfish && d.goldfish.signature;"
        "d.clear();"
        "return {loaded: loaded, after: d.goldfish};"
        "})()"
    )
    assert result["loaded"] == "s"
    assert result["after"] is None


def test_goldfish_freshness_accepts_the_legacy_role_suffix(js):
    deck = _sig_deck()
    brief = {"plan_cards": ["A"], "commander_role": "enabler"}
    current = js.run(
        "__exposed.powerSimSignature(" + json.dumps(deck) + "," + json.dumps(brief) + ")"
    )
    payload = {
        "name": "X",
        "commander": deck["commander"],
        "cards": deck["cards"],
        "sections": {},
        "deckBrief": brief,
        "goldfish": {"signature": current + "|enabler", "result": {"simulations": 1}},
    }
    fresh = js.run(
        "(function(){__exposed.deck.fromImport(" + json.dumps(payload) +
        "); return __exposed.goldfishIsFresh();})()"
    )
    assert fresh is True

    payload["cards"][0]["quantity"] = 2
    stale = js.run(
        "(function(){__exposed.deck.fromImport(" + json.dumps(payload) +
        "); return __exposed.goldfishIsFresh();})()"
    )
    assert stale is False
