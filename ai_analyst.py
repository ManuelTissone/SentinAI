from typing import Optional

from groq import AsyncGroq

from config import get_settings
from models import MonitorResult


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


async def analyze_failure(result: MonitorResult, client: Optional[AsyncGroq] = None) -> str:
    """Pide a Groq (LLaMA) un diagnóstico técnico breve del fallo.

    `client` se puede inyectar (útil para tests o para reusar un cliente);
    si no se pasa, se construye uno con la API key de las settings.
    """
    if client is None:
        client = _build_groq_client()

    prompt = f"Analizá este fallo de API: {result.api_name}, Status: {result.status_code}, Error: {result.error_message}. Explicación técnica breve:"

    response = await client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=100,
    )
    return response.choices[0].message.content
