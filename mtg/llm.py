"""ponytail: one generate() function, two backends. Env-var config, no class."""

import json
import os
import re
import sys
import urllib.request
from urllib.parse import urlparse


def _parse_json(text):
    """Parse JSON from LLM output, robust against common formatting mistakes.

    Returns whatever ``json.loads`` produces (object, array, or scalar). Callers
    that need an object must check ``isinstance(result, dict)``; ``generate()``
    enforces that contract for the normal LLM paths.
    """
    if not text or not text.strip():
        raise ValueError("LLM returned empty response")
    # Strip markdown code fences
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text.rsplit("\n", 1)[0] if "\n" in text else text[:-3]
        text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Fix trailing commas before } or ]
    text = re.sub(r",\s*([}\]])", r"\1", text)

    # Fix unescaped newlines/tabs inside quoted strings (LLMs sometimes do).
    # ponytail: run this BEFORE the comma-insertion regexes. Those regexes treat
    # a newline as a token boundary, so an unescaped newline inside a string
    # could otherwise get a comma injected into the string value.
    def _fix_strings(m):
        inner = m.group(1)
        inner = inner.replace("\t", "\\t").replace("\r", "\\r")
        if inner.count("\n") > 0 and '\\n' not in inner:
            inner = inner.replace("\n", "\\n")
        return '"' + inner + '"'

    text = re.sub(r'"([^"\\]*(?:\\.[^"\\]*)*)"', _fix_strings, text)

    # Fix missing commas between JSON tokens
    # ponytail: LLMs often forget commas between array elements or object pairs.
    # These patterns match two adjacent JSON values without a comma between them.
    text = re.sub(r'"\s*\n\s*"', '",\n"', text)          # "val"\n"val"  — string followed by string
    text = re.sub(r'"\s*\n\s*\{', '",\n{', text)          # "val"\n{      — string followed by object
    text = re.sub(r'}\s*\n\s*"', '},\n"', text)           # }\n"val"      — object followed by string
    text = re.sub(r'}\s*\n\s*\{', '},\n{', text)          # }\n{          — object followed by object
    text = re.sub(r'\]\s*\n\s*"', '],\n"', text)          # ]\n"val"      — array close followed by string
    text = re.sub(r'\]\s*\n\s*\{', '],\n{', text)         # ]\n{          — array close followed by object
    text = re.sub(r'(\d+|true|false|null)\s*\n\s*"', r'\1,\n"', text)  # number/bool\n"val"
    text = re.sub(r'(\d+|true|false|null)\s*\n\s*\{', r'\1,\n{', text)  # number/bool\n{

    # ponytail: fix invalid JSON escape sequences — LLMs sometimes use
    # Python/shell escaping in JSON (e.g. \', \=, \s). Valid JSON escapes:
    # \" \\ \/ \b \f \n \r \t \uXXXX. Drop the backslash on others.
    text = re.sub(r'\\([^"\\\/bfnrtu])', r'\1', text)

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        print(f"llm: JSON parse failed after repair: {e}", file=sys.stderr)
        print(f"llm: raw text (first 2000 chars): {text[:2000]}", file=sys.stderr)
        raise


def _timeout_seconds(timeout=None):
    """Return a bounded request timeout so a hung endpoint cannot wedge a job."""
    if timeout is not None:
        try:
            return max(1.0, float(timeout))
        except (TypeError, ValueError):
            pass
    try:
        return max(1.0, float(os.environ.get("LLM_TIMEOUT_SECONDS", "120")))
    except (TypeError, ValueError):
        return 120.0


