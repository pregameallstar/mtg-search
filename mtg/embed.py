"""ponytail: embed card oracle text, retrieve top-N mechanically similar cards.

Index built once per DB ingest. Search is ~100ms, local, free.

Build:  embed.build(db_path) → saves index to disk
Search: embed.find(db_path, commander_text, top_k=200) → list of card dicts
Status: embed.status() → dict with built/building/count/timestamp
"""

import json
import os
import re
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timezone

import numpy as np


INDEX_DIR = "embeddings"
MODEL_NAME = os.environ.get("MTG_EMBED_MODEL", "all-MiniLM-L6-v2")
# Bump when the document template changes so build_info records the shape.
DOC_VERSION = 2
JARGON_FILE = os.path.join(os.path.dirname(__file__), "jargon.json")
_jargon_cache = None


def model_prefixes() -> tuple[str, str]:
    """Return (query_prefix, passage_prefix) for the configured model.

    BGE retrieval models expect an instruction on the query side; E5 expects
    ``query:``/``passage:`` prefixes. MiniLM uses no prefixes.
    """
    name = MODEL_NAME.lower()
    if "bge" in name:
        return ("Represent this sentence for searching relevant passages: ", "")
    if "e5" in name:
        return ("query: ", "passage: ")
    return ("", "")

# ponytail: a build should take minutes at most.  If the lock file is older than
# this many seconds, the process was probably killed mid-build. It is reported as
# stale rather than deleted — a slow CPU build can legitimately exceed this, and
# deleting a live build's marker would let a second build start concurrently.
LOCK_STALE_SECONDS = 3600  # 1 hour

_index_globals = {}  # ponytail: module-level model/numpy cache per process lifetime
_build_lock = threading.Lock()  # ponytail: prevent concurrent builds
_index_lock = threading.RLock()  # guards index file replacement and loading
_model_lock = threading.Lock()  # guards the lazy SentenceTransformer load
_jargon_lock = threading.Lock()  # guards the lazy jargon map load
_jargon_failed_at = 0.0
_JARGON_RETRY_SECONDS = 60.0  # retry a failed jargon load instead of caching {}

# A generation pointer makes the vector/meta pair atomically swappable across
# processes: the two files are immutable once written, and current.json is the
# only file replaced in place. A reader therefore never mixes generations.
POINTER_FILE = "current.json"


def _info_path():
    return os.path.join(INDEX_DIR, "build_info.json")


def _lock_path():
    return os.path.join(INDEX_DIR, ".build.lock")


def _pointer_path():
    return os.path.join(INDEX_DIR, POINTER_FILE)


def _read_pointer():
    """Return the current index pointer dict, or None for a legacy index."""
    try:
        with open(_pointer_path(), encoding="utf-8") as f:
            pointer = json.load(f)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(pointer, dict):
        return None
    generation = str(pointer.get("generation") or "").strip()
    if not generation:
        return None
    return pointer


def _generation_paths(generation):
    """Return the immutable (vectors, meta) paths for one build generation."""
    return (
        os.path.join(INDEX_DIR, f"vectors-{generation}.npy"),
        os.path.join(INDEX_DIR, f"meta-{generation}.json"),
    )


