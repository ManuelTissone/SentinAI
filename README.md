# SentinAI

API monitoring agent that detects failures in real time and automatically diagnoses them using AI.

Built as a personal project to explore the intersection between QA automation and artificial intelligence.

![Tests](https://img.shields.io/badge/tests-4%20passed-brightgreen)

---

## What it does

- Checks multiple APIs asynchronously
- Measures the response time of each one
- If a failure is detected, queries an AI model (LLaMA via Groq) for a technical diagnosis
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
├── main.py              # Agent entry point
├── monitor.py           # Async monitoring logic
├── ai_analyst.py        # AI diagnosis via Groq / LLaMA
├── models.py            # Pydantic schemas
├── config.py            # Settings loaded from .env
├── tests/
│   └── test_monitor.py  # 4 tests
└── requirements.txt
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
```

Get your free API key at [console.groq.com](https://console.groq.com).

---

## Usage

```bash
python main.py
```

## Tests

```bash
pip install pytest pytest-asyncio
pytest tests/test_monitor.py -v
```

---

## Author

Manuel Tissone — QA Automation Engineer
[LinkedIn](https://www.linkedin.com/in/manueltissone/)
