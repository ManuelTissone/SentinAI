from datetime import datetime, timezone
from pathlib import Path

import pytest

import main
from models import APIConfig, CheckEvent
from targets import load_targets

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- El targets.yaml versionado en el repo es la migración de main.py -------

def test_targets_yaml_del_repo_tiene_los_2_targets_migrados():
    targets = load_targets(REPO_ROOT / "targets.yaml")
    nombres = [t.name for t in targets]

    assert nombres == ["CoinGecko", "Fake Error"]
    coingecko = targets[0]
    assert str(coingecko.url) == "https://api.coingecko.com/api/v3/ping"
    fake_error = targets[1]
    assert str(fake_error.url) == "https://httpstat.us/500"
    assert fake_error.expected_status == 200


# --- run_sentinel() consume el Ingestion Agent a través de su contrato -----

@pytest.mark.asyncio
async def test_run_sentinel_consume_el_ingestion_agent(monkeypatch):
    """main.py delega en ingest_all() y solo lee CheckEvent; no conoce httpx
    ni el fan-out con asyncio."""
    llamados = {}

    fake_targets = [
        APIConfig(name="Uno", url="https://uno.example.com"),
        APIConfig(name="Dos", url="https://dos.example.com"),
    ]

    def fake_load_targets():
        llamados["load"] = True
        return fake_targets

    async def fake_ingest_all(targets):
        llamados["ingested"] = [t.name for t in targets]
        return [
            CheckEvent(
                api_name=t.name,
                api_url=str(t.url),
                checked_at=datetime.now(timezone.utc),
                is_up=True,
                latency_ms=1.0,
            )
            for t in targets
        ]

    async def fail_if_called(*_args, **_kwargs):
        raise AssertionError("analyze_failure no debería llamarse si todo está OK")

    monkeypatch.setattr(main, "load_targets", fake_load_targets)
    monkeypatch.setattr(main, "ingest_all", fake_ingest_all)
    monkeypatch.setattr(main, "analyze_failure", fail_if_called)

    await main.run_sentinel()

    assert llamados.get("load") is True
    assert llamados["ingested"] == ["Uno", "Dos"]
