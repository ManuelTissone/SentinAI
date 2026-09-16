"""Tests del Diagnosis Agent (Fase 4).

Cubren: diagnóstico sin contexto (comportamiento pre-existente, no debe
cambiar) y diagnóstico con contexto histórico (incidentes similares ya
diagnosticados), verificando que el contexto efectivamente llega al prompt
que se le manda al LLM.

El cliente de Groq se mockea siempre: estos tests no pegan contra la red.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from ai_analyst import _build_prompt, analyze_failure
from models import CheckEvent, Incident


# --- Helpers -----------------------------------------------------------------

def make_check_event(
    api_name: str = "DolarApi", status_code: int = 503, error_message: str = "503 Service Unavailable"
) -> CheckEvent:
    """Un CheckEvent de fallo, como el que produce el Ingestion Agent (Fase 2)."""
    return CheckEvent(
        api_name=api_name,
        api_url="https://dolarapi.com/v1/dolares",
        checked_at=datetime.now(timezone.utc),
        is_up=False,
        status_code=status_code,
        latency_ms=1234.5,
        failed_checks=["status"],
        error_message=error_message,
    )


def make_incident(
    api_name: str = "DolarApi",
    status_code: int = 500,
    error_message: str = "500 Internal Server Error",
    diagnosis: str = "El servicio upstream estaba caído por mantenimiento.",
) -> Incident:
    return Incident(
        project_id="dolarapi-prod",
        check_event=make_check_event(api_name, status_code, error_message),
        diagnosis=diagnosis,
    )


def make_mock_groq_client(response_text: str = "Diagnóstico simulado") -> AsyncMock:
    """Cliente de Groq falso: expone la misma forma que usa `analyze_failure`."""
    client = AsyncMock()
    response = AsyncMock()
    response.choices = [AsyncMock(message=AsyncMock(content=response_text))]
    client.chat.completions.create = AsyncMock(return_value=response)
    return client


# --- _build_prompt: sin contexto (comportamiento actual, no debe cambiar) ----

def test_build_prompt_sin_contexto_es_igual_al_actual():
    event = make_check_event()
    prompt = _build_prompt(event)

    assert prompt == (
        "Analizá este fallo de API: DolarApi, Status: 503, "
        "Error: 503 Service Unavailable. Explicación técnica breve:"
    )


def test_build_prompt_con_lista_vacia_es_igual_a_sin_contexto():
    event = make_check_event()
    assert _build_prompt(event, []) == _build_prompt(event, None)


# --- _build_prompt: con contexto histórico -----------------------------------

def test_build_prompt_con_contexto_incluye_los_casos_pasados():
    event = make_check_event()
    pasado = make_incident(
        api_name="DolarApi", status_code=500, diagnosis="Falló por timeout en la DB upstream."
    )

    prompt = _build_prompt(event, [pasado])

    assert "casos similares ya diagnosticados en el pasado" in prompt
    assert "Falló por timeout en la DB upstream." in prompt
    # el fallo nuevo se sigue describiendo igual que antes
    assert "Analizá este fallo de API: DolarApi, Status: 503" in prompt


def test_build_prompt_descarta_incidentes_sin_diagnostico():
    event = make_check_event()
    sin_diagnosticar = make_incident(diagnosis=None)

    prompt = _build_prompt(event, [sin_diagnosticar])

    # sin ningún incidente diagnosticado, el comportamiento es el mismo que sin contexto
    assert prompt == _build_prompt(event)
    assert "None" not in prompt


# --- analyze_failure: sin contexto (no debe romper nada existente) ----------

@pytest.mark.asyncio
async def test_analyze_failure_sin_contexto_manda_el_prompt_de_siempre():
    event = make_check_event()
    client = make_mock_groq_client()

    diagnostico = await analyze_failure(event, client=client)

    assert diagnostico == "Diagnóstico simulado"
    prompt_enviado = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert prompt_enviado == _build_prompt(event)
    assert "similares" not in prompt_enviado


# --- analyze_failure: con contexto ------------------------------------------

@pytest.mark.asyncio
async def test_analyze_failure_con_contexto_lo_incorpora_al_prompt():
    event = make_check_event()
    pasado = make_incident(diagnosis="Ya pasó antes: certificado TLS vencido.")
    client = make_mock_groq_client()

    await analyze_failure(event, context=[pasado], client=client)

    prompt_enviado = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "Ya pasó antes: certificado TLS vencido." in prompt_enviado


@pytest.mark.asyncio
async def test_analyze_failure_con_contexto_vacio_es_igual_a_sin_contexto():
    event = make_check_event()
    client = make_mock_groq_client()

    await analyze_failure(event, context=[], client=client)

    prompt_enviado = client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert prompt_enviado == _build_prompt(event)
