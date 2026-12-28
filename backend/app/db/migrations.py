"""Mise à niveau automatique du schéma, au démarrage.

Une base de la version 2.0 est complétée sur place : aucune donnée n'est
supprimée et ses empreintes deviennent la première référence conservée.
"""
import os
import secrets
import uuid

from sqlalchemy import MetaData, inspect, text
from sqlalchemy.schema import CreateTable

from app.core.logging import logger
from app.db import models
from app.db.base import Base
from app.db.session import engine, url, write_tx

TRIGGERS = (
    """CREATE TRIGGER IF NOT EXISTS baselines_no_update BEFORE UPDATE ON baselines
       BEGIN SELECT RAISE(ABORT, 'baselines are append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS baselines_no_delete BEFORE DELETE ON baselines
       BEGIN SELECT RAISE(ABORT, 'baselines are append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
       BEGIN SELECT RAISE(ABORT, 'events are append-only'); END""",
    # Seule la rétention, qui avance d'abord pruned_seq, peut retirer des lignes.
    """CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
       WHEN OLD.seq > (SELECT pruned_seq FROM engine_state WHERE id = 1)
       BEGIN SELECT RAISE(ABORT, 'events are append-only'); END""",
)


def _add_missing_columns(conn) -> None:
    existing = inspect(conn)
    for table in Base.metadata.sorted_tables:
        present = {c["name"] for c in existing.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            ddl = f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {column.type.compile(engine.dialect)}'
            if column.server_default is not None:
                ddl += f" NOT NULL DEFAULT '{column.server_default.arg}'"
            conn.execute(text(ddl))
            logger.info("Migration : colonne %s.%s ajoutée", table.name, column.name)


def _import_legacy_hashes(db) -> None:
    # Import tardif : baselines dépend des modèles et de la clé d'audit.
    from app.integrity import baselines

    for kind, model, column in (
        ("file", models.MonitoredFile, "baseline_hash"),
        ("folder", models.MonitoredFolder, "folder_hash"),
    ):
        present = {c["name"] for c in inspect(db.connection()).get_columns(model.__tablename__)}
        if column not in present:
            continue
        rows = db.execute(text(
            f"SELECT id, {column} FROM {model.__tablename__} "
            f"WHERE {column} IS NOT NULL AND reference_version = 0"
        )).all()
        for item_id, digest in rows:
            baselines.import_legacy(db, kind, db.get(model, item_id), digest)
        if rows:
            logger.info("Migration : %d empreinte(s) 2.0 conservée(s) (%s)", len(rows), kind)


def _allow_same_path_on_several_hosts(conn) -> None:
    """Jusqu'à la 2.1, un chemin était unique. SQLite impose de recopier la table."""
    for model in (models.MonitoredFile, models.MonitoredFolder):
        table = model.__table__
        unique = [i["column_names"] for i in inspect(conn).get_unique_constraints(table.name)]
        unique += [i["column_names"] for i in inspect(conn).get_indexes(table.name) if i["unique"]]
        if ["path"] not in unique:
            continue
        columns = ", ".join(f'"{c.name}"' for c in table.columns)
        copy = table.to_metadata(MetaData(), name=f"{table.name}_new")
        conn.execute(CreateTable(copy))
        conn.execute(text(f"INSERT INTO {copy.name} ({columns}) SELECT {columns} FROM {table.name}"))
        conn.execute(text(f"DROP TABLE {table.name}"))
        conn.execute(text(f"ALTER TABLE {copy.name} RENAME TO {table.name}"))
        logger.info("Migration : %s accepte plusieurs machines", table.name)


def _add_missing_indexes(conn) -> None:
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(conn, checkfirst=True)


def migrate() -> None:
    if url.database and os.path.exists(url.database):
        os.chmod(url.database, 0o640)  # une base 2.0 était lisible par tous
    Base.metadata.create_all(bind=engine)
    with write_tx() as db:
        conn = db.connection()
        _add_missing_columns(conn)
        for trigger in TRIGGERS:
            conn.execute(text(trigger))
        if db.get(models.EngineState, 1) is None:
            db.add(models.EngineState(id=1, host_id=str(uuid.uuid4())))
            db.flush()
        for user in db.query(models.User).filter(models.User.session_key == ""):
            user.session_key = secrets.token_hex(16)
        _import_legacy_hashes(db)
        db.flush()
        _allow_same_path_on_several_hosts(conn)
        _add_missing_indexes(conn)