def generate(system_prompt, user_prompt, backend=None, api_key=None,
             base_url=None, model=None, timeout=None):
    """Send prompt to configured LLM, return a parsed JSON **object** (dict).

    Args override env vars when provided. Falls back to env vars otherwise.
    ``timeout`` bounds the HTTP request (default 120s, or LLM_TIMEOUT_SECONDS).

    Raises ``ValueError`` when the response parses to a non-object (array,
    string, number). Callers already retry on ``ValueError`` with a stricter
    "return only valid JSON" prompt; ``_parse_json`` itself stays permissive so
    lower-level callers that want arrays can still use it directly.
    """
    backend = backend or os.environ.get("LLM_BACKEND", "openai")
    api_key = api_key or os.environ.get("LLM_API_KEY")
    if not api_key:
        raise RuntimeError(
            "No API key configured. Set LLM_API_KEY in the config form below "
            "or as an environment variable."
        )
    timeout = _timeout_seconds(timeout)

    if backend == "anthropic":
        model = model or os.environ.get("LLM_MODEL", "claude-sonnet-5")
        result = _anthropic(api_key, model, system_prompt, user_prompt, timeout)
    else:
        base_url = base_url or os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")
        model = model or os.environ.get("LLM_MODEL", "gpt-4o")
        result = _openai(api_key, base_url, model, system_prompt, user_prompt, timeout)
    if not isinstance(result, dict):
        raise ValueError("LLM returned a non-object JSON response.")
    return result


def _normalize_openai_base_url(base_url):
    """Accept a Studio/Ollama root, an internal API path, or a pasted endpoint.

    The OpenAI SDK appends ``/chat/completions`` itself, so the base URL must
    be the API root. Users commonly paste ``http://host:8888`` (Studio's root),
    ``/api/inference``, ``/api/inference/v1``, or a full endpoint; several of
    those would otherwise return 405.
    """
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        return base
    for suffix in ("/chat/completions", "/completions", "/responses", "/models"):
        while base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
    parsed = urlparse(base)
    path = parsed.path.rstrip("/")
    # Unsloth Studio exposes the same OpenAI API at /v1 and /api/inference.
    # Prefer /v1 when the user pasted an internal Studio route.
    studio_markers = (
        "/api/inference", "/api/models", "/api/chat",
        "/inference", "/models",
    )
    if any(marker in path for marker in studio_markers):
        return f"{parsed.scheme}://{parsed.netloc}/v1"
    if path in ("", "/"):
        return base + "/v1"
    if path.endswith("/v1"):
        return base
    # A path containing /v1/... but not ending at /v1 (e.g. /v1/models/chat)
    # should be reduced back to the /v1 root.
    marker = path.find("/v1/")
    if marker != -1:
        return f"{parsed.scheme}://{parsed.netloc}{path[:marker + 3]}"
    return base


def _openai_base_candidates(base_url):
    """Base URLs to try, ending with the server's /v1 root.

    The first candidate is what the user configured, so a custom compatible
    gateway keeps working. If that path returns 404/405, the normalized form
    and finally ``origin/v1`` are tried. This covers Studio paths such as
    ``/api/v1``, ``/api/models/list``, and ``/api/inference/v1`` without
    breaking providers that use a custom base path.
    """
    base = str(base_url or "").strip().rstrip("/")
    out: list[str] = []

    def add(value):
        value = str(value or "").strip().rstrip("/")
        if value and value not in out:
            out.append(value)

    add(base)
    add(_normalize_openai_base_url(base))
    parsed = urlparse(base)
    if parsed.scheme and parsed.netloc:
        add(f"{parsed.scheme}://{parsed.netloc}/v1")
    return out


def _openai(api_key, base_url, model, system_prompt, user_prompt, timeout=120.0):
    try:
        from openai import OpenAI
    except ImportError:
        raise RuntimeError("Missing 'openai' package. Run: pip install openai") from None

    # max_retries=0: a review already retries malformed JSON once, and silently
    # retrying timeouts/auth errors multiplies the time a stuck job runs.
    candidates = _openai_base_candidates(base_url)
    last_error = None
    for index, candidate in enumerate(candidates):
        client = OpenAI(
            base_url=candidate,
            api_key=api_key,
            timeout=timeout,
            max_retries=0,
        )
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.7,
            )
        except Exception as exc:
            last_error = exc
            status = getattr(exc, "status_code", None)
            # Only a path/method miss is worth retrying at the /v1 root.
            if status in (404, 405) and index < len(candidates) - 1:
                continue
            raise RuntimeError(
                f"LLM request to {candidate}/chat/completions failed: {exc}"
            ) from exc
        # JSON parsing intentionally stays outside the retry: _run_llm uses a
        # ValueError here to ask the model for stricter JSON once.
        return _parse_json(resp.choices[0].message.content)
    raise RuntimeError(
        "LLM request failed for " + ", ".join(candidates) + f": {last_error}"
    ) from last_error


