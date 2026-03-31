from pydantic import BaseModel, HttpUrl
from typing import Optional

class APIConfig(BaseModel):
    """Define la configuración de una API que queremos monitorear."""
    name: str
    url: HttpUrl
    method: str = "GET"
    expected_status: int = 200
    max_latency_ms: int = 1000 

class MonitorResult(BaseModel):
    """El resultado de un chequeo individual."""
    api_name: str
    is_up: bool
    status_code: Optional[int] = None
    latency_ms: float
    error_message: Optional[str] = None