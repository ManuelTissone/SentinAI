"""Tests del vector store — Indexing + Retrieval Agents (Fase 5).

Cubren: indexar un incidente y encontrarlo por similitud, aislamiento
multi-tenant, vector store vacío (primera corrida), idempotencia del
indexado y que se respete el N configurado.

Cada test corre contra un vector store de Chroma y una base SQLite
descartables en `tmp_path`, así que nunca tocan `chroma_store/` ni
`incidents.db` reales. Usan la función de embeddings real de Chroma (local,
sin red después de la primera descarga del modelo) — no se mockea, porque acá
lo que se está probando es justamente que la búsqueda por similitud funciona.
"""

from datetime import datetime, timezone

import pytest

from incident_storage import init_db, save_incident
from models import CheckEvent, Incident
from vector_store import find_similar_incidents, index_incident


# --- Helpers -----------------------------------------------------------------

def make_check_event(
    api_name: str = "DolarApi",
    status_code: int = 503,
    error_message: str = "503 Service Unavailable",
    failed_checks: list[str] | None = None,
) -> CheckEvent:
    return CheckEvent(
        api_name=api_name,
        api_url="https://dolarapi.com/v1/dolares",
        checked_at=datetime.now(timezone.utc),
        is_up=False,
        status_code=status_code,
        latency_ms=1234.5,
        failed_checks=failed_checks or ["status"],
        error_message=error_message,
    )


def make_incident(
    project_id: str = "dolarapi-prod",
    api_name: str = "DolarApi",
    status_code: int = 503,
    error_message: str = "503 Service Unavailable",
    diagnosis: str = "El servicio upstream estaba caído por mantenimiento.",
) -> Incident:
    return Incident(
        project_id=project_id,
        check_event=make_check_event(api_name, status_code, error_message),
        diagnosis=diagnosis,
    )


@pytest.fixture
def store_paths(tmp_path):
    """Rutas descartables: una base SQLite (con schema creado) y una carpeta
    de Chroma, ambas bajo tmp_path."""
    db_path = tmp_path / "incidents_test.db"
    init_db(db_path)
    vector_store_path = tmp_path / "chroma_test"
    return db_path, vector_store_path


# --- Indexar y encontrar por similitud ---------------------------------------

def test_index_y_find_similar_incident_round_trip(store_paths):
    db_path, vector_store_path = store_paths
    guardado = save_incident(make_incident(), db_path=db_path)

    index_incident(guardado, vector_store_path=vector_store_path)

    nuevo_evento = make_check_event(api_name="DolarApi", error_message="503 Service Unavailable")
    similares = find_similar_incidents(
        nuevo_evento,
        "dolarapi-prod",
        vector_store_path=vector_store_path,
        incident_db_path=db_path,
    )

    assert len(similares) == 1
    assert similares[0].id == guardado.id
    assert similares[0].diagnosis == guardado.diagnosis  # el contexto llega con diagnóstico


def test_index_incident_sin_id_levanta_error(store_paths):
    _, vector_store_path = store_paths
    sin_guardar = make_incident()  # nunca pasó por save_incident, id=None

    with pytest.raises(ValueError):
        index_incident(sin_guardar, vector_store_path=vector_store_path)


def test_index_incident_es_idempotente(store_paths):
    """Indexar el mismo Incident dos veces no lo duplica (usa upsert)."""
    db_path, vector_store_path = store_paths
    guardado = save_incident(make_incident(), db_path=db_path)

    index_incident(guardado, vector_store_path=vector_store_path)
    index_incident(guardado, vector_store_path=vector_store_path)

    similares = find_similar_incidents(
        make_check_event(),
        "dolarapi-prod",
        n=10,
        vector_store_path=vector_store_path,
        incident_db_path=db_path,
    )
    assert len(similares) == 1


# --- Aislamiento multi-tenant --------------------------------------------

def test_find_similar_incidents_filtra_por_project_id(store_paths):
    db_path, vector_store_path = store_paths
    propio = save_incident(make_incident(project_id="dolarapi-prod"), db_path=db_path)
    ajeno = save_incident(make_incident(project_id="bcra-prod"), db_path=db_path)
    index_incident(propio, vector_store_path=vector_store_path)
    index_incident(ajeno, vector_store_path=vector_store_path)

    similares = find_similar_incidents(
        make_check_event(),
        "dolarapi-prod",
        vector_store_path=vector_store_path,
        incident_db_path=db_path,
    )

    assert [i.id for i in similares] == [propio.id]


# --- Vector store vacío (primera corrida, sin historial) --------------------

def test_find_similar_incidents_con_store_vacio_devuelve_lista_vacia(store_paths):
    db_path, vector_store_path = store_paths

    similares = find_similar_incidents(
        make_check_event(),
        "dolarapi-prod",
        vector_store_path=vector_store_path,
        incident_db_path=db_path,
    )

    assert similares == []


# --- N configurable -----------------------------------------------------

def test_find_similar_incidents_respeta_n(store_paths):
    db_path, vector_store_path = store_paths
    for i in range(5):
        incidente = save_incident(make_incident(api_name=f"Api{i}"), db_path=db_path)
        index_incident(incidente, vector_store_path=vector_store_path)

    similares = find_similar_incidents(
        make_check_event(),
        "dolarapi-prod",
        n=2,
        vector_store_path=vector_store_path,
        incident_db_path=db_path,
    )

    assert len(similares) == 2