def _write_json_atomic(path, data):
    """Atomically replace a small JSON file (readable by other processes)."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".json.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _stale_index_reason():
    """Return why the on-disk index doesn't match this process, or None.

    ``build_info.json`` records the model and document template version. If
    either differs from the running code, the stored vectors were produced by a
    different encoder/template and scores would be silently meaningless
    (report EMB-1). A missing build_info is treated as legacy/unknown.
    """
    try:
        with open(_info_path(), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(info, dict):
        return None
    model = info.get("model")
    if model and model != MODEL_NAME:
        return (
            f"Embedding index was built with model {model!r} but this process "
            f"uses {MODEL_NAME!r}. Rebuild the index."
        )
    doc_version = info.get("doc_version")
    if doc_version is not None:
        try:
            doc_version = int(doc_version)
        except (TypeError, ValueError):
            doc_version = None
        if doc_version is not None and doc_version != DOC_VERSION:
            return (
                f"Embedding index doc_version {doc_version} does not match "
                f"DOC_VERSION {DOC_VERSION}. Rebuild the index."
            )
    return None


def status():
    """Return dict: {built, building, cards, built_at, error, stale, staleLock}."""
    stale_lock = False
    stale_started_at = None
    if os.path.exists(_lock_path()):
        try:
            lock_age = time.time() - os.path.getmtime(_lock_path())
            with open(_lock_path()) as f:
                stale_started_at = f.read().strip()
            if lock_age <= LOCK_STALE_SECONDS:
                return {"built": False, "building": True,
                        "started_at": stale_started_at, "cards": 0,
                        "built_at": None, "error": None,
                        "stale": False, "staleLock": False}
            # Older than the threshold: report, do not delete (see above).
            stale_lock = True
        except OSError:
            pass  # lock file vanished or unreadable — rare, fall through

    stale_reason = _stale_index_reason()
    if os.path.exists(_info_path()):
        try:
            with open(_info_path()) as f:
                info = json.load(f)
        except (json.JSONDecodeError, OSError):
            info = {}
        if not isinstance(info, dict):
            info = {}
        cards = info.get("cards", 0)
        built_at = info.get("built_at")
        error = info.get("error")

        # ponytail: if build_info reports 0 cards (e.g. from a failed build),
        # cross-check the actual index files.  A stale build_info shouldn't
        # mislead status when a valid index exists on disk.
        if cards == 0:
            real_count = _index_card_count()
            if real_count > 0:
                cards = real_count
                error = None  # clear stale error — the index is usable

        result = {"built": True, "building": False, "cards": cards,
                  "built_at": built_at, "error": error}
    else:
        result = {"built": False, "building": False, "cards": 0,
                  "built_at": None, "error": None}

    result["stale"] = bool(stale_reason)
    result["staleLock"] = stale_lock
    if stale_reason:
        # The index exists but is unusable; find() returns [] until a rebuild.
        # Report not-built so the Configuration page surfaces the reason
        # instead of claiming a working index (report EMB-1).
        result["built"] = False
        result["warning"] = stale_reason
        result["error"] = stale_reason
    if stale_lock:
        result["started_at"] = stale_started_at
    return result


def _index_card_count():
    """Return the number of entries in the current index meta, or 0 if absent."""
    pointer = _read_pointer()
    if pointer:
        _, m_path = _generation_paths(pointer["generation"])
    else:
        m_path = os.path.join(INDEX_DIR, "meta.json")
    if not os.path.exists(m_path):
        return 0
    # Don't load the whole 8 MB file just for a count — stream and count
    # top-level array entries cheaply.
    try:
        with open(m_path) as f:
            # meta.json is a JSON array of objects, one per card.  Count "name"
            # keys as a proxy for array entries — avoids full deserialization.
            return f.read().count('"name"')
    except (OSError, UnicodeDecodeError):
        return 0


def build(db_path):
    """Embed all unique English cards and save vectors + metadata to disk.

    Thread-safe: only one build at a time across the process. The two index
    files are written to temporary names and replaced under ``_index_lock`` so
    a concurrent ``find`` never sees a half-written or mismatched pair.
    """
    if not _build_lock.acquire(blocking=False):
        return 0  # another build is running

    try:
        os.makedirs(INDEX_DIR, exist_ok=True)
        # Cross-process guard: the in-process lock above only covers this
        # process. A fresh lock file means another process (e.g. the MCP server)
        # is already building. Locks older than LOCK_STALE_SECONDS are treated
        # as orphaned so a crashed build does not block rebuilds forever.
        if os.path.exists(_lock_path()):
            try:
                lock_age = time.time() - os.path.getmtime(_lock_path())
            except OSError:
                lock_age = 0
            if lock_age <= LOCK_STALE_SECONDS:
                return 0
        with open(_lock_path(), "w") as f:
            f.write(datetime.now(timezone.utc).isoformat())

        try:
            from mtg.roles import classify_roles

            # Reuse the cached model rather than loading a second copy — build
            # used to double peak memory during a rebuild (report EMB-4).
            model = _get_model()
            db = sqlite3.connect(db_path)
            db.row_factory = sqlite3.Row
            try:
                rows = db.execute("""
                    SELECT c.uuid, c.name, COALESCE(c.text, '') AS text,
                           COALESCE(c.type, '') AS type, COALESCE(c.types, '') AS types,
                           COALESCE(c.keywords, '') AS keywords,
                           COALESCE(c.colorIdentity, '') AS colorIdentity, c.manaValue,
                           COALESCE(ci.scryfallId, '') AS scryfallId
                    FROM cards c
                    LEFT JOIN cardIdentifiers ci ON c.uuid = ci.uuid
                    WHERE c.language = 'English' AND (c.side IS NULL OR c.side = 'a')
                    ORDER BY c.name
                """).fetchall()
            finally:
                db.close()

            # Put name, type, keywords and role tags at the FRONT of the
            # document: the MiniLM encoder truncates at ~256 tokens, and these
            # signals are what let "voltron" reach Equipment/Protection cards
            # instead of cards that merely contain the word "commander".
            texts = []
            for r in rows:
                info = classify_roles({
                    "name": r["name"],
                    "text": r["text"],
                    "type": r["type"],
                    "types": r["types"],
                    "keywords": r["keywords"],
                })
                roles = ", ".join(info["roles"])
                texts.append(
                    f"{r['name']}. {r['type']}. "
                    f"Keywords: {r['keywords'] or 'none'}. "
                    f"Roles: {roles or 'none'}. "
                    f"{r['text']}"
                )
            _, passage_prefix = model_prefixes()
            embeddings = model.encode(
                [passage_prefix + text for text in texts],
                show_progress_bar=False, batch_size=256,
                normalize_embeddings=True,
            )

            meta = [
                {
                    "uuid": r["uuid"],
                    "name": r["name"],
                    "type": r["type"],
                    "types": r["types"],
                    "keywords": r["keywords"],
                    "colorIdentity": r["colorIdentity"],
                    "manaValue": r["manaValue"],
                    "scryfallId": r["scryfallId"],
                }
                for r in rows
            ]

            # Unique, immutable generation files. The pointer below is the only
            # file replaced in place, so a cross-process reader can never pair
            # new vectors with old metadata (report EMB-2).
            generation = f"{int(time.time() * 1000)}-{os.getpid()}"
            vectors_path, meta_path = _generation_paths(generation)
            v_tmp = m_tmp = p_tmp = None
            try:
                v_fd, v_tmp = tempfile.mkstemp(
                    prefix=".vectors.", suffix=".npy", dir=INDEX_DIR,
                )
                os.close(v_fd)
                np.save(v_tmp, embeddings)

                m_fd, m_tmp = tempfile.mkstemp(
                    prefix=".meta.", suffix=".json", dir=INDEX_DIR,
                )
                with os.fdopen(m_fd, "w") as f:
                    json.dump(meta, f)
                    f.flush()
                    os.fsync(f.fileno())

                with _index_lock:
                    os.replace(v_tmp, vectors_path)
                    v_tmp = None
                    os.replace(m_tmp, meta_path)
                    m_tmp = None
                    p_fd, p_tmp = tempfile.mkstemp(
                        prefix=".current.", suffix=".json", dir=INDEX_DIR,
                    )
                    with os.fdopen(p_fd, "w") as f:
                        json.dump({
                            "generation": generation,
                            "model": MODEL_NAME,
                            "doc_version": DOC_VERSION,
                            "cards": len(rows),
                        }, f)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(p_tmp, _pointer_path())
                    p_tmp = None
            finally:
                for tmp_path in (v_tmp, m_tmp, p_tmp):
                    if tmp_path:
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass

            # Write success info
            now = datetime.now(timezone.utc).isoformat()
            query_prefix, passage_prefix = model_prefixes()
            _write_json_atomic(_info_path(), {
                "cards": len(rows), "built_at": now,
                "doc_version": DOC_VERSION, "model": MODEL_NAME,
                "query_prefix": query_prefix,
                "passage_prefix": passage_prefix,
            })

            return len(rows)

        except Exception as e:
            _write_json_atomic(_info_path(), {
                "cards": 0, "built_at": None, "error": str(e),
            })
            return 0

        finally:
            try:
                os.unlink(_lock_path())
            except OSError:
                pass
    finally:
        _build_lock.release()


_COLOR_WORDS = {
    "white": "W", "blue": "U", "black": "B", "red": "R", "green": "G",
    "colorless": "C",
    "azorius": "WU", "dimir": "UB", "rakdos": "BR", "gruul": "RG",
    "selesnya": "GW", "orzhov": "WB", "izzet": "UR", "golgari": "BG",
    "boros": "RW", "simic": "GU",
    "bant": "GWU", "esper": "WUB", "grixis": "UBR", "jund": "BRG",
    "naya": "RGW", "abzan": "WBG", "jeskai": "URW", "sultai": "BGU",
    "mardu": "RWB", "temur": "RGU",
}

_TYPE_WORDS = {
    "artifact": ("artifact", "artifacts"),
    "artifacts": ("artifact", "artifacts"),
    "creature": ("creature", "creatures"),
    "creatures": ("creature", "creatures"),
    "enchantment": ("enchantment", "enchantments"),
    "enchantments": ("enchantment", "enchantments"),
    "instant": ("instant", "instants"),
    "instants": ("instant", "instants"),
    "land": ("land", "lands"),
    "lands": ("land", "lands"),
    "planeswalker": ("planeswalker", "planeswalkers"),
    "planeswalkers": ("planeswalker", "planeswalkers"),
    "sorcery": ("sorcery", "sorceries"),
    "sorceries": ("sorcery", "sorceries"),
    "battle": ("battle", "battles"),
    "battles": ("battle", "battles"),
    "equipment": ("equipment",),
    "legendary": ("legendary",),
}


# Card types as MTGJSON stores them in `cards.types`. Used to derive a usable
# `types` value from the raw type line when metadata predates the field.
_CARD_TYPES = (
    "Artifact", "Battle", "Creature", "Enchantment", "Instant", "Land",
    "Kindred", "Planeswalker", "Sorcery", "Tribal",
)


def card_types(card: dict) -> str:
    """Return the card's types, falling back to the type line.

    Index metadata written before ``types`` existed only carries ``type``
    ("Legendary Creature — Human Knight"); callers need the actual card types
    for gate comparisons (report S-1).
    """
    raw = str(card.get("types") or "").strip()
    if raw:
        return raw
    type_line = str(card.get("type") or "")
    found = [
        name for name in _CARD_TYPES
        if re.search(r"(?<![A-Za-z])" + name + r"(?![A-Za-z])", type_line, re.IGNORECASE)
    ]
    return ", ".join(found)


def _ci_letters(raw: str) -> set[str]:
    return {char for char in str(raw or "").upper() if char in "WUBRGC"}


# Words that are legitimately part of a mechanic or card-name phrase even when
# they also name a type/color. They must not be stripped as redundant filters
# ("battle cry", "White Sun's Twilight") — report EMB-3.
_PROTECTED_PHRASES = (
    "battle cry", "battlebond",
    "white sun", "blue sun", "black sun", "red sun", "green sun",
    "white lotus", "black lotus",
    "white mana", "blue mana", "black mana", "red mana", "green mana",
)


def _protected_spans(text: str) -> list[tuple[int, int]]:
    lowered = text.lower()
    spans = []
    for phrase in _PROTECTED_PHRASES:
        start = lowered.find(phrase)
        while start != -1:
            spans.append((start, start + len(phrase)))
            start = lowered.find(phrase, start + 1)
    return spans


def strip_filter_terms(query: str, color_identity: str = "", card_type: str = "") -> str:
    """Remove redundant filter words before encoding.

    When the caller already filters to ``color_identity`` or ``card_type``,
    repeating those words in the query only dilutes the semantic signal (e.g.
    "blue black green voltron" would otherwise match cards that mention colors).

    Words that are part of a real mechanic or card-name phrase are preserved so
    "battle cry" and "White Sun's Twilight" keep their signal (report EMB-3).
    All spans are computed against the original text in one pass so removals
    cannot shift the offsets used by later matches.
    """
    if not query:
        return query

    words: set[str] = set()
    allowed = _ci_letters(color_identity)
    if allowed:
        for word, letters in _COLOR_WORDS.items():
            if set(letters) <= allowed:
                words.add(word)
    if card_type:
        wanted = str(card_type).lower()
        for word, forms in _TYPE_WORDS.items():
            if any(form in wanted for form in forms):
                words.add(word)
    if not words:
        return query

    alternation = "|".join(
        re.escape(word) + r"s?"
        for word in sorted(words, key=len, reverse=True)
    )
    pattern = re.compile(
        r"(?<![a-z0-9])(?:" + alternation + r")(?![a-z0-9])",
        re.IGNORECASE,
    )
    protected = _protected_spans(query)
    spans = [
        match.span()
        for match in pattern.finditer(query)
        if not any(start <= match.start() < end for start, end in protected)
    ]
    if not spans:
        return query

    chars = list(query)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    cleaned = re.sub(r"\s+", " ", "".join(chars)).strip()
    return cleaned or query


def _jargon() -> dict:
    """Load the auditable Commander jargon expansion map (cached).

    A failed load is retried after ``_JARGON_RETRY_SECONDS`` rather than cached
    as ``{}`` for the process lifetime (report EMB-4).
    """
    global _jargon_cache, _jargon_failed_at
    if _jargon_cache is not None:
        return _jargon_cache
    with _jargon_lock:
        if _jargon_cache is not None:
            return _jargon_cache
        if _jargon_failed_at and (
            time.time() - _jargon_failed_at < _JARGON_RETRY_SECONDS
        ):
            return {}
        try:
            with open(JARGON_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
            _jargon_cache = {
                str(key).lower(): str(value)
                for key, value in data.items()
                if str(key).strip() and str(value).strip()
            }
            _jargon_failed_at = 0.0
        except (OSError, ValueError, AttributeError):
            _jargon_failed_at = time.time()
            return {}
    return _jargon_cache


def expand_query(query: str) -> str:
    """Append Commander jargon expansions to a query.

    Matching is whole-phrase and case-insensitive. Expansions are data-driven
    (`mtg/jargon.json`) so they can be audited and revised without code changes.
    """
    if not query:
        return query
    text = query.lower().replace("-", " ")
    additions = []
    for phrase, expansion in sorted(
        _jargon().items(), key=lambda item: len(item[0]), reverse=True
    ):
        normalized = phrase.replace("-", " ")
        variants = [normalized]
        if not normalized.endswith("s"):
            variants.append(normalized + "s")
        matched = any(
            re.search(
                r"(?<![a-z0-9])" + re.escape(variant) + r"(?![a-z0-9])",
                text,
            )
            for variant in variants
        )
        if matched:
            additions.append(expansion)
            if len(additions) >= 6:
                break
    if not additions:
        return query
    return (query + " " + " ".join(additions))[:1200]


def find(db_path, oracle_text, top_k=200, expand=False,
         color_identity="", card_type=""):
    """Return top_k cards mechanically similar to oracle_text.

    Filter words are stripped when the corresponding filter is supplied, then
    the curated Commander jargon map is applied before encoding.
    Returns list of {name, type, keywords, colorIdentity, manaValue, text, score}.
    """
    if not oracle_text:
        return []

    oracle_text = strip_filter_terms(oracle_text, color_identity, card_type)
    if expand:
        oracle_text = expand_query(oracle_text)
    vectors, meta = _load_index()
    if vectors is None:
        return []

    from sentence_transformers import SentenceTransformer
    model = _get_model()

    query_prefix, _ = model_prefixes()
    query_vec = model.encode(
        [query_prefix + oracle_text], normalize_embeddings=True
    )[0]
    # ponytail: build() stores normalized vectors, so we can skip re-normalization here
    scores = np.dot(vectors, query_vec)
    top_indices = np.argsort(scores)[::-1][:top_k]

    # Enrich with oracle text and set info from DB — batch query instead of one
    # per result. The index meta only carries card fields, so printing info is
    # looked up here for callers that need to filter or display it.
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    try:
        uuids = [meta[i]["uuid"] for i in top_indices]
        detail_map = {}
        if uuids:
            placeholders = ",".join("?" * len(uuids))
            for row in db.execute(
                f"""SELECT c.uuid, COALESCE(c.text, '') AS text,
                           c.setCode, c.number, s.name AS setName
                    FROM cards c
                    LEFT JOIN sets s ON c.setCode = s.code
                    WHERE c.uuid IN ({placeholders})""",
                uuids,
            ):
                detail_map[row["uuid"]] = {
                    "text": row["text"],
                    "setCode": row["setCode"],
                    "number": row["number"],
                    "setName": row["setName"],
                }
    finally:
        # Always close, including when the enrichment query raises (EMB-4).
        db.close()

    results = []
    for idx in top_indices:
        card = dict(meta[idx])
        card["score"] = round(float(scores[idx]), 4)
        card.update(detail_map.get(card["uuid"], {"text": ""}))
        results.append(card)

    return results


def _load_index():
    """Return (vectors, meta) from disk, or (None, None) if unusable."""
    with _index_lock:
        # Prefer the generation pointer: its files are immutable, so a
        # concurrent rebuild can never produce a mixed vector/meta pair.
        pointer = _read_pointer()
        if pointer:
            v_path, m_path = _generation_paths(pointer["generation"])
        else:
            # Legacy layout written before the generation pointer existed.
            v_path = os.path.join(INDEX_DIR, "vectors.npy")
            m_path = os.path.join(INDEX_DIR, "meta.json")
        if not os.path.exists(v_path) or not os.path.exists(m_path):
            return None, None
        if _stale_index_reason():
            # Built with a different model/template: scores would be garbage.
            return None, None
        try:
            vectors = np.load(v_path)
            with open(m_path, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError, json.JSONDecodeError):
            return None, None
        if not isinstance(meta, list) or len(vectors) != len(meta):
            # Defensive: a mismatched pair is unusable.
            return None, None
        return vectors, meta


def _get_model():
    """Return cached SentenceTransformer model (thread-safe lazy load)."""
    model = _index_globals.get("model")
    if model is not None:
        return model
    with _model_lock:
        if "model" not in _index_globals:
            from sentence_transformers import SentenceTransformer
            _index_globals["model"] = SentenceTransformer(MODEL_NAME)
        return _index_globals["model"]
