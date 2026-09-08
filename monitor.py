import time
from typing import Any, Optional

import httpx
from loguru import logger

from config import get_settings
from models import APIConfig, MonitorResult


def _evaluate_checks(
    api: APIConfig, response: httpx.Response, latency_ms: float
) -> tuple[list[str], Optional[str]]:
    """Aplica los chequeos configurados sobre una respuesta ya obtenida.

    Devuelve `(chequeos_fallados, mensaje_de_error)`. No hace requests.

    El parseo del JSON para `required_keys` tiene su propio try/except: si el
    body no es JSON válido, eso se refleja como un chequeo fallado y en el
    mensaje de error — no se pierde en ningún catch genérico.
    """
    failed: list[str] = []
    error_message: Optional[str] = None

    if api.checks.status and response.status_code != api.expected_status:
        failed.append("status")

    if api.checks.latency and latency_ms > api.max_latency_ms:
        failed.append("latency")

    if api.checks.required_keys:
        try:
            payload: Any = response.json()
        except ValueError as e:
            failed.append("required_keys")
            error_message = (
                f"Se esperaba JSON para validar required_keys, "
                f"pero el body no es JSON válido: {e}"
            )
        else:
            if not isinstance(payload, dict):
                failed.append("required_keys")
                error_message = (
                    f"Se esperaba un objeto JSON con las claves "
                    f"{api.checks.required_keys}, pero la respuesta es {type(payload).__name__}."
                )
            else:
                faltantes = [k for k in api.checks.required_keys if k not in payload]
                if faltantes:
                    failed.append("required_keys")
                    error_message = f"Faltan claves en la respuesta: {faltantes}"

    return failed, error_message


async def check_api(api: APIConfig) -> MonitorResult:
    """Realiza la petición asíncrona, mide la latencia y aplica los chequeos."""
    settings = get_settings()
    start_time = time.perf_counter()

    request_kwargs: dict[str, Any] = {}
    if api.headers:
        request_kwargs["headers"] = api.headers
    if api.body is not None:
        request_kwargs["json"] = api.body

    async with httpx.AsyncClient(timeout=settings.api_timeout) as client:
        try:
            logger.info(f"Chequeando {api.name}...")
            response = await client.request(api.method, str(api.url), **request_kwargs)
        except Exception as e:
            latency = (time.perf_counter() - start_time) * 1000
            logger.error(f"Fallo crítico en {api.name}: {e}")
            return MonitorResult(
                api_name=api.name,
                is_up=False,
                latency_ms=round(latency, 2),
                error_message=str(e),
                failed_checks=["request"],
            )

        latency = (time.perf_counter() - start_time) * 1000

    failed_checks, error_message = _evaluate_checks(api, response, latency)
    if failed_checks:
        logger.warning(f"{api.name}: chequeos fallados -> {failed_checks}")

    return MonitorResult(
        api_name=api.name,
        is_up=not failed_checks,
        status_code=response.status_code,
        latency_ms=round(latency, 2),
        error_message=error_message,
        failed_checks=failed_checks,
    )
