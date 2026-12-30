from typing import Optional

from groq import AsyncGroq

from config import get_settings
from models import CheckEvent, Incident


def _build_groq_client() -> AsyncGroq:
    """Instancia el cliente de Groq en el momento de uso, no al importar.

    Antes `client = AsyncGroq(...)` vivía a nivel de módulo y leía la API key
    al importar, así que cualquier import que arrastrara este módulo reventaba
    sin GROQ_API_KEY. Ahora el cliente se crea recién cuando se pide un
    diagnóstico, y el error (si falta la key) es explícito.
    """
    settings = get_settings()
    if not settings.groq_api_key:
        raise RuntimeError(
            "GROQ_API_KEY no está configurada. Agregala a tu archivo .env "
            "para poder usar el diagnóstico por IA."
        )
    return AsyncGroq(api_key=settings.groq_api_key)


def _build_prompt(check_event: CheckEvent, context: list[Incident] | None = None) -> str:
    """Arma el prompt para el LLM a partir del fallo y, opcionalmente, contexto histórico.

    Si `context` viene vacío o `None`, el prompt es exactamente el de
    siempre (diagnóstico sin contexto). Si trae incidentes, se antepone un
    bloque con los casos ya diagnosticados; los que no tengan `diagnosis`
    cargado (no debería pasar según el contrato de la Fase 5, pero por las
    dudas) se descartan en vez de mostrar "None" en el prompt.
    """
    fallo_actual = (
        f"Analizá este fallo de API: {check_event.api_name}, Status: {check_event.status_code}, "
        f"Error: {check_event.error_message}. Explicación técnica breve:"
    )

    diagnosticados = [i for i in (context or []) if i.diagnosis is not None]
    if not diagnosticados:
        return fallo_actual

    casos = "\n".join(
        f"{n}. API: {i.check_event.api_name}, Status: {i.check_event.status_code}, "
        f"Error: {i.check_event.error_message}, Diagnóstico: {i.diagnosis}"
        for n, i in enumerate(diagnosticados, start=1)
    )
    return (
        "Estos son casos similares ya diagnosticados en el pasado:\n"
        f"{casos}\n\n"
        f"{fallo_actual}"
    )


async def analyze_failure(
    check_event: CheckEvent,
    context: list[Incident] | None = None,
    client: Optional[AsyncGroq] = None,
) -> str:
    """Pide a Groq (LLaMA) un diagnóstico técnico breve del fallo.

    Contrato (Fase 4, consumido por el Retrieval Agent en Fase 5):
    - `check_event`: el `CheckEvent` sin diagnosticar que originó el fallo.
    - `context`: opcional, lista de `Incident` históricos similares ya
      diagnosticados (la salida del Retrieval Agent). `None` o `[]` producen
      el mismo diagnóstico que si el parámetro no existiera — esta función
      nunca busca contexto por su cuenta, solo lo usa si se lo pasan.
    - `client` se puede inyectar (útil para tests o para reusar un cliente);
      si no se pasa, se construye uno con la API key de las settings.
    - Devuelve el texto del diagnóstico (`str`). `main.py` sigue siendo el
      responsable de armar el `Incident` final con ese string, igual que hoy.
    """
    if client is None:
        client = _build_groq_client()

    prompt = _build_prompt(check_event, context)

    response = await client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=250,
        reasoning_effort="low",
    )
    return response.choices[0].message.content
