"""Ingestion Agent — trae y normaliza los datos de un target.

Aísla una sola responsabilidad: "pegarle a un target y devolver un resultado
normalizado". El resto del sistema consume `CheckEvent` y no necesita saber
que por debajo hay httpx, medición de latencia ni evaluación de checks.

Contrato:
- Entrada: un `APIConfig` ya validado (el que devuelve `load_targets()`).
- Salida: un `CheckEvent`. Cualquier fallo de red, timeout o del target en sí
  se refleja DENTRO del evento (`is_up=False` + `failed_checks` + `error_message`),
  nunca como una excepción que se escapa del agente.

La mecánica del request viene del viejo `monitor.check_api()` (sólida según la
auditoría de la Fase 0); lo que cambia es de dónde vienen los targets y qué
forma tiene el resultado.
"""

import asyncio
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from loguru import logger

from config import get_settings
from models import APIConfig, CheckEvent

# Cuánto del body crudo guardamos en el evento. Suficiente para el diagnóstico
# (Fase 4) y para el storage (Fase 3) sin arrastrar respuestas enormes.
MAX_RESPONSE_SNIPPET_CHARS = 2048


def _evaluate_checks(
    target: APIConfig, response: httpx.Response, latency_ms: float
) -> tuple[list[str], Optional[str]]:
    """Aplica los chequeos configurados sobre una respuesta ya obtenida.

    Devuelve `(chequeos_fallados, mensaje_de_error)`. No hace requests.

    El parseo del JSON para `required_keys` tiene su propio try/except: si el
    body no es JSON válido, eso se refleja como un chequeo fallado y en el
    mensaje de error — no se pierde en ningún catch genérico.
    """
    failed: list[str] = []
    error_message: Optional[str] = None

    if target.checks.status and response.status_code != target.expected_status:
        failed.append("status")

    if target.checks.latency and latency_ms > target.max_latency_ms:
        failed.append("latency")

    if target.checks.required_keys:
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
                    f"{target.checks.required_keys}, pero la respuesta es {type(payload).__name__}."
                )
            else:
                faltantes = [k for k in target.checks.required_keys if k not in payload]
                if faltantes:
                    failed.append("required_keys")
                    error_message = f"Faltan claves en la respuesta: {faltantes}"

    return failed, error_message


async def ingest(target: APIConfig) -> CheckEvent:
    """Chequea un target y devuelve el evento normalizado.

    Hace la petición asíncrona, mide la latencia y aplica los chequeos. No
    levanta excepciones por fallos de red, timeout o del target: todo eso
    queda reflejado dentro del `CheckEvent` que se devuelve.
    """
    settings = get_settings()
    checked_at = datetime.now(timezone.utc)
    start_time = time.perf_counter()

    request_kwargs: dict[str, Any] = {}
    if target.headers:
        request_kwargs["headers"] = target.headers
    if target.body is not None:
        request_kwargs["json"] = target.body

    async with httpx.AsyncClient(timeout=settings.api_timeout) as client:
        try:
            logger.info(f"Chequeando {target.name}...")
            response = await client.request(
                target.method, str(target.url), **request_kwargs
            )
        except Exception as e:
            latency = (time.perf_counter() - start_time) * 1000
            logger.error(f"Fallo crítico en {target.name}: {e}")
            return CheckEvent(
                api_name=target.name,
                api_url=str(target.url),
                checked_at=checked_at,
                is_up=False,
                latency_ms=round(latency, 2),
                error_message=str(e),
                failed_checks=["request"],
            )

        latency = (time.perf_counter() - start_time) * 1000

    failed_checks, error_message = _evaluate_checks(target, response, latency)
    if failed_checks:
        logger.warning(f"{target.name}: chequeos fallados -> {failed_checks}")

    return CheckEvent(
        api_name=target.name,
        api_url=str(target.url),
        checked_at=checked_at,
        is_up=not failed_checks,
        status_code=response.status_code,
        latency_ms=round(latency, 2),
        error_message=error_message,
        failed_checks=failed_checks,
        response_snippet=response.text[:MAX_RESPONSE_SNIPPET_CHARS],
    )


async def ingest_all(targets: Iterable[APIConfig]) -> list[CheckEvent]:
    """Chequea todos los targets en paralelo y devuelve un evento por cada uno.

    El orden de salida respeta el de entrada. Como `ingest()` no propaga
    excepciones, la lista siempre viene completa: un target caído no
    interrumpe al resto.
    """
    return list(await asyncio.gather(*(ingest(t) for t in targets)))
