import asyncio

from loguru import logger

from ai_analyst import analyze_failure
from config import get_settings
from incident_storage import init_db, save_incident
from ingestion_agent import ingest_all
from models import Incident
from targets import load_targets
from vector_store import find_similar_incidents, index_incident


async def run_sentinel():
    init_db()
    project_id = get_settings().project_id
    targets = load_targets()

    events = await ingest_all(targets)

    for event in events:
        if not event.is_up:
            logger.warning(
                f"Fallo en {event.api_name} (chequeos: {event.failed_checks}). Consultando IA..."
            )
            context = find_similar_incidents(event, project_id)
            diag = await analyze_failure(event, context=context)
            logger.error(f"Diagnóstico: {diag}")

            incident = save_incident(
                Incident(project_id=project_id, check_event=event, diagnosis=diag)
            )
            index_incident(incident)
            logger.info(f"Incidente persistido (id={incident.id}).")
        else:
            logger.success(f"{event.api_name} OK ({event.latency_ms}ms)")


if __name__ == "__main__":
    asyncio.run(run_sentinel())
