# Auditoría del repositorio — Fase 0

**Objetivo de esta fase (según `ROADMAP.md`):** entender el punto de partida
real antes de proponer cambios. No se avanza a la Fase 1 sin este informe.

**Fecha:** 2026-09-08
**Commit auditado:** `21442cc` (rama `chore/audit-repo`)
**Alcance:** todo el código versionado del repo `SentinAI` / `sentinel-ai`.

---

## 1. Estructura completa del repo

```
SentinAI/
├── .gitignore           # .env, .venv/, __pycache__/
├── README.md            # documentación de usuario (en inglés)
├── ROADMAP.md           # referencia única del proyecto (en español)
├── requirements.txt     # 5 dependencias, SIN versiones fijadas
├── conftest.py          # inyecta el cwd en sys.path
├── config.py            # settings globales vía pydantic-settings
├── models.py            # esquemas Pydantic (APIConfig, MonitorResult)
├── monitor.py           # lógica de chequeo async (check_api)
├── ai_analyst.py        # diagnóstico LLM vía Groq / LLaMA
├── main.py              # entry point del agente (run_sentinel)
└── tests/
    └── test_monitor.py  # 4 tests sobre monitor.py
```

- **10 archivos versionados**, ~1 KB cada módulo Python. Proyecto chico y
  legible: se puede leer entero en una sentada.
- **Sin paquete Python.** No hay `pyproject.toml` ni `setup.py`; los módulos
  viven en la raíz y se importan planos (`from models import ...`). El
  `conftest.py` existe solo para que pytest resuelva esos imports.
- **Sin capa de configuración de targets.** No hay ningún `.yaml` / `.json`
  de negocio. Ver sección 6.
- Historial: 3 commits. Los dos últimos sacaron `CLAUDE.md` y `.claude/`
  del control de versiones; el primero es el volcado inicial del proyecto.

---

## 2. Módulos existentes (qué hace cada uno)

### `main.py` — orquestación
- `run_sentinel()` async: arma una lista de `APIConfig`, lanza los chequeos
  en paralelo con `asyncio.gather` y, por cada resultado caído, llama al
  analista de IA y loguea el diagnóstico.
- **Los targets están hardcodeados** en una lista literal dentro de la
  función (`main.py:8-11`): `CoinGecko` y `Fake Error` (`httpstat.us/500`).
- **Es un solo pase.** No hay bucle ni `sleep`; `settings.monitor_interval`
  se define en `config.py` pero nunca se usa.

### `monitor.py` — chequeo individual
- `check_api(api: APIConfig) -> MonitorResult`: request async con `httpx`,
  mide latencia con `time.perf_counter()`, y decide `is_up` comparando
  `response.status_code == api.expected_status` (`monitor.py:17`).
- Abre **un `httpx.AsyncClient` nuevo por cada llamada** (`monitor.py:11`);
  no se reutiliza conexión entre targets.
- El manejo de error es un `except Exception` genérico (`monitor.py:26`)
  que captura todo por igual (timeout, DNS, TLS, etc.) y guarda `str(e)`
  en `error_message`.
- `api.max_latency_ms` **no se evalúa en ningún lado**: el campo existe en
  el modelo pero el monitoreo lo ignora.

### `ai_analyst.py` — diagnóstico LLM
- `analyze_failure(result: MonitorResult) -> str`: arma un prompt de una
  línea con los datos del fallo y llama a Groq (`llama-3.1-8b-instant`,
  `max_tokens=100`).
- **El cliente `AsyncGroq` se instancia a nivel de módulo** (`ai_analyst.py:5`),
  leyendo `settings.groq_api_key`. Efecto colateral: importar este módulo
  (o cualquiera que lo arrastre) **falla si no hay `GROQ_API_KEY`**.
- No hay manejo de errores de la API de Groq (rate limit, 5xx, red), ni
  guarda para `content == None`. El prompt está embebido en el código.

### `models.py` — esquemas Pydantic (v2)
- `APIConfig`: `name`, `url: HttpUrl`, `method="GET"`, `expected_status=200`,
  `max_latency_ms=1000`.
- `MonitorResult`: `api_name`, `is_up`, `status_code: Optional[int]`,
  `latency_ms: float`, `error_message: Optional[str]`.
- Modelos **anémicos**: sin `Field`, sin validadores, sin `Enum` para el
  tipo de error, sin `model_config`. `Optional[X] = None` para lo nullable.
