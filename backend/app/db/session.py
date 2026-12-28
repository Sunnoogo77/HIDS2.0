"""Accès à la base.

Toutes les écritures passent par `write_tx()` : une seule à la fois, ouverte par
BEGIN IMMEDIATE. C'est ce qui permet de chaîner les événements sans trou et
d'enregistrer un changement et son événement dans la même transaction.
"""
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

url = make_url(settings.DATABASE_URL)
if url.get_backend_name() != "sqlite":
    raise RuntimeError("Seul SQLite est pris en charge pour DATABASE_URL.")
if url.database and url.database != ":memory:":
    Path(url.database).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})


@event.listens_for(engine, "connect")
def _configure(dbapi_connection, _record):
    # SQLAlchemy gère lui-même les BEGIN (voir _begin).
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    # Une trace d'audit ne doit pas disparaître sur une coupure de courant.
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


@event.listens_for(engine, "begin")
def _begin(conn):
    immediate = conn.get_execution_options().get("hids_write", False)
    conn.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
_write_lock = threading.Lock()


@contextmanager
def read_tx() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


@contextmanager
def write_tx() -> Iterator[Session]:
    """Transaction d'écriture : tout est validé à la sortie, ou rien ne l'est.

    Les fonctions ajoutées à `db.info["after_commit"]` ne sont appelées qu'une
    fois la transaction validée, dans l'ordre.
    """
    with _write_lock, SessionLocal() as db:
        db.connection(execution_options={"hids_write": True})
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        for callback in db.info.pop("after_commit", []):
            callback()
