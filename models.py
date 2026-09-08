from datetime import datetime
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
