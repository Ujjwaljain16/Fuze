#!/usr/bin/env python3
"""Fetches and indexes saved pages (services/page_queue.py). Run by supervisord, which starts it again when it exits."""
import os
import signal
import sys
import threading

backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from core.logging_config import get_logger  # noqa: E402

logger = get_logger(__name__)


def main() -> None:
    os.environ.setdefault('FUZE_PROCESS_ROLE', 'worker')  # the small database pool, set before the config is read
    from core.sentry_setup import init_sentry
    init_sentry(component='page-worker')

    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())

    from run_production import create_app
    app = create_app()

    import torch
    torch.set_num_threads(1)  # the host's two processors are shared with the web workers
    from utils.embedding_utils import get_embedding_model
    get_embedding_model()

    from services.page_queue import run
    logger.info("page_worker_listening")
    logger.info("page_worker_exiting", extra={"processed": run(app, stop)})


if __name__ == '__main__':
    main()
