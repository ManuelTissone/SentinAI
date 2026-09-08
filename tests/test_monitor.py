import httpx
import pytest

import monitor
from models import APIConfig, MonitorResult, TargetChecks
from monitor import check_api

# La URL que Pydantic guarda a partir de "https://example.com" queda
# normalizada con la barra final. respx compara contra esa forma.
TARGET_URL = "https://example.com/"


@pytest.mark.asyncio
async def test_api_up(respx_mock):
    """Una API que responde 200 debe marcarse como activa."""
    api = APIConfig(name="Test OK", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200))

    result = await check_api(api)

    assert result.is_up is True
    assert result.status_code == 200
    assert result.error_message is None
    assert result.failed_checks == []


@pytest.mark.asyncio
async def test_api_down(respx_mock):
    """Una API que responde 500 debe marcarse como caída."""
    api = APIConfig(name="Test Fail", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(500))

    result = await check_api(api)

    assert result.is_up is False
    assert result.status_code == 500
    assert result.failed_checks == ["status"]


@pytest.mark.asyncio
async def test_api_connection_error(respx_mock):
    """Una API que no responde debe devolver error y marcarse como caída."""
    api = APIConfig(name="Test Timeout", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(side_effect=httpx.ConnectError("Connection refused"))

    result = await check_api(api)

    assert result.is_up is False
    assert result.error_message == "Connection refused"
    assert result.failed_checks == ["request"]


def test_monitor_result_model():
    """MonitorResult debe construirse correctamente con los campos requeridos."""
    result = MonitorResult(
        api_name="Test",
        is_up=True,
        status_code=200,
        latency_ms=123.45
    )
    assert result.api_name == "Test"
    assert result.latency_ms == 123.45
    assert result.failed_checks == []


# --- Chequeo de latencia (max_latency_ms, antes campo muerto) ---------------

@pytest.mark.asyncio
async def test_api_down_por_latencia(respx_mock, monkeypatch):
    """Si la latencia supera max_latency_ms, el chequeo 'latency' falla."""
    api = APIConfig(name="Lenta", url="https://example.com", max_latency_ms=1000)
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(200))

    # Primer llamado (start_time) -> 0.0; cualquier llamado posterior -> 2.0.
    # Robusto ante llamados internos de httpx: latencia = 2 s = 2000 ms > 1000 ms.
    llamada = {"n": 0}

    def fake_perf_counter():
        llamada["n"] += 1
        return 0.0 if llamada["n"] == 1 else 2.0

    monkeypatch.setattr(monitor.time, "perf_counter", fake_perf_counter)

    result = await check_api(api)

    assert result.is_up is False
    assert result.failed_checks == ["latency"]
    assert result.status_code == 200


# --- Chequeo de shape (required_keys) --------------------------------------

@pytest.mark.asyncio
async def test_api_up_con_required_keys_presentes(respx_mock):
    """Si el JSON de respuesta tiene todas las required_keys, la API está OK."""
    api = APIConfig(
        name="Con shape",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, json={"gecko_says": "(V3) To the Moon!"})
    )

    result = await check_api(api)

    assert result.is_up is True
    assert result.failed_checks == []


@pytest.mark.asyncio
async def test_api_down_por_required_keys_faltantes(respx_mock):
    """Si falta una required_key, el chequeo 'required_keys' falla con mensaje."""
    api = APIConfig(
        name="Sin clave",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, json={"otra_cosa": 1})
    )

    result = await check_api(api)

    assert result.is_up is False
    assert result.failed_checks == ["required_keys"]
    assert "gecko_says" in result.error_message


@pytest.mark.asyncio
async def test_api_down_si_body_no_es_json_con_required_keys(respx_mock):
    """Un body no-JSON con required_keys activas NO se traga en el catch genérico:
    se refleja en failed_checks y en error_message."""
    api = APIConfig(
        name="No JSON",
        url="https://example.com",
        checks=TargetChecks(required_keys=["gecko_says"]),
    )
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, text="esto no es json")
    )

    result = await check_api(api)

    assert result.is_up is False
    assert result.failed_checks == ["required_keys"]
    assert "no es JSON válido" in result.error_message


@pytest.mark.asyncio
async def test_body_no_json_sin_required_keys_no_falla(respx_mock):
    """Si required_keys está vacío, no se intenta parsear JSON: body de texto es OK."""
    api = APIConfig(name="Texto plano", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(
        return_value=httpx.Response(200, text="pong")
    )

    result = await check_api(api)

    assert result.is_up is True
    assert result.failed_checks == []
