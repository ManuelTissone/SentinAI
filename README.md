# SentinAI

API monitoring agent that detects failures in real time and automatically diagnoses them using AI.

Built as a personal project to explore the intersection between QA automation and artificial intelligence.

![Tests](https://img.shields.io/badge/tests-55%20passed-brightgreen)

---

## What it does

- Checks multiple APIs asynchronously, defined in a config file (`targets.yaml`) — no code changes to add one
- Judges each target by status code, response-time threshold and/or JSON response shape
- Measures the response time of each one
- If a failure is detected, retrieves similar past incidents (RAG) and queries an AI model (LLaMA via Groq) for a technical diagnosis, informed by that history
- Persists every failure as an `Incident` in SQLite, tagged with a project ID (multi-tenant from the data model up)
- Indexes every diagnosed incident as an embedding in a local vector store, so future failures can retrieve it as context
- Logs everything with structured output

```
INFO     | Checking CoinGecko...
INFO     | Checking Fake Error...
SUCCESS  | CoinGecko OK (316.83ms)
WARNING  | Failure on Fake Error. Consulting AI...
ERROR    | Diagnosis: The error indicates an SSL certificate mismatch...
```

---

## Structure

```
SentinAI/
├── main.py               # Agent entry point (orchestration only)
├── ingestion_agent.py    # Ingestion Agent: fetches a target + normalizes it into a CheckEvent
├── ai_analyst.py         # AI diagnosis via Groq / LLaMA
├── incident_storage.py   # Persists Incidents to SQLite (init_db / save_incident / get_incident / list_incidents)
├── vector_store.py       # Indexing + Retrieval Agents: embeds & indexes incidents, finds similar past ones (RAG)
├── models.py             # Pydantic schemas (APIConfig, CheckEvent, Incident, TargetsFile)
├── config.py             # Settings loaded from .env
├── targets.py            # Loads and validates targets.yaml
├── targets.yaml          # WHICH APIs to monitor (edit this, not the code)
├── tests/
│   ├── test_ingestion_agent.py  # Ingestion Agent in isolation (mocked targets, no real network)
│   ├── test_incident_storage.py # Incident storage against a disposable SQLite db
│   ├── test_vector_store.py     # Indexing + Retrieval Agents against a disposable Chroma store
│   ├── test_targets.py          # config loading / validation
│   └── test_main_config.py      # main.py reads targets, consumes the Ingestion Agent, persists failures
├── requirements.txt      # runtime deps (pinned)
└── requirements-dev.txt  # test deps (pytest, pytest-asyncio, respx)
```

---

## Stack

![Python](https://img.shields.io/badge/Python-3.12+-blue)
![Groq](https://img.shields.io/badge/AI-Groq%20%2F%20LLaMA-orange)
![httpx](https://img.shields.io/badge/async-httpx-green)
![Pydantic](https://img.shields.io/badge/validation-Pydantic-red)

---

## Installation

```bash
git clone https://github.com/ManuelTissone/sentinel-ai.git
cd SentinAI
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file in the root:

```
GROQ_API_KEY=your_key_here
API_TIMEOUT=5.0
MONITOR_INTERVAL=60
LOG_LEVEL=INFO
TARGETS_FILE=targets.yaml
INCIDENT_DB_PATH=incidents.db
PROJECT_ID=default
VECTOR_STORE_PATH=chroma_store
RAG_TOP_K=3
```

`GROQ_API_KEY` is only required for the AI diagnosis step. The monitoring
layer (and the whole test suite) runs without it.

`PROJECT_ID` is the business/project this instance monitors on behalf of —
every `Incident` gets tagged with it, which is what keeps storage
multi-tenant-ready without needing multiple running instances yet.

`VECTOR_STORE_PATH` is where the local Chroma vector store lives, and
`RAG_TOP_K` is how many similar past incidents the Retrieval Agent hands the
Diagnosis Agent as context. No API key needed here — embeddings run locally
via Chroma's bundled model, which downloads once (~80MB) on first use and is
cached afterwards.

Get your free API key at [console.groq.com](https://console.groq.com).

---

## Usage

```bash
python main.py
```

---

## Configuring targets (no code)

The APIs that SentinAI checks are **not** hardcoded. They live in
`targets.yaml` at the project root. To add, remove or change a target you
edit that file — you never touch Python.

### Add a new target

Open `targets.yaml` and add one entry under `targets:`:

```yaml
targets:
  - name: My API                       # required. Unique label, shows up in logs
    url: https://api.example.com/health # required. Validated as an http/https URL
    method: GET                         # optional. GET (default) / POST / PUT / PATCH / DELETE / HEAD / OPTIONS
    headers:                            # optional. Default: none
      Authorization: Bearer xxxxx
      Accept: application/json
    body:                              # optional. Only sent when present. Written as YAML, sent as JSON
      query: ping
    expected_status: 200                # optional. Default: 200
    max_latency_ms: 800                 # optional. Default: 1000. Max acceptable response time
    checks:                            # optional. Default: status + latency, no shape check
      status: true                     # compare status_code against expected_status
      latency: true                    # compare response time against max_latency_ms
      required_keys: [status, uptime]  # top-level keys that must exist in the JSON response
```

Every field except `name` and `url` has a default, so the shortest valid
target is just:

```yaml
targets:
  - name: Minimal
    url: https://example.com
```

### How a target is judged "up" or "down"

`is_up` is `true` only when **every enabled check passes**:

| Check           | Fails when                                                        |
|-----------------|------------------------------------------------------------------|
| `status`        | `response.status_code != expected_status`                        |
| `latency`       | response time (ms) `> max_latency_ms`                            |
| `required_keys` | the body is not valid JSON, or a listed key is missing           |

When a target is down, the result carries a `failed_checks` list (e.g.
`["latency"]` or `["status", "required_keys"]`) so the log — and, later,
the AI diagnosis — can say *why*.

### Use a different config file

Point `TARGETS_FILE` at another path (absolute or relative to where you
run the command):

```bash
TARGETS_FILE=config/staging-targets.yaml python main.py
```

### Invalid config

If `targets.yaml` is missing, empty, not valid YAML, or breaks the schema
(bad URL, unknown method, `expected_status` out of the 100–599 range,
duplicate `name`, …), SentinAI stops on startup with a message naming the
offending file and field. Nothing is monitored until the file is fixed.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest -v
```

---

## Author

Manuel Tissone — QA Automation Engineer
[LinkedIn](https://www.linkedin.com/in/manueltissone/)
