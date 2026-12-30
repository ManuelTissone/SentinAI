"""Vector store — indexado y búsqueda por similitud de incidentes (Fase 5).

Es el corazón del RAG del proyecto: el Indexing Agent (`index_incident`) guarda
cada `Incident` ya diagnosticado como un embedding; el Retrieval Agent
(`find_similar_incidents`) usa esos embeddings para traer, dado un `CheckEvent`
sin diagnosticar, los incidentes históricos más parecidos — la lista que
`analyze_failure()` (Fase 4, `ai_analyst.py`) espera en su parámetro `context`.

Decisiones de diseño:

- **Chroma para las dos cosas: vector store y embeddings.** Groq no tiene API
  de embeddings. En vez de sumar una librería de embeddings + un vector store
  por separado, Chroma trae su propia función de embeddings por defecto
  (`DefaultEmbeddingFunction`, un modelo MiniLM-L6 chiquito vía ONNX) que
  corre 100% local — sin API key nueva, mismo criterio "sin infra extra" que
  ya aplicamos con sqlite3 en la Fase 3. Único costo: la primera vez que se
  usa descarga el modelo (~80MB) desde internet; después queda cacheado en
  disco y las corridas siguientes son offline.

- **El texto que se embebe NO incluye el diagnóstico.** El Retrieval Agent
  busca similares a partir de un `CheckEvent` sin diagnosticar, así que el
  texto indexado tiene que describir el mismo tipo de contenido que la
  consulta (el síntoma del fallo), no la solución — si metiéramos el
  diagnóstico, el vector quedaría sesgado hacia información que la búsqueda
  nunca va a tener del lado de la consulta. El diagnóstico no se pierde: se
  guarda `incident_id` como metadata y se recupera el `Incident` completo
  (con su `diagnosis`) desde `incident_storage.py` (Fase 3) — se reusa el
  storage que ya existe en vez de duplicar datos acá.

- **Multi-tenant, misma restricción que en toda la Fase 3: la búsqueda
  filtra por `project_id`.** Sin ese filtro, incidentes de otro
  proyecto/negocio se colarían como contexto para el diagnóstico.

- **Un solo módulo aislado para Indexing + Retrieval**, mismo patrón que
  `incident_storage.py`: ambos agentes comparten la misma colección de
  Chroma, así que separarlos en dos archivos solo duplicaría la conexión.

- **El cliente de Chroma se crea recién cuando se necesita**, nunca al
  importar el módulo — mismo espíritu que `_build_groq_client()` en
  `ai_analyst.py`, aunque acá el motivo no es una API key sino evitar que
  cualquier import de este archivo dispare la carga del modelo de
  embeddings.
"""

from pathlib import Path
from typing import Optional, Union

import chromadb
from chromadb.utils import embedding_functions
from loguru import logger

from config import get_settings
from incident_storage import DbPath as IncidentDbPath
from incident_storage import get_incident
from models import CheckEvent, Incident

# Una ruta de carpeta para el vector store, como str o Path.
VectorStorePath = Union[str, Path]

_COLLECTION_NAME = "incidents"


def _resolve_vector_store_path(vector_store_path: Optional[VectorStorePath]) -> str:
    """Devuelve la ruta a usar: la explícita si vino, si no la de las settings."""
    if vector_store_path is not None:
        return str(vector_store_path)
    return get_settings().vector_store_path


def _get_collection(vector_store_path: Optional[VectorStorePath] = None):
    """Abre (o crea) la colección de Chroma donde viven los incidentes indexados."""
    client = chromadb.PersistentClient(path=_resolve_vector_store_path(vector_store_path))
    return client.get_or_create_collection(
        name=_COLLECTION_NAME,
        embedding_function=embedding_functions.DefaultEmbeddingFunction(),
    )


def _incident_text(check_event: CheckEvent) -> str:
    """Texto que se embebe: describe el síntoma del fallo, nunca el diagnóstico.

    Se usa tanto para indexar un Incident ya diagnosticado (a partir de su
    check_event) como para buscar similares a partir de un CheckEvent nuevo.
    Que los dos lados usen el mismo shape de texto es lo que hace que la
    búsqueda por similitud tenga sentido.
    """
    return (
        f"{check_event.api_name} | status={check_event.status_code} | "
        f"failed_checks={','.join(check_event.failed_checks)} | "
        f"error={check_event.error_message}"
    )


def index_incident(
    incident: Incident, vector_store_path: Optional[VectorStorePath] = None
) -> None:
    """Indexing Agent: indexa un Incident ya diagnosticado en el vector store.

    Contrato (Fase 5):
    - Input: `Incident` con `diagnosis` ya cargado (Fase 4) y con `id` (ya
      persistido en `incident_storage.py`, Fase 3) — sin `id` no hay forma de
      recuperarlo después desde `find_similar_incidents`.
    - Output: ninguno significativo; queda indexado (confirmación por log).

    Usa `upsert`, no `add`: indexar el mismo incidente dos veces (por ejemplo,
    si `main.py` se reintenta) actualiza la entrada en vez de duplicarla.
    """
    if incident.id is None:
        raise ValueError(
            "No se puede indexar un Incident sin id — guardalo con "
            "save_incident() primero."
        )

    collection = _get_collection(vector_store_path)
    collection.upsert(
        ids=[str(incident.id)],
        documents=[_incident_text(incident.check_event)],
        metadatas=[{"project_id": incident.project_id, "incident_id": incident.id}],
    )
    logger.info(f"Incidente indexado en el vector store (id={incident.id}).")


def find_similar_incidents(
    check_event: CheckEvent,
    project_id: str,
    n: Optional[int] = None,
    vector_store_path: Optional[VectorStorePath] = None,
    incident_db_path: Optional[IncidentDbPath] = None,
) -> list[Incident]:
    """Retrieval Agent: busca los N incidentes históricos más similares.

    Contrato (Fase 5, consumido por `analyze_failure()` de la Fase 4):
    - Input: `check_event` sin diagnosticar (el que originó el fallo actual) y
      el `project_id` dueño de ese fallo.
    - Output: `list[Incident]`, ya con su `diagnosis` cargado — el tipo exacto
      que espera el parámetro `context` de `analyze_failure()`.

    Filtra por `project_id` (aislamiento multi-tenant): nunca devuelve
    incidentes de otro proyecto/negocio como contexto.

    Si el vector store todavía no tiene nada indexado (primera corrida, sin
    historial), devuelve `[]` sin consultar a Chroma — `analyze_failure()` ya
    maneja `context=None`/vacío desde la Fase 4.
    """
    collection = _get_collection(vector_store_path)
    if collection.count() == 0:
        return []

    resultado = collection.query(
        query_texts=[_incident_text(check_event)],
        n_results=n if n is not None else get_settings().rag_top_k,
        where={"project_id": project_id},
    )

    incidentes = []
    for incident_id in resultado["ids"][0]:
        incidente = get_incident(int(incident_id), db_path=incident_db_path)
        if incidente is not None:
            incidentes.append(incidente)
    return incidentes
