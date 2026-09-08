import asyncio

from loguru import logger

from ai_analyst import analyze_failure
from ingestion_agent import ingest_all
from targets import load_targets


async def run_sentinel():
    targets = load_targets()

    events = await ingest_all(targets)

    for event in events:
        if not event.is_up:
            logger.warning(
                f"Fallo en {event.api_name} (chequeos: {event.failed_checks}). Consultando IA..."
            )
            diag = await analyze_failure(event)
            logger.error(f"Diagnóstico: {diag}")
        else:
            logger.success(f"{event.api_name} OK ({event.latency_ms}ms)")


if __name__ == "__main__":
    asyncio.run(run_sentinel())
