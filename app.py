"""Self-hosted MTG card search — Scryfall replica.

ponytail: single-file Flask app, SQLite, no ORM, no JS, no build step.
ponytail: global lock via SQLite single-writer (we're read-only, irrelevant).
ponytail: routes split into blueprint modules under mtg/blueprints/.
"""

import os
from urllib.parse import urlparse

from flask import Flask, g, session, request, abort

from mtg.shared import (
    resolve_bind_path,
    card_image, render_mana, pagination_url,
)
from mtg.similarity import similarity_label
from mtg.csrf import csrf_token
import mtg.shared as _shared

# Keep the web app and the MCP server looking at the same card database.
_shared.DATABASE = os.environ.get("MTG_DATABASE", _shared.DATABASE)

app = Flask(__name__)

# ponytail: persist secret key so sessions survive restarts
_secret_key = os.environ.get("SECRET_KEY")
if not _secret_key:
    _key_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secret_key")
    _key_path = resolve_bind_path(_key_path)
    try:
        with open(_key_path, "rb") as f:
            _secret_key = f.read()
        try:
            os.chmod(_key_path, 0o600)
        except OSError:
            pass
    except (FileNotFoundError, IsADirectoryError):
        _secret_key = os.urandom(24)
        _wrote = False
        try:
            # Create the session-signing key owner-only. The default umask
            # would leave it world-readable (0644).
            fd = os.open(
                _key_path,
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                0o600,
            )
            with os.fdopen(fd, "wb") as f:
                f.write(_secret_key)
            try:
                os.chmod(_key_path, 0o600)
            except OSError:
                pass
            _wrote = True
        except (OSError, IsADirectoryError):
            pass
        if not _wrote:
            import warnings
            warnings.warn("Could not persist secret key — sessions will not survive restarts.")
app.secret_key = _secret_key

app.config["PERMANENT_SESSION_LIFETIME"] = 30 * 24 * 3600  # 30 days
# Lax keeps the signed session cookie off cross-site form POSTs (config,
# uploads). Explicit is better than relying on browser defaults.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Bound request bodies (MTGJSON uploads are large, but not unbounded).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_UPLOAD_BYTES", str(2 * 1024 ** 3))
)


@app.before_request
def _mark_session_permanent():
    session.permanent = True


@app.before_request
def _same_origin_guard():
    """Defense-in-depth for mutating requests.

    SameSite=Lax and JSON preflight already block most cross-site writes. This
    adds an explicit Origin check when a browser supplies one, without
    requiring non-browser/API clients to send an Origin header.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    origin = request.headers.get("Origin")
    if not origin:
        return None
    if origin == "null":
        abort(403)
    parsed = urlparse(origin)
    if parsed.netloc and parsed.netloc != request.host:
        abort(403)
    return None


@app.after_request
def _add_security_headers(response):
    if request.args.get("embed") == "1":
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
    else:
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "script-src 'self' 'unsafe-inline'; font-src 'self' https://cdn.jsdelivr.net; "
        "connect-src 'self' https://cdn.jsdelivr.net; "
        "frame-ancestors 'self'"
    )
    return response


# --- Jinja globals ---

app.jinja_env.globals.update(
    card_image=card_image,
    render_mana=render_mana,
    pagination_url=pagination_url,
    similarity_label=similarity_label,
    csrf_token=csrf_token,
)


# --- DB teardown ---

@app.teardown_appcontext
def _close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.context_processor
def _inject_db_state():
    """ponytail: db_unseeded=False by default. Routes that detect a missing DB set it True."""
    return {"db_unseeded": False}


# --- Blueprints ---

from mtg.blueprints.search import search_bp
from mtg.blueprints.similar import similar_bp
from mtg.blueprints.chat import chat_bp
from mtg.blueprints.config import config_bp
from mtg.blueprints.eval import eval_bp
from mtg.blueprints.eval_landing import eval_landing_bp
from mtg.blueprints.deck_analysis import deck_analysis_bp
from mtg.blueprints.deck_review import deck_review_bp
from mtg.blueprints.deep_dive import deep_dive_bp
from mtg.blueprints.deck_versions import deck_versions_bp
from mtg.blueprints.decks import decks_bp
from mtg.blueprints.templates_bp import templates_bp
from mtg.blueprints.tags import tags_bp
from mtg.blueprints.pricing import pricing_bp

app.register_blueprint(search_bp)
app.register_blueprint(similar_bp)
app.register_blueprint(chat_bp)
app.register_blueprint(config_bp)
app.register_blueprint(eval_bp)
app.register_blueprint(eval_landing_bp)
app.register_blueprint(deck_analysis_bp)
app.register_blueprint(deck_review_bp)
app.register_blueprint(deep_dive_bp)
app.register_blueprint(deck_versions_bp)
app.register_blueprint(decks_bp)
app.register_blueprint(templates_bp)
app.register_blueprint(tags_bp)
app.register_blueprint(pricing_bp)


# --- Run ---

if __name__ == "__main__":
    # Loopback by default. Docker sets FLASK_HOST=0.0.0.0 inside the container;
    # host-side exposure is controlled by the compose port bindings.
    app.run(
        host=os.environ.get("FLASK_HOST", "127.0.0.1"),
        debug=os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes"),
    )
