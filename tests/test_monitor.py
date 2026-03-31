import pytest
from unittest.mock import AsyncMock, MagicMock
from models import APIConfig, MonitorResult
from monitor import check_api


@pytest.mark.asyncio
async def test_api_up():
    """Una API que responde 200 debe marcarse como activa."""
    api = APIConfig(name="Test OK", url="https://example.com")

    mock_response = MagicMock()
    mock_response.status_code = 200

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.request = AsyncMock(return_value=mock_response)

    import httpx
    original = httpx.AsyncClient

    httpx.AsyncClient = lambda **kwargs: mock_client
    result = await check_api(api)
    httpx.AsyncClient = original

    assert result.is_up is True
    assert result.status_code == 200
    assert result.error_message is None


@pytest.mark.asyncio
async def test_api_down():
    """Una API que responde 500 debe marcarse como caída."""
    api = APIConfig(name="Test Fail", url="https://example.com")

    mock_response = MagicMock()
    mock_response.status_code = 500

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.request = AsyncMock(return_value=mock_response)

    import httpx
    original = httpx.AsyncClient

    httpx.AsyncClient = lambda **kwargs: mock_client
    result = await check_api(api)
    httpx.AsyncClient = original

    assert result.is_up is False
    assert result.status_code == 500


@pytest.mark.asyncio
async def test_api_connection_error():
    """Una API que no responde debe devolver error y marcarse como caída."""
    api = APIConfig(name="Test Timeout", url="https://example.com")

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.request = AsyncMock(
        side_effect=Exception("Connection refused")
    )

    import httpx
    original = httpx.AsyncClient

    httpx.AsyncClient = lambda **kwargs: mock_client
    result = await check_api(api)
    httpx.AsyncClient = original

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
