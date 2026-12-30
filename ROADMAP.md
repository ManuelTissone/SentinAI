# SentinAI — Roadmap de evolución a arquitectura multiagente

## Visión

SentinAI pasa de ser un agente monolítico de monitoreo de APIs con
diagnóstico vía LLM, a un **motor de monitoreo configurable y multiagente**,
capaz de:
- Diagnosticar fallos con memoria histórica (RAG sobre incidentes pasados).
- Ser usado por cualquier negocio para monitorear SUS propias APIs, sin
  tocar código — solo configuración.

Este documento es la referencia única del proyecto. Ninguna fase se
implementa fuera de orden, y ninguna fase se cierra sin tests que la
validen.

---

## Restricciones de diseño (no negociables, aplican a TODAS las fases)

1. **Cero hardcodeo de negocio.** Ningún endpoint, URL, credencial o lógica
   específica de un caso de uso particular (DolarApi, BCRA, httpstat.us,
   etc.) vive en el código de los agentes. Todo eso es configuración
   externa (YAML/JSON).
2. **Multi-tenant desde el modelo de datos.** Todo incidente persistido se
   asocia a un proyecto/negocio lógico, no a un usuario único implícito.
3. **Contrato antes que código.** Ningún subagente se implementa sin que
   su input/output esté definido y acordado primero.
4. **Reusar antes que reescribir.** La Fase 0 audita lo que ya existe en el
   repo; las fases siguientes reusan lo que sirve y refactorizan solo lo
   necesario.
5. **Código legible sobre código "clever".** El público objetivo de este
   código (y de sus comentarios/README) es un QA en transición a dev —
   priorizar claridad.

---

## Fase 0 — Auditoría del repositorio

**Objetivo:** entender el punto de partida real antes de proponer cambios.

- Explorar la estructura completa del repo (sentinel-ai).
- Documentar: módulos existentes, cómo está implementado el monitoreo
  actual, patrones de async/Pydantic en uso, estado actual de los tests
  (mocks), y si ya existe algún tipo de configuración externa.
- Producir un informe: qué se reusa, qué se refactoriza, y por qué.

**Output esperado:** informe de auditoría. No se avanza sin este output.

---

## Fase 1 — Capa de configuración de targets

**Objetivo:** desacoplar "qué se monitorea" de "cómo se monitorea".

- Diseñar el esquema de configuración (YAML o JSON) donde se definen los
  targets: URL, método HTTP, headers, umbral de timeout, tipo de chequeo
  esperado (status code, shape de respuesta, latencia máxima).
- Migrar cualquier endpoint hardcodeado existente a este esquema.
- Documentar en el README cómo agregar un nuevo target sin programar.

**Output esperado:** esquema de configuración propuesto + validación mía
antes de implementar.

---

## Fase 2 — Ingestion Agent (ETL)

**Objetivo:** extracción y normalización de datos de monitoreo.

- Cliente async que lee targets desde la config de la Fase 1.
- Pega contra cada target, detecta fallo/éxito, normaliza la respuesta a
  un formato interno común (independiente del target específico).
- Mis datos de prueba particulares (DolarApi, BCRA, Georef como fuentes
  reales; httpstat.us como inyector de fallos controlados) se configuran
  acá — el código del agente no los conoce ni depende de ellos.

**Contrato:**
- Input: definición de target (desde config).
- Output: evento normalizado (target, timestamp, éxito/fallo, datos crudos
  de la respuesta).

---

## Fase 3 — Modelo de Incident + storage

**Objetivo:** persistencia estructurada de fallos, pensada multi-tenant.

- Modelo Pydantic `Incident`: proyecto/negocio, endpoint, timestamp,
  status_code, tipo de error, mensaje/stack, diagnóstico (se completa en
  Fase 4).
- Storage en SQLite para arrancar, con diseño que permita migrar a
  Postgres sin reescribir todo.

**Contrato:**
- Input: evento normalizado (de Fase 2).
- Output: `Incident` persistido con ID.

---

## Fase 4 — Diagnosis Agent (refactor del actual)

**Objetivo:** adaptar el diagnóstico LLM ya existente en SentinAI para que
reciba contexto histórico, sin romper lo que ya funciona.

- Refactor de `analyze_failure()` (`ai_analyst.py`) para aceptar un
  parámetro opcional de contexto histórico.
- Sin contexto (`None` o lista vacía), el diagnóstico es idéntico al que ya
  funcionaba antes de esta fase.
