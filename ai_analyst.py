from groq import AsyncGroq
from models import MonitorResult
from config import settings

client = AsyncGroq(api_key=settings.groq_api_key)

async def analyze_failure(result: MonitorResult) -> str:
    prompt = f"Analizá este fallo de API: {result.api_name}, Status: {result.status_code}, Error: {result.error_message}. Explicación técnica breve:"

    response = await client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=100,
    )
    return response.choices[0].message.content