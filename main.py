import asyncio
from loguru import logger
from models import APIConfig
from monitor import check_api
from ai_analyst import analyze_failure

async def run_sentinel():
    targets = [
        APIConfig(name="CoinGecko", url="https://api.coingecko.com/api/v3/ping"),
        APIConfig(name="Fake Error", url="https://httpstat.us/500")
    ]
    
    results = await asyncio.gather(*(check_api(t) for t in targets))

    for res in results:
        if not res.is_up:
            logger.warning(f"Fallo en {res.api_name}. Consultando IA...")
            diag = await analyze_failure(res)
            logger.error(f"Diagnóstico: {diag}")
        else:
            logger.success(f"{res.api_name} OK ({res.latency_ms}ms)")

if __name__ == "__main__":
    asyncio.run(run_sentinel())