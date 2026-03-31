# AI-Sentinel Project Guide

## Build & Run Commands
- Install dependencies: `pip install -r requirements.txt`
- Run monitor: `python main.py`
- Run tests: `pytest`
- Run specific test: `pytest tests/test_monitor.py`

## Code Style & Standards
- **Language**: Python 3.12+
- **Typing**: Strict type hints are required for all functions.
- **Validation**: Use Pydantic for data schemas and settings.
- **Async**: Use `httpx` and `asyncio` for all network calls.
- **Logging**: Use `loguru` for structured logging.
- **Naming**: `snake_case` for functions/variables, `PascalCase` for classes.
- **Error Handling**: Catch specific exceptions and provide AI-friendly error logs.