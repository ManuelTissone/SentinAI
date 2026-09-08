import asyncio

from loguru import logger

from ai_analyst import analyze_failure
from monitor import check_api
from targets import load_targets


async def run_sentinel():
    targets = load_targets()

    results = await asyncio.gather(*(check_api(t) for t in targets))

    for res in results:
        if not res.is_up:
            logger.warning(
                f"Fallo en {res.api_name} (chequeos: {res.failed_checks}). Consultando IA..."
            )
            diag = await analyze_failure(res)
            logger.error(f"Diagnóstico: {diag}")
        else:
            logger.success(f"{res.api_name} OK ({res.latency_ms}ms)")


if __name__ == "__main__":
    asyncio.run(run_sentinel())
