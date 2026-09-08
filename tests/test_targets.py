import textwrap

import pytest

from targets import TargetsConfigError, load_targets


def _escribir(tmp_path, contenido: str):
    archivo = tmp_path / "targets.yaml"
    archivo.write_text(textwrap.dedent(contenido), encoding="utf-8")
    return archivo


# --- Carga válida ---------------------------------------------------------

def test_carga_config_valida(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: CoinGecko
            url: https://api.coingecko.com/api/v3/ping
            max_latency_ms: 1500
            checks:
              required_keys: [gecko_says]
          - name: Fake Error
            url: https://httpstat.us/500
            expected_status: 200
    """)

    targets = load_targets(archivo)

    assert [t.name for t in targets] == ["CoinGecko", "Fake Error"]
    assert str(targets[0].url) == "https://api.coingecko.com/api/v3/ping"
    assert targets[0].checks.required_keys == ["gecko_says"]
    # defaults aplicados
    assert targets[1].method == "GET"
    assert targets[1].max_latency_ms == 1000
    assert targets[1].checks.status is True


def test_metodo_se_normaliza_a_mayusculas(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Post target
            url: https://example.com/api
            method: post
    """)

    targets = load_targets(archivo)

    assert targets[0].method == "POST"


def test_usa_settings_targets_file_por_defecto(tmp_path, monkeypatch):
    """Sin argumento, load_targets() lee settings.targets_file ('targets.yaml')."""
    _escribir(tmp_path, """
        targets:
          - name: Default
            url: https://example.com
    """)
    monkeypatch.chdir(tmp_path)

    targets = load_targets()

    assert [t.name for t in targets] == ["Default"]


# --- Rechazo de config inválida ----------------------------------------------

def test_rechaza_archivo_inexistente(tmp_path):
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(tmp_path / "no_existe.yaml")
    assert "No se encontró el archivo de targets" in str(exc.value)


def test_rechaza_yaml_malformado(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Roto
            url: [esto: no cierra
    """)
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(archivo)
    assert "no es YAML válido" in str(exc.value)


def test_rechaza_archivo_vacio(tmp_path):
    archivo = _escribir(tmp_path, "")
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(archivo)
    assert "está vacío" in str(exc.value)


def test_rechaza_target_sin_url(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Sin URL
    """)
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(archivo)
    mensaje = str(exc.value)
    assert "no cumple el esquema" in mensaje
    assert "url" in mensaje  # Pydantic nombra el campo que falla


def test_rechaza_url_invalida(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: URL mala
            url: no-es-una-url
    """)
    with pytest.raises(TargetsConfigError):
        load_targets(archivo)


def test_rechaza_expected_status_fuera_de_rango(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Status raro
            url: https://example.com
            expected_status: 999
    """)
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(archivo)
    assert "expected_status" in str(exc.value)


def test_rechaza_metodo_no_soportado(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Metodo raro
            url: https://example.com
            method: TELEPORT
    """)
    with pytest.raises(TargetsConfigError):
        load_targets(archivo)


def test_rechaza_nombres_duplicados(tmp_path):
    archivo = _escribir(tmp_path, """
        targets:
          - name: Repetido
            url: https://example.com/a
          - name: Repetido
            url: https://example.com/b
    """)
    with pytest.raises(TargetsConfigError) as exc:
        load_targets(archivo)
    assert "duplicados" in str(exc.value)


def test_rechaza_lista_de_targets_vacia(tmp_path):
    archivo = _escribir(tmp_path, "targets: []\n")
    with pytest.raises(TargetsConfigError):
        load_targets(archivo)
