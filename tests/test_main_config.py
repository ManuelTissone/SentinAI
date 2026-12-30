from datetime import datetime, timezone
from pathlib import Path

import pytest

import main
from models import APIConfig, CheckEvent, Incident
from targets import load_targets

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- El targets.yaml versionado en el repo es la migración de main.py -------

def test_targets_yaml_del_repo_tiene_los_targets_configurados():
    targets = load_targets(REPO_ROOT / "targets.yaml")
    nombres = [t.name for t in targets]

    assert nombres == ["CoinGecko", "DolarApi", "BCRA", "Georef", "Fake Error"]
    coingecko = targets[0]
    assert str(coingecko.url) == "https://api.coingecko.com/api/v3/ping"
    fake_error = targets[-1]
    assert str(fake_error.url) == "https://httpstat.us/500"
    assert fake_error.expected_status == 200


# --- run_sentinel() consume el Ingestion Agent a través de su contrato -----

@pytest.mark.asyncio
async def test_run_sentinel_consume_el_ingestion_agent(monkeypatch):
    """main.py delega en ingest_all() y solo lee CheckEvent; no conoce httpx
    ni el fan-out con asyncio."""
    llamados = {}

    fake_targets = [
        APIConfig(name="Uno", url="https://uno.example.com"),
        APIConfig(name="Dos", url="https://dos.example.com"),
    ]

    def fake_load_targets():
        llamados["load"] = True
        return fake_targets

    async def fake_ingest_all(targets):
        llamados["ingested"] = [t.name for t in targets]
        return [
            CheckEvent(
                api_name=t.name,
                api_url=str(t.url),
                checked_at=datetime.now(timezone.utc),
                is_up=True,
                latency_ms=1.0,
            )
            for t in targets
        ]

    async def fail_if_called(*_args, **_kwargs):
        raise AssertionError("analyze_failure no debería llamarse si todo está OK")

    def fail_if_called_save(*_args, **_kwargs):
        raise AssertionError("save_incident no debería llamarse si todo está OK")

    def fail_if_called_retrieval(*_args, **_kwargs):
        raise AssertionError("find_similar_incidents no debería llamarse si todo está OK")

    def fail_if_called_indexing(*_args, **_kwargs):
        raise AssertionError("index_incident no debería llamarse si todo está OK")

    monkeypatch.setattr(main, "load_targets", fake_load_targets)
    monkeypatch.setattr(main, "ingest_all", fake_ingest_all)
    monkeypatch.setattr(main, "analyze_failure", fail_if_called)
    monkeypatch.setattr(main, "init_db", lambda: llamados.setdefault("init_db", True))
    monkeypatch.setattr(main, "save_incident", fail_if_called_save)
    monkeypatch.setattr(main, "find_similar_incidents", fail_if_called_retrieval)
    monkeypatch.setattr(main, "index_incident", fail_if_called_indexing)

    await main.run_sentinel()

    assert llamados.get("load") is True
    assert llamados["ingested"] == ["Uno", "Dos"]
    assert llamados.get("init_db") is True


# --- Un fallo se diagnostica y se persiste como Incident (Fase 3) ----------

@pytest.mark.asyncio
async def test_run_sentinel_persiste_un_incident_por_cada_fallo(monkeypatch):
    fake_targets = [APIConfig(name="Caído", url="https://caido.example.com")]
    fallo = CheckEvent(
        api_name="Caído",
        api_url="https://caido.example.com",
        checked_at=datetime.now(timezone.utc),
        is_up=False,
        status_code=500,
        latency_ms=10.0,
        failed_checks=["status"],
        error_message="500 Internal Server Error",
    )
    guardados = []

    async def fake_ingest_all(targets):
        return [fallo]

    async def fake_analyze_failure(event, context=None):
        return "diagnóstico de prueba"

    def fake_save_incident(incident):
        guardados.append(incident)
        return incident.model_copy(update={"id": 1})

    monkeypatch.setattr(main, "load_targets", lambda: fake_targets)
    monkeypatch.setattr(main, "ingest_all", fake_ingest_all)
    monkeypatch.setattr(main, "analyze_failure", fake_analyze_failure)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "save_incident", fake_save_incident)
    monkeypatch.setattr(main, "find_similar_incidents", lambda event, project_id: [])
    monkeypatch.setattr(main, "index_incident", lambda incident: None)

    await main.run_sentinel()

    assert len(guardados) == 1
    incident = guardados[0]
    assert isinstance(incident, Incident)
    assert incident.check_event == fallo
    assert incident.diagnosis == "diagnóstico de prueba"
    assert incident.project_id  # viene de las settings, no hardcodeado acá


# --- El Retrieval Agent alimenta a analyze_failure, el Indexing Agent indexa
# lo que quedó persistido (Fase 5) --------------------------------------------

@pytest.mark.asyncio
async def test_run_sentinel_cablea_retrieval_e_indexing(monkeypatch):
    """El contexto que trae find_similar_incidents llega a analyze_failure, y
    el Incident ya persistido (con id) es el que se indexa después."""
    fake_targets = [APIConfig(name="Caído", url="https://caido.example.com")]
    fallo = CheckEvent(
        api_name="Caído",
        api_url="https://caido.example.com",
        checked_at=datetime.now(timezone.utc),
        is_up=False,
        status_code=500,
        latency_ms=10.0,
        failed_checks=["status"],
        error_message="500 Internal Server Error",
    )
    incidente_pasado = Incident(
        id=7,
        project_id="default",
        check_event=fallo,
        diagnosis="Ya pasó antes.",
    )
    llamados = {}

    async def fake_ingest_all(targets):
        return [fallo]

    def fake_find_similar_incidents(event, project_id):
        llamados["retrieval"] = (event, project_id)
        return [incidente_pasado]

    async def fake_analyze_failure(event, context=None):
        llamados["contexto_recibido"] = context
        return "diagnóstico de prueba"

    def fake_save_incident(incident):
        return incident.model_copy(update={"id": 99})

    def fake_index_incident(incident):
        llamados["indexado"] = incident

    monkeypatch.setattr(main, "load_targets", lambda: fake_targets)
    monkeypatch.setattr(main, "ingest_all", fake_ingest_all)
    monkeypatch.setattr(main, "find_similar_incidents", fake_find_similar_incidents)
    monkeypatch.setattr(main, "analyze_failure", fake_analyze_failure)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "save_incident", fake_save_incident)
    monkeypatch.setattr(main, "index_incident", fake_index_incident)

    await main.run_sentinel()

    assert llamados["retrieval"] == (fallo, "default")
    assert llamados["contexto_recibido"] == [incidente_pasado]
    # se indexa el incidente YA persistido (con id), no el que se arma antes de guardar
    assert llamados["indexado"].id == 99