def _anthropic(api_key, model, system_prompt, user_prompt, timeout=120.0):
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("Missing 'anthropic' package. Run: pip install anthropic") from None

    client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=0)
    resp = client.messages.create(
        model=model,
        max_tokens=8192,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )
    # ponytail: skip thinking/reasoning blocks, find the text response
    text = ""
    for block in resp.content:
        if hasattr(block, "text"):
            text = block.text
            break
    return _parse_json(text)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep the Authorization header only on same-host redirects.

    A configured (or compromised) endpoint could redirect to an attacker host;
    urllib would otherwise resend ``Authorization: Bearer <key>``.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            old_host = urlparse(req.full_url).netloc.lower()
            new_host = urlparse(newurl).netloc.lower()
            if old_host != new_host:
                new_req.remove_header("Authorization")
        return new_req


def _model_urls(base_url: str) -> list[str]:
    """Candidate model-list endpoints for OpenAI, Ollama, and Unsloth Studio.

    Studio's OpenAI-compatible models live at ``/v1/models`` even when the
    configured base URL is the Studio root (``http://host:8888``), so try the
    ``/v1`` form first when the base URL does not already end in ``/v1``.
    Studio's ``/v1/models`` only lists *loaded* models; the ``/api/models/*``
    routes expose the downloaded/default catalog, so they are queried too.
    """
    base = base_url.rstrip("/")
    normalized = _normalize_openai_base_url(base)
    root = normalized[:-3].rstrip("/") if normalized.endswith("/v1") else normalized
    if base.endswith("/v1"):
        urls = [base + "/models", base + "/api/tags"]
    else:
        urls = [base + "/v1/models", base + "/models", base + "/api/tags"]
    if normalized and normalized != base:
        urls.insert(0, normalized + "/models")
    urls += [
        root + "/api/models/local",
        root + "/api/models/cached-models",
        root + "/api/models/list",
    ]
    out = []
    for url in urls:
        if url not in out:
            out.append(url)
    return out


def _models_from_payload(data) -> list[dict]:
    """Normalize OpenAI ``data``, Ollama ``models``, or Studio ``cached`` rows."""
    items = []
    if isinstance(data, dict):
        for key in ("data", "models", "cached"):
            value = data.get(key)
            if isinstance(value, list):
                items = value
                break
    elif isinstance(data, list):
        items = data
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        model_id = (
            item.get("id") or item.get("name")
            or item.get("repo_id") or item.get("model")
            or item.get("model_path") or item.get("path")
        )
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        entry = {"id": model_id, "name": item.get("name") or model_id}
        if "loaded" in item:
            entry["loaded"] = bool(item.get("loaded"))
        out.append(entry)
    return sorted(out, key=lambda entry: entry["id"])


def fetch_models(base_url, api_key):
    """Return [{"id", "name", "loaded"?}] from the endpoint.

    Tries the OpenAI ``/v1/models`` shape (including Unsloth Studio), the
    unprefixed ``/models`` form, Ollama ``/api/tags``, and Studio's downloaded
    catalog routes. ``/v1/models`` is treated as the loaded set; Studio's
    ``/api/models/*`` routes are treated as available-but-not-loaded.
    """
    opener = urllib.request.build_opener(_SafeRedirectHandler)

    last_err = None
    saw_response = False
    for url in _model_urls(base_url):
        try:
            req = urllib.request.Request(url)
            if api_key:
                req.add_header("Authorization", f"Bearer {api_key}")
            with opener.open(req, timeout=10) as resp:
                data = json.loads(resp.read())
            saw_response = True
            models = _models_from_payload(data)
            if not models:
                continue
            if "/api/models/" in url:
                for model in models:
                    model.setdefault("loaded", False)
            elif url.endswith("/v1/models"):
                for model in models:
                    model.setdefault("loaded", True)
            return models
        except Exception as e:
            last_err = e
    if saw_response:
        return []
    raise last_err or RuntimeError("No models found at base URL")