- Con contexto, los casos similares ya diagnosticados se incorporan al
  prompt que se le manda al LLM.
- Preparar el punto de entrada para recibir contexto del Retrieval Agent
  (Fase 5), aunque todavía no exista.

**Contrato real (más chico que el ideal original, a propósito — no se tocó
`main.py` en esta fase):**
```python
async def analyze_failure(
    check_event: CheckEvent,
    context: list[Incident] | None = None,
) -> str
```
- Input: `check_event` es el `CheckEvent` sin diagnosticar (lo produce el
  Ingestion Agent, Fase 2). `context` es opcional: lista de `Incident`
  históricos similares, ya diagnosticados.
- Output: el texto del diagnóstico (`str`), no un `Incident` completo.
  `main.py` sigue siendo el responsable de armar el `Incident` final con ese
  string, sin cambios respecto a como ya funciona.
- Cuando llegue la Fase 5, el Retrieval Agent le pasa su lista de
  `Incident` similares como el parámetro `context` — sin necesidad de tocar
  esta función de nuevo.

---

## Fase 5 — Indexing Agent + Retrieval Agent

**Objetivo:** RAG sobre el historial de incidentes.

- **Indexing Agent:** genera embeddings del texto de cada incidente
  diagnosticado y los guarda en un vector store (Chroma o pgvector).
- **Retrieval Agent:** dado un incidente nuevo, busca los N más similares
  en el historial y se los devuelve al Diagnosis Agent como contexto.

**Contrato Indexing:**
- Input: `Incident` diagnosticado.
- Output: confirmación de indexado en vector store.

**Contrato Retrieval:**
- Input: `Incident` nuevo (sin diagnosticar).
- Output: lista de N incidentes históricos similares (con su diagnóstico).

**Decisiones reales (documentadas acá, mismo criterio que la Fase 4):**
- Embeddings y vector store son **los dos Chroma** (`DefaultEmbeddingFunction`,
  modelo MiniLM-L6 local vía ONNX): Groq no tiene API de embeddings, y así se
  evita sumar una API key nueva — corre local, sin infra extra, mismo
  criterio que sqlite3 en la Fase 3.
- El texto que se embebe **no incluye el diagnóstico**, solo el síntoma del
  fallo (`api_name`, `status_code`, `failed_checks`, `error_message`): la
  consulta del Retrieval Agent tampoco tiene diagnóstico, así que embeber
  contenido que la consulta nunca va a tener sesgaría la búsqueda. El
  diagnóstico se recupera hidratando el `Incident` completo desde
  `incident_storage.py` (Fase 3) a partir del `incident_id` guardado como
  metadata en Chroma.
- Un solo módulo, `vector_store.py`, para Indexing + Retrieval (comparten la
  misma colección de Chroma) — mismo patrón que `incident_storage.py`.
- Input real del Retrieval no es un `Incident` sino el `CheckEvent` sin
  diagnosticar (no existe un `Incident` todavía en ese punto del flujo,
  según el contrato de la Fase 4).

---

## Fase 6 — Evaluation Agent

**Objetivo:** medir objetivamente si el RAG mejora el diagnóstico
(diferencial de QA aplicado al pipeline de IA).

- Set fijo de casos de prueba (generados vía httpstat.us).
- Comparación de calidad de diagnóstico con RAG vs. sin RAG.
- Reporte de resultados.

**Contrato:**
- Input: set de casos de prueba + acceso a Diagnosis Agent (con y sin
  Retrieval).
- Output: reporte comparativo.

---

## Fase 7 — Orquestador final + self-healing

**Objetivo:** cablear todo el flujo y manejar fallos entre agentes.

- El orquestador decide el flujo: Ingestion → Retrieval → Diagnosis →
  Indexing.
- Aplicar taxonomía de manejo de fallos entre agentes: retry con contexto
  ampliado, reformulación de approach, circuit breakers para evitar loops
  infinitos.

---

## Estado actual

- [x] Fase 0 — Auditoría del repositorio
- [x] Fase 1 — Capa de configuración de targets
- [x] Fase 2 — Ingestion Agent (ETL)
- [x] Fase 3 — Modelo de Incident + storage
- [x] Fase 4 — Diagnosis Agent (refactor)
- [x] Fase 5 — Indexing + Retrieval Agents
- [ ] Fase 6 — Evaluation Agent
- [ ] Fase 7 — Orquestador final + self-healing

*(Actualizar este checklist a medida que se cierra cada fase — no se marca
una fase como completa sin tests que la validen.)*