- **Nada asocia un chequeo a un proyecto / negocio.** Ver sección 7.

### `config.py` — settings globales
- `Settings(BaseSettings)` de `pydantic-settings`: `api_timeout=5.0`,
  `monitor_interval=60`, `log_level="INFO"`, `groq_api_key` (obligatorio).
- Lee `.env` con `SettingsConfigDict(env_file=".env", extra="ignore")`.
- **`settings = Settings()` se ejecuta al importar** (`config.py:11`): sin
  `.env` ni variable de entorno, cualquier import de la cadena revienta.
- **`log_level` se define pero nunca se aplica**: no hay ninguna
  configuración del sink de `loguru` en el proyecto; se usa el logger por
  defecto.

### `conftest.py`
- `sys.path.insert(0, os.path.dirname(__file__))`. Parche para que los
  imports planos funcionen bajo pytest. Desaparece si se empaqueta el
  proyecto.

---

## 3. Cómo está implementado el monitoreo hoy

Flujo actual, de punta a punta:

```
run_sentinel()  (main.py)
  └─ lista literal de APIConfig  ← targets hardcodeados
  └─ asyncio.gather(check_api(t) for t in targets)   ← fan-out paralelo
        └─ check_api()  (monitor.py)
             ├─ httpx.AsyncClient(timeout=settings.api_timeout)  ← 1 por target
             ├─ await client.request(method, url)
             ├─ latency = perf_counter() delta * 1000
             ├─ is_up = (status_code == expected_status)
             └─ return MonitorResult(...)  |  except → MonitorResult(is_up=False, error_message=...)
  └─ por cada result caído:
        └─ analyze_failure(result)  (ai_analyst.py) → Groq → str
        └─ logger.error("Diagnóstico: ...")
```

- **Detección de fallo:** binaria, solo por status code. No se valida el
  *shape* de la respuesta ni se aplica un umbral de latencia.
- **Salida:** logs por `loguru` a stdout. **No se persiste nada.** Cada
  corrida arranca sin memoria de la anterior.
- **Sin reintentos, sin backoff, sin circuit breaker.** Un target lento o
  intermitente se reporta como caído sin matices.

---

## 4. Patrones de async en uso

| Patrón | Dónde | Nota |
|---|---|---|
| `asyncio.run(coro)` como entry point | `main.py:24` | Correcto. |
| `asyncio.gather(*(...))` para fan-out | `main.py:13` | Sin límite de concurrencia (`Semaphore`). Con 2 targets no importa; con 50 sí. |
| `async with httpx.AsyncClient(...)` | `monitor.py:11` | Un cliente por request → no hay pooling de conexiones. |
| `await client.request(...)` | `monitor.py:15` | OK. `str(api.url)` necesario porque `HttpUrl` (Pydantic v2) no es `str`. |
| `try/except` alrededor del `await` | `monitor.py:12-33` | `except Exception` demasiado amplio; no distingue `httpx.TimeoutException` de otros. |

**Ausencias relevantes para el roadmap:** no hay retry con contexto, ni
circuit breakers, ni timeouts diferenciados — todo eso aparece recién en la
Fase 7, pero conviene tenerlo presente al diseñar el Ingestion Agent.

---

## 5. Patrones de Pydantic en uso

- **Pydantic v2** (`from pydantic import BaseModel, HttpUrl`) +
  **`pydantic-settings`** (`BaseSettings`, `SettingsConfigDict`).
- Tipado con `Optional[X] = None` para campos nullable (estilo `typing`,
  no `X | None`).
- `HttpUrl` para validar URLs en `APIConfig`. Requiere `str(...)` explícito
  al pasarla a `httpx` (`monitor.py:14`) — fácil de olvidar.
- **No se usan:** `Field` (defaults con metadata, constraints), validadores
  (`@field_validator`), `Enum` para categorías (tipo de error, tipo de
  chequeo), modelos anidados, `model_config` en los `BaseModel`.
- `Settings` usa `extra="ignore"` para tolerar claves de más en `.env`.

**Lectura para las próximas fases:** los modelos actuales son un buen punto
de partida pero se van a quedar cortos. `APIConfig` necesita crecer (headers,
body, tipo de chequeo esperado) para la Fase 1; hará falta un modelo
`Incident` nuevo, multi-tenant, para la Fase 3.

