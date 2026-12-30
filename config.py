from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    api_timeout: float = 5.0
    monitor_interval: int = 60
    log_level: str = "INFO"
    # Ruta del archivo YAML con la lista de targets a monitorear.
    # Se puede sobreescribir con la variable de entorno TARGETS_FILE.
    targets_file: str = "targets.yaml"
    # Ruta del archivo SQLite donde el storage persiste los incidentes (Fase 3).
    # Se puede sobreescribir con la variable de entorno INCIDENT_DB_PATH.
    incident_db_path: str = "incidents.db"
    # Proyecto/negocio lógico dueño de los targets de esta instancia (Fase 3).
    # Todo Incident se guarda asociado a este valor. Se puede sobreescribir
    # con la variable de entorno PROJECT_ID.
    project_id: str = "default"
    # Carpeta donde Chroma persiste el vector store de incidentes (Fase 5).
    # Se puede sobreescribir con la variable de entorno VECTOR_STORE_PATH.
    vector_store_path: str = "chroma_store"
    # Cuántos incidentes históricos similares trae el Retrieval Agent como
    # contexto para el Diagnosis Agent (Fase 5). Se puede sobreescribir con
    # la variable de entorno RAG_TOP_K.
    rag_top_k: int = 3
    # Opcional a propósito: las partes que no usan el LLM (monitor, carga de
    # config, tests) tienen que poder correr sin esta clave. analyze_failure()
    # valida que esté presente recién cuando de verdad se la necesita.
    groq_api_key: Optional[str] = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")  # ignore evita reventar por claves de más en .env


@lru_cache
def get_settings() -> Settings:
    """Devuelve las settings, cargándolas una sola vez (memoizado con lru_cache).

    Antes esto era `settings = Settings()` a nivel de módulo: importar
    cualquier módulo del proyecto fallaba si no existía un `.env` con
    GROQ_API_KEY. Ahora la carga ocurre en la primera llamada a
    get_settings(), no al importar.
    """
    return Settings()
