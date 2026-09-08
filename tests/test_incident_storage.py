"""Tests del storage de incidentes (Fase 3).

Cubren: creación del schema, guardar/recuperar un Incident, filtrado por
proyecto (aislamiento multi-tenant) y manejo de datos inválidos.

Cada test corre contra una base SQLite descartable en `tmp_path`, así que
nunca tocan el `incidents.db` real.
"""

import sqlite3
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from incident_storage import (
    IncidentStorageError,
    get_incident,
    init_db,
    list_incidents,
    save_incident,
)
from models import CheckEvent, Incident


# --- Helpers ---------------------------------------------------------------

def make_check_event(api_name: str = "DolarApi") -> CheckEvent:
    """Un CheckEvent de fallo, como el que produce el Ingestion Agent (Fase 2)."""
    return CheckEvent(
        api_name=api_name,
        api_url="https://dolarapi.com/v1/dolares",
        checked_at=datetime.now(timezone.utc),
        is_up=False,
        status_code=503,
        latency_ms=1234.5,
        failed_checks=["status"],
        error_message="503 Service Unavailable",
        response_snippet='{"error": "unavailable"}',
    )


def make_incident(
    project_id: str = "dolarapi-prod", api_name: str = "DolarApi"
) -> Incident:
    return Incident(project_id=project_id, check_event=make_check_event(api_name))


@pytest.fixture
def db_path(tmp_path):
    """Ruta a una base SQLite descartable, con el schema ya creado."""
    path = tmp_path / "incidents_test.db"
    init_db(path)
    return path


# --- Creación del schema -------------------------------------------------

def test_init_db_crea_la_tabla_incidents(tmp_path):
    path = tmp_path / "incidents.db"
    init_db(path)

    with sqlite3.connect(path) as conn:
        tablas = {
            fila[0]
            for fila in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert "incidents" in tablas


def test_init_db_es_idempotente(tmp_path):
    """Llamar init_db dos veces sobre la misma base no falla ni borra datos."""
    path = tmp_path / "incidents.db"
    init_db(path)
    guardado = save_incident(make_incident(), db_path=path)

    init_db(path)  # segunda vez

    assert get_incident(guardado.id, db_path=path) is not None


# --- Guardar y recuperar -----------------------------------------------

def test_save_incident_asigna_id_y_no_muta_la_entrada(db_path):
    incident = make_incident()
    assert incident.id is None

    guardado = save_incident(incident, db_path=db_path)

    assert isinstance(guardado.id, int)
    assert incident.id is None  # la instancia original no se toca


def test_save_y_get_incident_round_trip(db_path):
    """Un Incident guardado se recupera igual, con el CheckEvent embebido intacto."""
    original = make_incident()
    guardado = save_incident(original, db_path=db_path)

    recuperado = get_incident(guardado.id, db_path=db_path)

    assert recuperado is not None
    assert recuperado.id == guardado.id
    assert recuperado.project_id == "dolarapi-prod"
    assert recuperado.diagnosis is None  # se llena recién en la Fase 4
    assert recuperado.created_at == guardado.created_at

    # el CheckEvent sobrevive la serialización a JSON y de vuelta
    assert recuperado.check_event.api_name == "DolarApi"
    assert recuperado.check_event.status_code == 503
    assert recuperado.check_event.failed_checks == ["status"]
    assert recuperado.check_event.checked_at == original.check_event.checked_at


def test_get_incident_inexistente_devuelve_none(db_path):
    assert get_incident(9999, db_path=db_path) is None


# --- Listado y filtro por proyecto (multi-tenant) --------------------

def test_list_incidents_filtra_por_proyecto(db_path):
    save_incident(make_incident(project_id="dolarapi-prod"), db_path=db_path)
    save_incident(make_incident(project_id="dolarapi-prod"), db_path=db_path)
    save_incident(make_incident(project_id="bcra-prod"), db_path=db_path)

    solo_dolar = list_incidents(project_id="dolarapi-prod", db_path=db_path)
    solo_bcra = list_incidents(project_id="bcra-prod", db_path=db_path)
    todos = list_incidents(db_path=db_path)

    assert len(solo_dolar) == 2
    assert {i.project_id for i in solo_dolar} == {"dolarapi-prod"}
    assert len(solo_bcra) == 1
    assert len(todos) == 3


def test_list_incidents_proyecto_sin_incidentes_devuelve_lista_vacia(db_path):
    save_incident(make_incident(project_id="dolarapi-prod"), db_path=db_path)

    assert list_incidents(project_id="proyecto-inexistente", db_path=db_path) == []


def test_list_incidents_sin_datos_devuelve_lista_vacia(db_path):
    assert list_incidents(db_path=db_path) == []


def test_list_incidents_ordena_del_mas_nuevo_al_mas_viejo(db_path):
    primero = save_incident(make_incident(api_name="Primero"), db_path=db_path)
    segundo = save_incident(make_incident(api_name="Segundo"), db_path=db_path)

    listado = list_incidents(db_path=db_path)

    assert [i.id for i in listado] == [segundo.id, primero.id]


# --- Manejo de datos inválidos ---------------------------------------

def test_incident_rechaza_project_id_vacio():
    """project_id vacío no pasa la validación del modelo (Field min_length=1)."""
    with pytest.raises(ValidationError):
        Incident(project_id="", check_event=make_check_event())


def test_incident_rechaza_sin_project_id():
    with pytest.raises(ValidationError):
        Incident(check_event=make_check_event())


def test_save_incident_rechaza_algo_que_no_es_incident(db_path):
    with pytest.raises(IncidentStorageError):
        save_incident({"project_id": "dolarapi-prod"}, db_path=db_path)


def test_get_incident_con_fila_corrupta_en_la_base(db_path):
    """Una fila con check_event que no es JSON válido -> IncidentStorageError,
    no un ValidationError de Pydantic sin contexto."""
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO incidents (project_id, created_at, diagnosis, check_event) "
            "VALUES (?, ?, ?, ?)",
            ("roto", datetime.now(timezone.utc).isoformat(), None, "{ no es json"),
        )
        conn.commit()

    with pytest.raises(IncidentStorageError):
        list_incidents(db_path=db_path)