---

## 6. Estado de los tests (y de los mocks)

- **4 tests**, todos en `tests/test_monitor.py`, todos sobre `monitor.py`:
  1. `test_api_up` — 200 → `is_up is True`.
  2. `test_api_down` — 500 → `is_up is False`.
  3. `test_api_connection_error` — excepción → `is_up is False` + mensaje.
  4. `test_monitor_result_model` — construcción del modelo (no toca red).
- Framework: `pytest` + `pytest-asyncio` (`@pytest.mark.asyncio`).
- **El README declara "4 passed"** (badge) pero **`pytest` y
  `pytest-asyncio` no están en `requirements.txt`** — el README pide
  instalarlos aparte. No se pudieron ejecutar en este entorno de auditoría
  (sin venv ni dependencias instaladas); la revisión es estática.

### El mecanismo de mock es frágil

```python
httpx.AsyncClient = lambda **kwargs: mock_client   # reasigna el atributo del módulo
result = await check_api(api)
httpx.AsyncClient = original                        # restaura a mano
```

Problemas:
- **Sin `try/finally` ni fixture.** Si un `assert` falla, `httpx.AsyncClient`
  queda pisado y contamina los tests siguientes.
- **Monkeypatch manual** en vez de `pytest.MonkeyPatch` / `monkeypatch`
  fixture, que restaura solo.
- Se reconstruye el mismo andamiaje (`mock_client`, `__aenter__`, ...) en
  cada test — sin helper compartido.
- **Cobertura parcial:** cero tests sobre `ai_analyst.py` (el LLM nunca se
  mockea) y cero sobre `main.py` / la orquestación.

---

## 7. ¿Existe configuración externa?

**Para los targets: no.** Es la brecha más grande respecto del roadmap.

- Lo único externalizado es `config.py` + `.env`, y solo para **settings
  globales** (timeout, intervalo, nivel de log, API key de Groq).
- **Los "qué monitorear" están en el código** (`main.py:8-11`). Esto
  contradice de frente la **Restricción de diseño #1** ("Cero hardcodeo de
  negocio").
