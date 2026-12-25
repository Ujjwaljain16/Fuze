#!/usr/bin/env python3
"""
The Flask app: create_app() puts together the parts in web/ and the API blueprints.
"""

import os
import sys
from dotenv import load_dotenv

# Add backend directory to path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

load_dotenv()

from core.logging_config import configure_logging, get_logger

configure_logging(debug=os.environ.get('FLASK_DEBUG', 'false').lower() == 'true')
logger = get_logger(__name__)

# Error tracking, before Flask is imported so its integration hooks in. A no-op without
# SENTRY_DSN; the RQ worker initialises it first with its own component tag.
from core.sentry_setup import init_sentry

init_sentry(component='web')

from flask import Flask

from blueprints.account import account_bp
from blueprints.ask import ask_bp
from blueprints.auth import auth_bp
from blueprints.bookmarks import bookmarks_bp
from blueprints.dashboard import dashboard_bp
from blueprints.events import events_bp
from blueprints.profile import profile_bp
from blueprints.projects import projects_bp
from blueprints.recommendations import recommendations_bp
from blueprints.search import search_bp
from blueprints.tasks import tasks_bp
from blueprints.user_api_key import user_api_key_bp
from core.app_env import app_env, require_secrets
from middleware.rate_limiting import init_rate_limiter
from web.cors import init_cors
from web.database import init_database
from web.errors import init_errors
from web.health import health_bp
from web.request_hooks import init_request_hooks
from web.tokens import init_tokens

try:
    from flask_compress import Compress
except ImportError:  # in the production image, but not needed to develop
    logger.warning("Flask-Compress not available, responses are not compressed")
    Compress = None

BLUEPRINTS = (health_bp, auth_bp, projects_bp, tasks_bp, bookmarks_bp, profile_bp, search_bp, events_bp,
              account_bp, ask_bp, dashboard_bp, recommendations_bp, user_api_key_bp)


def create_app(config_name: str = None) -> Flask:
    # Run startup integrity checks before booting the app
    if not os.environ.get('SKIP_STARTUP_VALIDATION'):
        try:
            from core.startup_validation import validate_startup_integrity
            validate_startup_integrity()
        except Exception as e:
            logger.critical("startup_validation_fatal_error", extra={"error": str(e)})
            sys.exit(f"Startup failed: {e}")

    app = Flask(__name__)
    _configure(app, config_name or app_env())

    init_request_hooks(app)
    init_cors(app)  # before the rate limiter, so that preflights don't count as requests
    _init_rate_limits(app)
    if Compress is not None:
        Compress(app)
    init_database(app)
    init_tokens(app)
    for blueprint in BLUEPRINTS:
        app.register_blueprint(blueprint)
    init_errors(app)
    return app


def _configure(app, env: str) -> None:
    if env == 'production':
        app.config.from_object('config.ProductionConfig')
        require_secrets()
    elif env == 'testing':
        app.config.from_object('config.TestingConfig')
        app.config['RATELIMIT_ENABLED'] = False
        app.config['TESTING'] = True
    else:
        app.config.from_object('config.DevelopmentConfig')
    # Bigger bodies are refused with 413 before any handler parses them.
    app.config['MAX_CONTENT_LENGTH'] = int(os.environ.get('MAX_REQUEST_BYTES', 5 * 1024 * 1024))


def _init_rate_limits(app) -> None:
    try:
        init_rate_limiter(app)
    except Exception as e:
        # Without rate limits a deployed app is open to brute force and cost abuse: refuse
        # to start rather than log and carry on (init_rate_limiter's fail-fast was swallowed).
        if app_env() == 'production':
            raise
        logger.warning(f"Rate limiting initialization failed: {e}")


def __getattr__(name):
    # `from run_production import app` (scripts, the background service) builds the app on first
    # use. Building it at import time made every process that only imported create_app -- gunicorn
    # via wsgi.py, the RQ worker -- construct the whole app twice.
    if name == 'app':
        global app
        app = create_app()
        return app
    raise AttributeError(name)


if __name__ == "__main__":
    app = create_app()
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    logger.info("Starting Fuze Server...", extra={"port": port, "debug": debug_mode})
    app.run(host='127.0.0.1', port=port, debug=debug_mode)
