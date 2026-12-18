"""Población con la que se entrenó un modelo, leída de su metadata."""
from futuisp_analytics.domain.value_objects.poblacion import Poblacion


def poblacion_de_metadata(meta: dict) -> Poblacion:
    """Población con la que se entrenó un modelo; los modelos antiguos solo traen `solo_estandar`."""
    if meta.get("poblacion") is not None:
        return Poblacion(meta["poblacion"])
    if meta.get("solo_estandar") is not None:
        return Poblacion.resolver(None, meta["solo_estandar"])
    return Poblacion.ESTANDAR
