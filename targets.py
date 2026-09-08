from pathlib import Path
from typing import Optional, Union

import yaml
from loguru import logger
from pydantic import ValidationError

from config import get_settings
from models import APIConfig, TargetsFile


class TargetsConfigError(Exception):
    """El archivo de targets no se pudo cargar o no cumple el esquema."""


def load_targets(path: Optional[Union[str, Path]] = None) -> list[APIConfig]:
    """Carga y valida el archivo YAML con la lista de targets.

    Si no se pasa `path`, se usa `settings.targets_file` (por defecto
    'targets.yaml' en la raíz del proyecto).

    Levanta `TargetsConfigError` con un mensaje claro si el archivo no
    existe, está vacío, no es YAML válido, o no cumple el esquema Pydantic.
    """
    path = Path(path) if path is not None else Path(get_settings().targets_file)

    if not path.is_file():
        raise TargetsConfigError(
            f"No se encontró el archivo de targets: '{path}'. "
            f"Creá uno (ver README) o seteá la variable de entorno TARGETS_FILE."
        )

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise TargetsConfigError(f"El archivo '{path}' no es YAML válido: {e}") from e

    if raw is None:
        raise TargetsConfigError(f"El archivo de targets '{path}' está vacío.")

    try:
        config = TargetsFile.model_validate(raw)
    except ValidationError as e:
        raise TargetsConfigError(
            f"El archivo de targets '{path}' no cumple el esquema de configuración:\n{e}"
        ) from e

    logger.info(f"Targets cargados desde '{path}': {[t.name for t in config.targets]}")
    return config.targets
