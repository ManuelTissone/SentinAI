import httpx
import pytest

from models import APIConfig, MonitorResult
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


@pytest.mark.asyncio
async def test_api_down(respx_mock):
    """Una API que responde 500 debe marcarse como caída."""
    api = APIConfig(name="Test Fail", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(return_value=httpx.Response(500))

    result = await check_api(api)

    assert result.is_up is False
    assert result.status_code == 500


@pytest.mark.asyncio
async def test_api_connection_error(respx_mock):
    """Una API que no responde debe devolver error y marcarse como caída."""
    api = APIConfig(name="Test Timeout", url="https://example.com")
    respx_mock.get(TARGET_URL).mock(side_effect=httpx.ConnectError("Connection refused"))

    result = await check_api(api)

    assert result.is_up is False
    assert result.error_message == "Connection refused"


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