- **No hay noción de multi-tenant** (Restricción #2): ningún modelo asocia
  un chequeo o un resultado a un proyecto / negocio lógico. `MonitorResult`
  es una estructura plana, global, de un solo usuario implícito.

---

## 8. Informe: qué se reusa, qué se refactoriza, y por qué

### Se reusa (tal cual o extendiendo)

| Elemento | Cómo se reusa | Por qué |
|---|---|---|
| `models.py` | Base a **extender**: `APIConfig` como semilla del schema de target (Fase 1); `MonitorResult` como semilla del "evento normalizado" (Fase 2). | Los campos actuales son correctos y están bien nombrados; falta agregar, no corregir. |
| `check_api()` (núcleo) | Como corazón del **Ingestion Agent** (Fase 2): request async + medición de latencia + comparación de resultado. | La mecánica es sólida; lo que cambia es de dónde vienen los targets y a dónde va el resultado. |
| `config.py` (patrón) | Se mantiene `pydantic-settings` para settings globales. | Es el enfoque correcto para config de entorno; solo hay que arreglar el init a nivel módulo. |
| `ai_analyst.py` (`analyze_failure`) | Semilla del **Diagnosis Agent** (Fase 4). La llamada async a Groq funciona. | El roadmap (Fase 4) pide explícitamente *refactorizar* esto sin romperlo, no tirarlo. |
| Enfoque de testing | `pytest` + `pytest-asyncio` + mocks de red. | El enfoque es el adecuado; lo que se cambia es el *mecanismo* de mock. |
| `loguru` | Sigue siendo el logger. | Suficiente para el proyecto; solo hay que conectarlo a `log_level`. |

### Se refactoriza (y por qué)

| Elemento | Cambio propuesto | Por qué / disparador |
|---|---|---|
| `main.py` — targets hardcodeados | Leer los targets desde un archivo de config (YAML/JSON) validado con Pydantic. Separar orquestación de definición de datos. | Restricción de diseño #1. Es el trabajo central de la **Fase 1**. |
| Mock de tests (`httpx.AsyncClient = lambda ...`) | Reemplazar por `respx` (mock de transporte HTTP) o `monkeypatch` fixture con restauración automática + helpers compartidos. | Frágil, sin aislamiento: un fallo deja estado global pisado. |
| Init a nivel módulo de `settings` y del cliente Groq | Inicialización perezosa / inyección de dependencias (`get_settings()`, cliente pasado como argumento). | Hoy importar rompe sin `GROQ_API_KEY`; bloquea tests y entornos sin credenciales. |
| `ai_analyst.py` — robustez | Manejar excepciones de Groq, validar `content` None, extraer el prompt a plantilla configurable. | Un fallo del LLM no debería tumbar el monitoreo; el prompt va a evolucionar con RAG (Fase 5). |
| `monitor.py` — cliente por request | Reutilizar un `AsyncClient` compartido / inyectado. | Pooling de conexiones; importa al escalar la cantidad de targets. |
| `monitor.py` — `except Exception` | Distinguir `httpx.TimeoutException` / `httpx.RequestError` de errores inesperados. | El tipo de error es dato de diagnóstico (alimenta al Diagnosis Agent). |
| `max_latency_ms` sin usar | Implementar la evaluación de umbral de latencia **o** quitar el campo hasta que la Fase 1 lo defina bien. | Campo muerto = confunde. La Fase 1 pide "latencia máxima" como tipo de chequeo. |
| `log_level` sin aplicar | Configurar el sink de `loguru` según `settings.log_level` en el arranque. | Setting que no hace nada. |
| Empaquetado | Agregar `pyproject.toml`, fijar versiones en las dependencias, mover `pytest`/`pytest-asyncio` a un extra `dev`, eliminar el hack de `conftest.py`. | Reproducibilidad; hoy "4 passed" no es reproducible desde `requirements.txt`. |
| Consistencia | Unificar idioma de docs/logs/comentarios y el nombre del repo (`sentinel-ai` vs. `SentinAI`). | Restricción #5 (código y docs legibles para QA en transición a dev). |

### Se incorpora nuevo (no existe hoy, lo piden fases futuras)

- **Config de targets** en YAML/JSON + su modelo de validación (Fase 1).
- **Modelo `Incident` multi-tenant** + storage SQLite (Fase 3).
- **Formato de "evento normalizado"** entre Ingestion y storage (Fase 2/3).
- **Capa de orquestación** con retry / circuit breaker (Fase 7).

---

## 9. Riesgos / deuda técnica detectada

1. **Import con efectos colaterales** (`config.py:11`, `ai_analyst.py:5`):
   acopla todo el sistema a la presencia de `.env` + `GROQ_API_KEY`.
2. **Dependencias sin fijar** en `requirements.txt` y sin `pytest*`: el
   badge "tests 4 passed" no es reproducible tal cual.
3. **Sin persistencia ni multi-tenant**: cambio estructural, no cosmético;
   condiciona el diseño de las Fases 2–3.
4. **Tests con estado global mutable** sin `try/finally`: falsos verdes /
   contaminación entre tests posibles.
5. **Cobertura de tests limitada a `monitor.py`**: `ai_analyst` y `main`
   sin red de seguridad justo antes de refactorizarlos.
6. **Detección de fallo solo por status code**: sin validación de shape ni
   de latencia, aunque el roadmap (Fase 1) las pide.

---

## 10. Conclusión y salida de la Fase 0

El repo es un **prototipo chico, limpio y legible** que ya resuelve el
núcleo (chequeo async + diagnóstico LLM) y **sirve como base**: `models.py`,
`check_api()`, el patrón `pydantic-settings` y `analyze_failure()` se
reutilizan. El trabajo de las próximas fases es sobre todo **aditivo**
(config externa, persistencia, multi-tenant, RAG, orquestación) más un
**refactor acotado** (desacoplar targets, sanear inits a nivel módulo,
robustecer mocks y manejo de errores).

**No se detecta nada que obligue a reescribir desde cero.** Se puede pasar
a la Fase 1.

### Checklist de arranque de Fase 1 (derivado de esta auditoría)

- [ ] Definir el esquema de config de targets (URL, método, headers, body,
      `expected_status`, umbral de latencia, tipo de chequeo).
- [ ] Migrar los 2 targets hardcodeados de `main.py` a ese esquema.
- [ ] Modelo Pydantic que valide el archivo de config.
- [ ] Documentar en el README cómo agregar un target sin tocar código.
- [ ] (Refactor de paso) init perezoso de `settings`.
