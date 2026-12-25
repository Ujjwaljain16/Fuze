"""Connecting the app to its database."""
import os

from sqlalchemy import event

from core import server_timing
from core.logging_config import get_logger
from models import db
from utils.db_pool import install_idle_ping
from utils.unified_config import get_config

logger = get_logger(__name__)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def init_database(app) -> None:
    db_url = app.config.get('SQLALCHEMY_DATABASE_URI', os.environ.get('DATABASE_URL', ''))
    if db_url and 'sqlite' in db_url:
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
            'pool_pre_ping': True,
        }
    else:
        # One source of truth for pool sizes, TLS, keepalives and timeouts (DB_* environment vars).
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = get_config().get_flask_config()['SQLALCHEMY_ENGINE_OPTIONS']

    db.init_app(app)
    with app.app_context():
        server_timing.install(app, db.engine)  # X-Server-Timing: 1 on a request returns where its time went
        if db.engine.dialect.name == 'postgresql':
            statement_timeout_ms = get_config().database.statement_timeout_ms

            if get_config().database.pool_pre_ping:
                install_idle_ping(db.engine, get_config().database.ping_idle_seconds)

            @event.listens_for(db.engine, 'connect')
            def _limit_statement_time(dbapi_connection, record):
                # Set per connection, not as a startup option, so it also works through Supabase's
                # pooler. Migrations use their own engine and lift the limit.
                # The same round trip reads the HNSW settings this connection received (migration 0015
                # makes them database defaults) so searches know whether they must send them (hybrid_search).
                with dbapi_connection.cursor() as cursor:
                    cursor.execute(
                        f"SET statement_timeout = {int(statement_timeout_ms)}; "
                        "SELECT current_setting('hnsw.iterative_scan', true), current_setting('hnsw.ef_search', true)")
                    scan, ef = cursor.fetchone()
                dbapi_connection.commit()
                try:
                    record.info['ann_defaults'] = (scan, int(ef)) if scan and ef else None
                except (TypeError, ValueError):
                    record.info['ann_defaults'] = None

    # NOTE: migrations are applied exactly once by start.sh ("alembic upgrade head")
    # before supervisord launches gunicorn + the RQ workers. create_app() runs in
    # all three of those processes (each RQ worker also calls create_app()), so
    # auto-migrating here would run "alembic upgrade head" 3+ times concurrently
    # against the same database on every boot -- a real race (alembic_version
    # lock contention / duplicate-DDL errors), not just wasted startup time.
    # If this app is run standalone outside start.sh (e.g. local `flask run`),
    # apply migrations manually first: `alembic upgrade head`.
    if os.environ.get('AUTO_MIGRATE_ON_BOOT', '').lower() == 'true':
        with app.app_context():
            try:
                from alembic.config import Config
                from alembic import command
                alembic_ini_path = os.path.abspath(os.path.join(BACKEND_DIR, '..', 'alembic.ini'))
                if not os.path.exists(alembic_ini_path):
                    alembic_ini_path = os.path.abspath(os.path.join(BACKEND_DIR, 'alembic.ini'))
                if os.path.exists(alembic_ini_path):
                    alembic_cfg = Config(alembic_ini_path)
                    command.upgrade(alembic_cfg, "head")
                    logger.info("alembic_auto_migration_completed_successfully")
                else:
                    logger.error("alembic_ini_not_found_schema_not_migrated")
            except Exception as mig_err:
                logger.warning(f"auto_migration_warning: {mig_err}")
