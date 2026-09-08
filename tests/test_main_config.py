from pathlib import Path

import pytest

import main
from models import APIConfig, MonitorResult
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


# --- run_sentinel() lee los targets del archivo, no de una lista literal ---

@pytest.mark.asyncio
async def test_run_sentinel_lee_targets_desde_load_targets(monkeypatch):
    llamados = {}

    fake_targets = [
        APIConfig(name="Uno", url="https://uno.example.com"),
        APIConfig(name="Dos", url="https://dos.example.com"),
    ]

    def fake_load_targets():
        llamados["load"] = True
        return fake_targets

    async def fake_check_api(target):
        llamados.setdefault("checked", []).append(target.name)
        return MonitorResult(api_name=target.name, is_up=True, latency_ms=1.0)

    async def fail_if_called(*_args, **_kwargs):
        raise AssertionError("analyze_failure no debería llamarse si todo está OK")

    monkeypatch.setattr(main, "load_targets", fake_load_targets)
    monkeypatch.setattr(main, "check_api", fake_check_api)
    monkeypatch.setattr(main, "analyze_failure", fail_if_called)

    await main.run_sentinel()

    assert llamados.get("load") is True
    assert llamados["checked"] == ["Uno", "Dos"]
