import time
import httpx
from loguru import logger
from models import APIConfig, MonitorResult
from config import settings

async def check_api(api: APIConfig) -> MonitorResult:
    """Realiza la petición asíncrona y mide el rendimiento."""
    start_time = time.perf_counter()
    
    async with httpx.AsyncClient(timeout=settings.api_timeout) as client:
        try:
            logger.info(f"Chequeando {api.name}...")
            response = await client.request(api.method, str(api.url))
            
            latency = (time.perf_counter() - start_time) * 1000
            is_up = response.status_code == api.expected_status
            
            return MonitorResult(
                api_name=api.name,
                is_up=is_up,
                status_code=response.status_code,
                latency_ms=round(latency, 2)
            )
            
        except Exception as e:
            latency = (time.perf_counter() - start_time) * 1000
            logger.error(f"Fallo crítico en {api.name}: {e}")
            return MonitorResult(
                api_name=api.name,
                is_up=False,
                latency_ms=round(latency, 2),
                error_message=str(e)
            )