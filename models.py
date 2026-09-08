from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, HttpUrl, field_validator

# Métodos HTTP aceptados en la config de un target.
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


class TargetChecks(BaseModel):
    """Qué se valida en la respuesta de un target.

    Por defecto se chequean status code y latencia. `required_keys` queda
    vacío, con lo cual el shape de la respuesta no se valida.
    """
    status: bool = True          # response.status_code == expected_status
    latency: bool = True         # latency_ms <= max_latency_ms
    required_keys: list[str] = Field(default_factory=list)  # claves top-level que deben existir en el JSON


class APIConfig(BaseModel):
    """Define la configuración de una API que queremos monitorear."""
    name: str = Field(min_length=1)
    url: HttpUrl
    method: HttpMethod = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    body: Optional[Any] = None                       # cuerpo JSON; solo se envía si no es None
    expected_status: int = Field(default=200, ge=100, le=599)
    max_latency_ms: int = Field(default=1000, gt=0)
    checks: TargetChecks = Field(default_factory=TargetChecks)

    @field_validator("method", mode="before")
    @classmethod
    def _method_a_mayusculas(cls, value):
        """Acepta 'get' / 'Get' en el YAML y lo normaliza a 'GET'."""
        return value.upper() if isinstance(value, str) else value


class CheckEvent(BaseModel):
    """Evento normalizado de un chequeo a un target.

    Es el único formato con el que el resto del sistema ve el resultado de
    traer datos de un target: lo produce el Ingestion Agent (`ingestion_agent.py`)
    y, en la Fase 3, va a ser la entrada del storage. Por eso ya incluye
    `checked_at` y un recorte del body crudo, aunque acá todavía nada se
    persiste.

    Los campos `api_name`, `is_up`, `status_code`, `latency_ms`,
    `failed_checks` y `error_message` son los mismos que traía el viejo
    `MonitorResult`; `api_url`, `checked_at` y `response_snippet` son nuevos.
    """
    api_name: str
    api_url: str                             # URL efectivamente consultada
    checked_at: datetime                     # UTC (tz-aware); cuándo se inició el chequeo
    is_up: bool
    status_code: Optional[int] = None
    latency_ms: float
    failed_checks: list[str] = Field(default_factory=list)  # p.ej. ["latency", "required_keys"]
    error_message: Optional[str] = None
    response_snippet: Optional[str] = None   # primeros chars del body crudo; None si no hubo respuesta


class Incident(BaseModel):
    """Un fallo de monitoreo persistido, asociado a un proyecto/negocio.

    Se construye a partir del `CheckEvent` que lo originó (Fase 2) y es lo que
    guarda y recupera el storage (`incident_storage.py`). Todos los datos del
    fallo en sí (endpoint, timestamp del chequeo, status code, mensaje de
    error, chequeos fallados) ya viven dentro de `check_event`: no se
    duplican acá con otro nombre.

    Es multi-tenant por diseño (Restricción #2 del ROADMAP): todo incidente se
    asocia a un `project_id` (un negocio/proyecto lógico), nunca a un usuario
    único implícito.

    El campo `diagnosis` queda vacío en la Fase 3. Lo completa el Diagnosis
    Agent en la Fase 4 (ese es el contrato entre fases).
    """
    id: Optional[int] = None                 # PK autoincremental de SQLite; None hasta persistir
    project_id: str = Field(min_length=1)    # proyecto/negocio lógico dueño del incidente
    check_event: CheckEvent                  # el evento normalizado que originó el incidente
    diagnosis: Optional[str] = None          # diagnóstico del LLM; se llena en la Fase 4
    created_at: datetime = Field(            # cuándo se persistió (distinto de check_event.checked_at)
        default_factory=lambda: datetime.now(timezone.utc)
    )


class TargetsFile(BaseModel):
    """Valida el archivo de targets (targets.yaml) completo al cargarlo."""
    targets: list[APIConfig] = Field(min_length=1)

    @field_validator("targets")
    @classmethod
    def _nombres_unicos(cls, targets):
        nombres = [t.name for t in targets]
        duplicados = sorted({n for n in nombres if nombres.count(n) > 1})
        if duplicados:
            raise ValueError(f"Hay nombres de target duplicados: {duplicados}")
        return targets
