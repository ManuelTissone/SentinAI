"""Incident storage — persistencia de incidentes en SQLite.

Módulo aislado. Guarda, busca y lista `Incident` (definido en `models.py`).
En esta fase nada del resto del sistema lo importa: el cableado al pipeline
(`main.py`) es una tarea posterior.

Decisiones de diseño:

- **`sqlite3` de la stdlib, sin ORM.** El alcance es chico (guardar, buscar por
  ID, listar con filtro por proyecto). El SQL a la vista se lee mejor que una
  capa de mapeo, y el público de este código es un QA en transición a dev.

- **El límite para migrar a Postgres es la API de este módulo**
  (`init_db`, `save_incident`, `get_incident`, `list_incidents`), no el driver.
  Los llamadores nunca ven SQL. Los timestamps se guardan como texto ISO-8601
  UTC y el `CheckEvent` como JSON: ambos formatos son portables tal cual.

- **La ruta del archivo sale de `Settings.incident_db_path`** (mismo patrón
  pydantic-settings que `config.py`), pero cada función acepta `db_path` para
  poder testear contra una base descartable, igual que `load_targets(path=...)`.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Union

from loguru import logger
from pydantic import ValidationError

from config import get_settings
from models import CheckEvent, Incident

# Una ruta de archivo, como str o Path.
DbPath = Union[str, Path]


class IncidentStorageError(Exception):
    """No se pudo completar una operación de storage de incidentes."""


# --- Esquema -----------------------------------------------------------------

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS incidents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL,
    created_at  TEXT NOT NULL,        -- ISO-8601 UTC
    diagnosis   TEXT,                 -- NULL hasta la Fase 4
    check_event TEXT NOT NULL         -- JSON del CheckEvent que originó el incidente
)
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_incidents_project_id ON incidents (project_id)
"""


# --- Conexión --------------------------------------------------------------

def _resolve_db_path(db_path: Optional[DbPath]) -> str:
    """Devuelve la ruta a usar: la explícita si vino, si no la de las settings."""
    if db_path is not None:
        return str(db_path)
    return get_settings().incident_db_path


@contextmanager
def _connect(db_path: Optional[DbPath]) -> Iterator[sqlite3.Connection]:
    """Abre una conexión, commitea si todo salió bien y siempre la cierra.

    Las filas se devuelven como `sqlite3.Row`, accesibles por nombre de columna.
    """
    conn = sqlite3.connect(_resolve_db_path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# --- Mapeo fila <-> modelo -------------------------------------------------

def _row_to_incident(row: sqlite3.Row) -> Incident:
    """Reconstruye un `Incident` a partir de una fila de la tabla `incidents`.

    Si la fila tiene datos corruptos (p. ej. un `check_event` que no es JSON
    válido), se levanta `IncidentStorageError` con el id de la fila, en vez de
    dejar escapar un `ValidationError` de Pydantic sin contexto.
    """
    try:
        return Incident(
            id=row["id"],
            project_id=row["project_id"],
            created_at=row["created_at"],
            diagnosis=row["diagnosis"],
            check_event=CheckEvent.model_validate_json(row["check_event"]),
        )
    except ValidationError as e:
        raise IncidentStorageError(
            f"La fila id={row['id']} no se pudo reconstruir como Incident "
            f"(datos corruptos en la base): {e}"
        ) from e


# --- API pública --------------------------------------------------------------

def init_db(db_path: Optional[DbPath] = None) -> None:
    """Crea la tabla `incidents` y su índice si no existen. Es idempotente."""
    with _connect(db_path) as conn:
        conn.execute(_CREATE_TABLE)
        conn.execute(_CREATE_INDEX)
    logger.info(f"Storage de incidentes listo en '{_resolve_db_path(db_path)}'.")


def save_incident(incident: Incident, db_path: Optional[DbPath] = None) -> Incident:
    """Guarda un incidente y devuelve una copia con el `id` asignado por la base.

    El `incident` de entrada no se modifica. Cualquier `id` que traiga se
    ignora: lo asigna SQLite.
    """
    if not isinstance(incident, Incident):
        raise IncidentStorageError(
            f"save_incident espera un Incident, recibió {type(incident).__name__}."
        )

    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO incidents (project_id, created_at, diagnosis, check_event)
            VALUES (:project_id, :created_at, :diagnosis, :check_event)
            """,
            {
                "project_id": incident.project_id,
                "created_at": incident.created_at.isoformat(),
                "diagnosis": incident.diagnosis,
                "check_event": incident.check_event.model_dump_json(),
            },
        )
        new_id = cursor.lastrowid

    logger.info(
        f"Incidente guardado (id={new_id}, project_id={incident.project_id!r})."
    )
    return incident.model_copy(update={"id": new_id})


def get_incident(
    incident_id: int, db_path: Optional[DbPath] = None
) -> Optional[Incident]:
    """Busca un incidente por ID. Devuelve `None` si no existe."""
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM incidents WHERE id = ?", (incident_id,)
        ).fetchone()

    return _row_to_incident(row) if row is not None else None


def list_incidents(
    project_id: Optional[str] = None, db_path: Optional[DbPath] = None
) -> list[Incident]:
    """Lista incidentes, del más nuevo al más viejo (por id descendente).

    Si se pasa `project_id`, devuelve sólo los de ese proyecto — este es el
    aislamiento multi-tenant. Sin filtro, devuelve todos.
    """
    query = "SELECT * FROM incidents"
    params: tuple = ()
    if project_id is not None:
        query += " WHERE project_id = ?"
        params = (project_id,)
    query += " ORDER BY id DESC"

    with _connect(db_path) as conn:
        rows = conn.execute(query, params).fetchall()

    return [_row_to_incident(row) for row in rows]
