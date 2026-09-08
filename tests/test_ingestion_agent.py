from datetime import datetime, timezone

import httpx
import pytest

import ingestion_agent
from ingestion_agent import MAX_RESPONSE_SNIPPET_CHARS, ingest, ingest_all
from models import APIConfig, CheckEvent, TargetChecks

# La URL que Pydantic guarda a partir de "https://example.com" queda
# normalizada con la barra final. respx compara contra esa forma.
TARGET_URL = "https://example.com/"


# --- Éxito / fallo básico (status code) -----------------------------------

@pytest.mark.asyncio
async def test_target_up(respx_mock):
    """Un target que responde 200 debe marcarse como activo."""
    target = APIConfig(name="Test OK", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200))

    event = await ingest(target)

    assert event.is_up is True
    assert event.status_code == 200
    assert event.error_message is None
    assert event.failed_checks == []


@pytest.mark.asyncio
async def test_target_down(respx_mock):
    """Un target que responde 500 debe marcarse como caído."""
    target = APIConfig(name="Test Fail", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(500))

    event = await ingest(target)

    assert event.is_up is False
    assert event.status_code == 500
    assert event.failed_checks == ["status"]


@pytest.mark.asyncio
async def test_target_connection_error(respx_mock):
    """Un fallo de red se refleja en el evento, no como excepción que escapa."""
    target = APIConfig(name="Test Timeout", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(side_effect=httpx.ConnectError("Connection refused"))

    event = await ingest(target)

    assert event.is_up is False
    assert event.error_message == "Connection refused"
    assert event.failed_checks == ["request"]
    assert event.status_code is None
    assert event.response_snippet is None


def test_check_event_model():
    """CheckEvent debe construirse correctamente con los campos requeridos."""
    event = CheckEvent(
        api_name="Test",
        api_url=TARGET_URL,
        checked_at=datetime.now(timezone.utc),
        is_up=True,
        status_code=200,
        latency_ms=123.45,
    )
    assert event.api_name == "Test"
    assert event.latency_ms == 123.45
    assert event.failed_checks == []
    assert event.response_snippet is None


# --- Chequeo de latencia (max_latency_ms) --------------------------------

@pytest.mark.asyncio
async def test_target_down_por_latencia(respx_mock, monkeypatch):
    """Si la latencia supera max_latency_ms, el chequeo 'latency' falla."""
    target = APIConfig(name="Lenta", url="https://example.com", max_latency_ms=1000)
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200))

    # Primer llamado (start_time) -> 0.0; cualquier llamado posterior -> 2.0.
    # Robusto ante llamados internos de httpx: latencia = 2 s = 2000 ms > 1000 ms.
    llamada = {"n": 0}

    def fake_perf_counter():
        llamada["n"] += 1
        return 0.0 if llamada["n"] == 1 else 2.0

    monkeypatch.setattr(ingestion_agent.time, "perf_counter", fake_perf_counter)

    event = await ingest(target)

    assert event.is_up is False
    assert event.failed_checks == ["latency"]
    assert event.status_code == 200


# --- Chequeo de shape (required_keys) -----------------------------------

@pytest.mark.asyncio
async def test_target_up_con_required_keys_presentes(respx_mock):
    """Si el JSON de respuesta tiene todas las required_keys, el target está OK."""
    target = APIConfig(
        name="Con shape",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, json={"gecko_says": "(V3) To the Moon!"})
    )

    event = await ingest(target)

    assert event.is_up is True
    assert event.failed_checks == []


@pytest.mark.asyncio
async def test_target_down_por_required_keys_faltantes(respx_mock):
    """Si falta una required_key, el chequeo 'required_keys' falla con mensaje."""
    target = APIConfig(
        name="Sin clave",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, json={"otra_cosa": 1})
    )

    event = await ingest(target)

    assert event.is_up is False
    assert event.failed_checks == ["required_keys"]
    assert "gecko_says" in event.error_message


@pytest.mark.asyncio
async def test_target_down_si_body_no_es_json_con_required_keys(respx_mock):
    """Un body no-JSON con required_keys activas NO se traga en el catch genérico:
    se refleja en failed_checks y en error_message."""
    target = APIConfig(
        name="No JSON",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, text="esto no es json")
    )

    event = await ingest(target)

    assert event.is_up is False
    assert event.failed_checks == ["required_keys"]
    assert "no es JSON válido" in event.error_message


@pytest.mark.asyncio
async def test_body_no_json_sin_required_keys_no_falla(respx_mock):
    """Si required_keys está vacío, no se intenta parsear JSON: body de texto es OK."""
    target = APIConfig(name="Texto plano", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200, text="pong"))

    event = await ingest(target)

    assert event.is_up is True
    assert event.failed_checks == []


# --- Campos nuevos del evento normalizado (pensados para el storage de Fase 3) ---

@pytest.mark.asyncio
async def test_evento_trae_metadata_para_storage(respx_mock):
    """El evento incluye api_url, un checked_at UTC reciente y el body crudo."""
    target = APIConfig(name="Meta", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200, text="pong"))

    antes = datetime.now(timezone.utc)
    event = await ingest(target)
    despues = datetime.now(timezone.utc)

    assert event.api_url == TARGET_URL
    assert event.checked_at.tzinfo is not None
    assert antes <= event.checked_at <= despues
    assert event.response_snippet == "pong"


@pytest.mark.asyncio
async def test_response_snippet_se_trunca_al_maximo(respx_mock):
    """Un body grande se recorta a MAX_RESPONSE_SNIPPET_CHARS."""
    target = APIConfig(name="Body largo", url="https://example.com")
    body = "x" * (MAX_RESPONSE_SNIPPET_CHARS + 500)
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200, text=body))

    event = await ingest(target)

    assert len(event.response_snippet) == MAX_RESPONSE_SNIPPET_CHARS


# --- ingest_all: fan-out en paralelo sin que un fallo rompa el lote -----

@pytest.mark.asyncio
async def test_ingest_all_preserva_orden_y_un_evento_por_target(respx_mock):
    respx_mock.get("https://a.example.com/").mock(return_value=httpx.Response(200))
    respx_mock.get("https://b.example.com/").mock(side_effect=httpx.ConnectError("down"))
    respx_mock.get("https://c.example.com/").mock(return_value=httpx.Response(500))

    targets = [
        APIConfig(name="A", url="https://a.example.com"),
        APIConfig(name="B", url="https://b.example.com"),
        APIConfig(name="C", url="https://c.example.com"),
    ]

    events = await ingest_all(targets)

    assert [e.api_name for e in events] == ["A", "B", "C"]
    assert [e.is_up for e in events] == [True, False, False]
    # el target que tira ConnectError no interrumpe el lote
    assert events[1].failed_checks == ["request"]


@pytest.mark.asyncio
async def test_ingest_all_con_lista_vacia_devuelve_lista_vacia():
    assert await ingest_all([]) == []
