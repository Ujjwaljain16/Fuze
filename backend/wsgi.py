#!/usr/bin/env python3
"""
Production WSGI Entry Point for Fuze
Optimized for production deployment with Gunicorn
"""

import os
import sys
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Import the Flask app
# Use absolute import for compatibility with gunicorn
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from backend.run_production import create_app

# Importing it takes seconds: do that while starting, not during someone's first search.
import sentence_transformers  # noqa: F401

# Create the application instance
# This is called when Gunicorn imports this module
app = create_app()

# Log that app is ready (for debugging)
from core.app_env import is_production
if is_production():
    import logging
    logger = logging.getLogger(__name__)
    logger.info("WSGI app created and ready for Gunicorn")

if __name__ == "__main__":
    # This is for development only
    # In production, use: gunicorn backend.wsgi:app (from the repository root)
    port = int(os.environ.get("PORT", 5000))
    app.run(host='127.0.0.1', port=port, debug=False)
